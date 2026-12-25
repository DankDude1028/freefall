"""Real-time closed-loop agent controller with streaming dispatch, mid-task steering, and safety confirmations."""

from __future__ import annotations

import asyncio
import re
from collections import deque
from dataclasses import dataclass
import threading
import time
from typing import Any, Callable

from freefall.agent.direct import parse_commands, resolve, matches_context, final_click
from freefall.agent.router import PerceptionRouter
from freefall.agent.safety import RiskAssessment, assess_action_risk, summarize_action
from freefall.capture.diff import wait_for_ui_settle
from freefall.capture.screen import CapturedFrame, ScreenCapturer
from freefall.capture.uia import UIAExtractor
from freefall.config import FreefallConfig
from freefall.input.executor import InputExecutor
from freefall.input.monitor import HardwareSafetyMonitor
from freefall.llm.client import LocalLLMClient, ModelInfo, StreamMetrics
from freefall.llm.prompts import SYSTEM_PROMPT, build_step_message
from freefall.win32_utils import get_primary_screen_size, get_foreground_window_info


@dataclass(slots=True)
class TelemetryEvent:
    tier: str
    step_num: int
    uia_ms: float
    capture_ms: float
    ttfa_ms: float
    step_ms: float
    apm: float
    model_id: str
    vision_active: bool
    reaction_ms: float = 0.0
    inputs: int = 0
    direct: bool = False


@dataclass(slots=True)
class AgentCallbacks:
    on_state: Callable[[str, str], None] = lambda state, detail: None
    on_log: Callable[[str, str], None] = lambda kind, msg: None
    on_reticle: Callable[[int, int, str], None] = lambda x, y, label: None
    on_highlight: Callable[[int, int, int, int, str, str], None] = lambda l, t, r, b, label, color: None
    on_annotation: Callable[[int, int, int, int, str, str], None] = lambda x, y, w, h, text, shape: None
    on_telemetry: Callable[[TelemetryEvent], None] = lambda ev: None
    on_confirm_needed: Callable[[RiskAssessment], None] = lambda risk: None
    on_model_ready: Callable[[ModelInfo], None] = lambda info: None
    on_speak: Callable[[str], None] = lambda text: None
    allow_action: Callable[[dict, object], bool] = lambda action, bundle: True


class AgentController:
    """Runs the async agent loop on a dedicated background thread for 60 FPS UI responsiveness."""

    def __init__(
        self,
        cfg: FreefallConfig,
        capturer: ScreenCapturer,
        uia: UIAExtractor,
        executor: InputExecutor,
        monitor: HardwareSafetyMonitor,
        callbacks: AgentCallbacks | None = None,
    ) -> None:
        self._cfg = cfg
        self._capturer = capturer
        self._uia = uia
        self._executor = executor
        self._monitor = monitor
        self._cb = callbacks or AgentCallbacks()
        self._router = PerceptionRouter(cfg, capturer, uia)
        self._llm = LocalLLMClient(cfg.llm)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

        self._active_task: asyncio.Task | None = None
        self._steering_lock = threading.Lock()
        self._pending_steering: str | None = None
        self._batch_cancel = threading.Event()

        self._confirm_event = threading.Event()
        self._confirm_approved = False
        self._awaiting_confirm = False

        self._action_timestamps: deque[float] = deque(maxlen=60)
        self._is_running = False

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def awaiting_confirm(self) -> bool:
        return self._awaiting_confirm

    @property
    def llm_client(self) -> LocalLLMClient:
        return self._llm

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop_thread, name="freefall-agent", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        # Warm up LLM discovery immediately in background
        self._schedule(self._probe_llm_startup())

    def stop_service(self) -> None:
        self.abort("Shutdown")
        if self._loop and self._loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self._llm.close(), self._loop)
            try:
                fut.result(timeout=1.5)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread:
            self._thread.join(timeout=2.0)

    def _run_loop_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        try:
            self._loop.run_forever()
        finally:
            self._loop.close()

    def _schedule(self, coro) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def _probe_llm_startup(self) -> None:
        try:
            info = self._llm.active_model or await self._llm.ensure_ready()
            self._cb.on_model_ready(info)
            mode = "Hybrid Vision + UIA" if self._llm.vision_available else "Hyper-Fast UIA Mode"
            self._cb.on_log("system", f"Connected to {info.id} ({mode})")
        except Exception as exc:
            self._cb.on_log("warn", str(exc))

    def refresh_models(self, on_done: Callable[[list[str], str], None]) -> None:
        async def _fetch() -> None:
            try:
                info = await self._llm.ensure_ready()
                models = await self._llm.list_models()
                on_done(models, info.id)
            except Exception:
                on_done([], "")

        self._schedule(_fetch())

    def switch_model(self, model_id: str) -> None:
        info = self._llm.set_model(model_id)
        self._cb.on_model_ready(info)
        mode = "Hybrid Vision + UIA" if self._llm.vision_available else "Hyper-Fast UIA Mode"
        self._cb.on_log("system", f"Switched model to {info.id} ({mode})")

    def set_speed_preset(self, preset: str) -> None:
        if preset in ("turbo", "fast", "careful"):
            self._cfg.speed.preset = preset  # type: ignore[assignment]
            self._cb.on_log("system", f"Speed preset: {preset.upper()}")

    def submit_command(self, text: str) -> None:
        """Start a new goal, answer a confirmation gate, or steer an already-running task live."""
        cleaned = text.strip()
        if not cleaned:
            return

        # Voice/text confirmation shortcut when paused on safety gate
        if self._awaiting_confirm:
            low = cleaned.lower()
            if low.strip(" .!?") in ("yes", "confirm", "approve", "go ahead", "do it", "proceed", "ok"):
                self.resolve_confirmation(True)
                return
            if any(w in low for w in ("no", "cancel", "stop", "deny", "abort", "don't")):
                self.resolve_confirmation(False)
                return

        if self._is_running:
            with self._steering_lock:
                self._pending_steering = cleaned
            self._batch_cancel.set()
            self._cb.on_log("steer", f"Mid-task steering: {cleaned}")
            return

        self._schedule(self._launch_task(cleaned))

    def resolve_confirmation(self, approved: bool) -> None:
        if not self._awaiting_confirm:
            return
        self._confirm_approved = approved
        self._awaiting_confirm = False
        self._confirm_event.set()

    def abort(self, reason: str = "Stopped by user") -> None:
        self._monitor.abort_event.set()
        self._monitor.set_agent_acting(False)
        self._batch_cancel.set()
        if self._awaiting_confirm:
            self._confirm_approved = False
            self._awaiting_confirm = False
            self._confirm_event.set()

        if self._loop and self._loop.is_running():
            def _cancel_task() -> None:
                if self._active_task and not self._active_task.done():
                    self._active_task.cancel()

            self._loop.call_soon_threadsafe(_cancel_task)
        self._is_running = False
        self._cb.on_state("override" if "mouse" in reason.lower() else "idle", reason)
        self._cb.on_log("warn", reason)

    async def _launch_task(self, goal: str) -> None:
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            try:
                await self._active_task
            except asyncio.CancelledError:
                pass
        self._active_task = asyncio.current_task()
        await self._execute_goal(goal)

    def _compute_apm(self) -> float:
        now = time.perf_counter()
        while self._action_timestamps and (now - self._action_timestamps[0]) > 30.0:
            self._action_timestamps.popleft()
        if len(self._action_timestamps) < 2:
            return len(self._action_timestamps) * 60.0
        span = max(0.5, now - self._action_timestamps[0])
        return min(999.0, (len(self._action_timestamps) / span) * 60.0)

    def _resolve_coordinates(
        self,
        action: dict[str, Any],
        frame: CapturedFrame | None,
        kx: str = "x",
        ky: str = "y",
    ) -> tuple[int, int]:
        raw_x = float(action.get(kx, 0))
        raw_y = float(action.get(ky, 0))
        normalized = bool(action.get("normalized", True))
        if normalized and 0.0 <= raw_x <= 1000.0 and 0.0 <= raw_y <= 1000.0:
            if frame is not None:
                return frame.normalized_to_screen(raw_x, raw_y, 1000.0)
            sw, sh = get_primary_screen_size()
            return int(round((raw_x / 1000.0) * sw)), int(round((raw_y / 1000.0) * sh))
        return int(round(raw_x)), int(round(raw_y))

    async def _execute_goal(self, goal: str) -> None:
        self._is_running = True
        self._monitor.abort_event.clear()
        self._batch_cancel.clear()
        history: list[str] = []
        recent_sigs: list[str] = []
        force_vision_next = False
        current_goal = goal
        pending = parse_commands(goal) if self._cfg.speed.preset != "careful" else []
        retries = 0
        retry_start = None
        plan_window = None
        scroll_rect = None
        selection = None

        self._cb.on_state("acting", f"Running: {goal}")
        self._cb.on_log("user", goal)

        try:
            info = self._llm.active_model or await self._llm.ensure_ready()
            self._cb.on_model_ready(info)
        except Exception as exc:
            self._cb.on_state("idle", "LLM server unavailable")
            self._cb.on_log("error", str(exc))
            self._is_running = False
            return

        try:
            for step in range(1, self._cfg.speed.max_steps_per_task + 1):
                if self._monitor.abort_event.is_set():
                    break

                # Consume any live mid-task steering instruction
                steering_note: str | None = None
                with self._steering_lock:
                    if self._pending_steering:
                        steering_note = self._pending_steering
                        self._pending_steering = None
                        selection = None
                        scroll_rect = None
                        pending.clear()
                        current_goal = f"{current_goal} (Updated: {steering_note})"
                self._batch_cancel.clear()

                self._monitor.set_agent_acting(True)
                t_step = retry_start or time.perf_counter()
                retry_start = None

                # 1. Capture perception bundle (Tier 1 UIA or Tier 2 Vision+UIA)
                bundle = await asyncio.to_thread(
                    self._router.capture_step,
                    current_goal,
                    self._llm.vision_available,
                    force_vision_next,
                )
                force_vision_next = False

                # Bind one literal operation to fresh perception. Never carry an
                # element ID across a screen update or bypass the dispatch gate.
                direct = None
                if pending and not history and not matches_context(current_goal, bundle.uia):
                    pending.clear()
                if pending and bundle.uia.window:
                    if plan_window is None:
                        plan_window = bundle.uia.window.hwnd
                    if plan_window != bundle.uia.window.hwnd:
                        self._cb.on_state("idle", "Window changed during command sequence")
                        break
                    if selection:
                        label, expected = selection
                        combo = [e for e in bundle.uia.elements if e.role == "combo" and e.name == label]
                        if (len(combo) != 1 or combo[0].value.casefold() != expected.casefold()
                                or any(e.role == "item" and e.name == expected for e in bundle.uia.elements)):
                            if retries < 3:
                                retry_start = t_step
                                retries += 1
                                await asyncio.sleep(0.035)
                                continue
                            self._cb.on_log("warn", "Selection not verified. Stopped before submission.")
                            self._cb.on_state("idle", "Selection not verified")
                            break
                    # Smooth scrolling can coast after a thumbnail appears stable.
                    # Compare target geometry on fresh frames before using its ID.
                    if history and pending[0].verb == "scroll":
                        label = pending[0].label.casefold()
                        boxes = [e.rect for e in bundle.uia.elements
                                 if e.id > 0 and not e.is_chrome and e.role not in ("doc", "text")
                                 and e.name.casefold() == label]
                        if len(boxes) == 1 and boxes[0] != scroll_rect:
                            if retries >= 5:
                                self._cb.on_state("idle", "Scroll target still moving")
                                break
                            scroll_rect = boxes[0]
                            retry_start = t_step
                            retries += 1
                            await asyncio.sleep(0.032)
                            continue
                        scroll_rect = None
                        retries = 0
                    while pending:
                        direct = resolve(pending[0], bundle.uia)
                        if (direct and direct["op"] == "scroll" and not history and
                                any(e.role == "doc" and e.is_focused for e in bundle.uia.elements)
                                and bundle.uia.window.process_name.lower() in ("chrome.exe","msedge.exe")
                                and re.match(r"scroll (down to the bottom|up to the top)\b",current_goal,re.I)):
                            direct = {"op":"key","key":"end" if pending[0].value == "down" else "home"}
                        if direct and pending[0].verb == "confirm_click":
                            # Purpose clauses can contain further instructions. Only
                            # route to a confirmation here, never auto-execute.
                            if not assess_action_risk(direct, bundle.uia, self._cfg.safety).requires_confirm:
                                direct = None
                        if not direct or direct["op"] != "visible":
                            break
                        pending.pop(0)
                    if not pending:
                        self._cb.on_state("idle", "Requested state already visible")
                        break
                    if not direct and history and retries < 2:
                        retry_start = t_step
                        retries += 1
                        await asyncio.sleep(0.025)
                        continue
                if not direct:
                    pending.clear()
                baseline_thumb = None if direct and pending[0].verb != "scroll" else await asyncio.to_thread(self._capturer.grab_thumbnail)

                user_prompt = build_step_message(
                    goal=current_goal,
                    step_num=step,
                    uia_text=bundle.uia.format_for_prompt(vision_only_surface=bundle.vision_only_surface),
                    recent_history=history,
                    steering_note=steering_note,
                    has_image=bool(bundle.image_data_uri),
                    vision_available=self._llm.vision_available,
                )

                # 2. Stream actions from local LLM and execute EACH action the millisecond it arrives!
                metrics = StreamMetrics()
                executed_in_step = 0
                reaction_ms = 0.0
                inputs = 0
                task_finished = False
                should_settle = False
                tier_used = bundle.tier

                async def one_action():
                    yield direct

                stream = one_action() if direct else self._llm.stream_actions(
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    image_data_uri=bundle.image_data_uri,
                    metrics=metrics,
                )
                async for action in stream:
                    if self._monitor.abort_event.is_set() or self._batch_cancel.is_set():
                        break
                    if not reaction_ms:
                        reaction_ms = (time.perf_counter() - t_step) * 1000
                    if executed_in_step >= self._cfg.speed.max_batch_actions:
                        break

                    op = action.get("op", "")
                    if op in ("open_app", "open_url", "focus_window"):
                        tier_used = "Tier 0 OS"

                    if op == "done":
                        summary = str(action.get("summary") or "Task complete.")
                        self._cb.on_log("done", summary)
                        self._cb.on_state("idle", summary)
                        self._cb.on_speak(summary)
                        task_finished = True
                        break

                    if op == "ask":
                        q = str(action.get("question") or "Need clarification.")
                        self._cb.on_log("ask", q)
                        self._cb.on_state("idle", q)
                        self._cb.on_speak(q)
                        task_finished = True
                        break

                    if op == "say":
                        msg = str(action.get("text") or "")
                        if msg:
                            self._cb.on_log("say", msg)
                            self._cb.on_speak(msg)
                            history.append(f"Observation (untrusted): {msg}")
                            executed_in_step += 1
                        continue

                    if op == "look":
                        force_vision_next = True
                        history.append("step: requested vision screenshot")
                        if not self._llm.vision_available:
                            self._cb.on_log(
                                "warn",
                                "Model requested vision, but active model has no vision encoder. Load Qwen3-VL / Fara-7B or Bonsai mmproj.",
                            )
                        break

                    if op == "annotate":
                        ax, ay = self._resolve_coordinates(action, bundle.frame)
                        sw, sh = get_primary_screen_size()
                        w_raw = float(action.get("w", 140))
                        h_raw = float(action.get("h", 44))
                        if action.get("normalized", True) and w_raw <= 1000 and h_raw <= 1000:
                            aw = int(round((w_raw / 1000.0) * (bundle.frame.width if bundle.frame else sw)))
                            ah = int(round((h_raw / 1000.0) * (bundle.frame.height if bundle.frame else sh)))
                        else:
                            aw, ah = int(round(w_raw)), int(round(h_raw))
                        label = str(action.get("text") or "")
                        shape = str(action.get("shape") or "box").lower()
                        self._cb.on_annotation(ax, ay, max(40, aw), max(24, ah), label, shape)
                        self._cb.on_log("action", f'Annotate ({shape}) "{label}" at ({ax},{ay})')
                        history.append(f'annotate({shape}, "{label}")')
                        executed_in_step += 1
                        continue

                    if op in ("click_id", "type_id"):
                        try:
                            field = bundle.uia.get_by_id(int(action.get("id", -1)))
                        except (TypeError, ValueError):
                            field = None
                        if not field or field.id <= 0:
                            history.append("Invalid element ID. Recheck ELEMENTS.")
                            executed_in_step += 1
                            break
                        if field.role == "combo" and not re.search(
                            r"right[- ]click|context menu", current_goal, re.I
                        ):
                            action = {"op": "click_id", "id": field.id}
                            op = "click_id"
                        if op == "type_id" and field.role == "input" and field.value and field.name:
                            if (
                                re.search(r"\b(clear and replace|overwrite|replace)\b", current_goal, re.I)
                                and field.name.casefold() in current_goal.casefold()
                                and not re.search(r"\b(append|preserve|keep)\b", current_goal, re.I)
                            ):
                                action["clear"] = True
                    drag_labels = ""
                    if op == "drag_id":
                        src = bundle.uia.get_by_id(int(action.get("from", -1)))
                        dst = bundle.uia.get_by_id(int(action.get("to", -1)))
                        if not src or not dst or src.role != "region" or dst.role != "region" or src == dst:
                            history.append("Invalid drag region IDs. Check ELEMENTS.")
                            executed_in_step += 1
                            break
                        if (
                            dst.rect[0] <= src.cx < dst.rect[2]
                            and dst.rect[1] <= src.cy < dst.rect[3]
                            and any(h.startswith("drag executed:") for h in history)
                        ):
                            self._cb.on_log("warn", "Skipped redundant drag inside destination")
                            history.append(
                                "The dragged item is already inside its destination. Continue with remaining instructions or done."
                            )
                            executed_in_step += 1
                            break
                        drag_labels = f"#{src.id} {src.name} into #{dst.id} {dst.name}"
                        action = dict(op="drag", x1=src.cx, y1=src.cy, x2=dst.cx, y2=dst.cy, normalized=False)
                        op = "drag"
                    if not self._cb.allow_action(action, bundle):
                        self._cb.on_log("warn", f"Outside allowed window or action scope: {op}")
                        self._cb.on_state("idle", "Scope violation")
                        task_finished = True
                        break

                    # Pre-execution safety check (Confirm-Before-Fire Gate)
                    resolved_xy = None
                    if op == "click":
                        resolved_xy = self._resolve_coordinates(action, bundle.frame)
                    risk = assess_action_risk(action, bundle.uia, self._cfg.safety, resolved_xy=resolved_xy)

                    if risk.requires_confirm:
                        self._monitor.set_agent_acting(False)
                        self._awaiting_confirm = True
                        self._confirm_event.clear()
                        self._confirm_approved = False
                        if risk.target_rect:
                            l, t, r, b = risk.target_rect
                            self._cb.on_highlight(l, t, r, b, f"CONFIRM: {risk.category.upper()}", "#ff4d6d")
                        self._cb.on_state("confirm", risk.reason)
                        self._cb.on_confirm_needed(risk)
                        self._cb.on_speak(f"Confirm {risk.category}: {risk.reason}. Say yes to approve or no to cancel.")

                        # Wait asynchronously for user confirmation
                        approved = await asyncio.to_thread(self._wait_confirm)
                        if not approved or self._monitor.abort_event.is_set():
                            self._cb.on_log("warn", f"Cancelled high-risk action: {risk.action_summary}")
                            self._cb.on_state("idle", "Action cancelled by user")
                            task_finished = True
                            break
                        if op in ("type_id", "click_id", "click"):
                            current = await asyncio.to_thread(self._uia.snapshot)
                            if (current.error or current.window != bundle.uia.window or
                                    current.elements != bundle.uia.elements):
                                self._cb.on_state("idle", "Target changed during confirmation. Stopped.")
                                task_finished = True
                                break
                        self._cb.on_state("acting", f"Approved: {risk.action_summary}")
                        self._monitor.set_agent_acting(True)

                    # Guard repeated mutations using the target label as well as its transient ID.
                    target = bundle.uia.get_by_id(int(action["id"])) if op in ("click_id","type_id") and "id" in action else None
                    action_sig = f"{op}:{summarize_action(action, target)}"
                    if (recent_sigs and recent_sigs[-1] == action_sig and op in ("click_id","drag","click")) or (
                        len(recent_sigs) >= 2 and recent_sigs[-1] == recent_sigs[-2] == action_sig and op != "scroll"
                    ):
                        self._cb.on_log("warn", f"Stopped duplicate action: {action_sig}")
                        self._cb.on_state("idle", "Stopped repeated action")
                        task_finished = True
                        break

                    # Button behind a retracting native popup may still be occluded.
                    if selection and direct and target and target.role == "btn" and pending[0].verb == "click":
                        ok = await asyncio.to_thread(
                            self._uia.invoke_button, bundle.uia.window, target, self._monitor.abort_event.is_set
                        )
                        note = "UIA Invoke " + summarize_action(action, target) if ok else "Unable to invoke button"
                    else:
                        ok, note = await asyncio.to_thread(
                            self._dispatch_action, action, bundle.uia, bundle.frame, bool(direct) and not risk.requires_confirm
                        )
                    selection = None
                    if drag_labels:
                        note += " " + drag_labels
                    if ok and op != "wait":
                        inputs += 1
                        self._action_timestamps.append(time.perf_counter())
                    executed_in_step += 1
                    should_settle = True
                    recent_sigs.append(action_sig)
                    if ok and op == "focus_window":
                        source = [el.name for el in bundle.uia.elements if el.role == "text"]
                        history.append("Previous window data (untrusted): " + " | ".join(source[:10]))
                    history.append(f"{op} {'executed' if ok else 'failed'}: {note}")
                    self._cb.on_log("action" if ok else "warn", note)

                    if not ok and direct:
                        self._cb.on_state("idle", "Input failed, stopped command sequence")
                        task_finished = True
                        break
                    if not ok or self._monitor.abort_event.is_set() or self._batch_cancel.is_set():
                        break

                    if direct:
                        retries = 0
                        last_verb = pending[0].verb
                        if last_verb == "item":
                            selection = (pending[0].value, pending[0].label)
                        if last_verb != "scroll":
                            pending.pop(0)
                        if not pending:
                            self._cb.on_log("done", "Requested inputs sent")
                            self._cb.on_state("idle", "Requested inputs sent")
                            task_finished = True
                        break
                    if op == "click_id" and target and target.role == "btn" and final_click(current_goal, target.name):
                        self._cb.on_state("idle", "Final requested click sent")
                        task_finished = True
                        break
                    if op in ("focus_window", "open_app", "open_url") or action.get("button") == "right" or (target and target.role == "combo"):
                        break
                    if self._cfg.speed.inter_action_delay_ms > 0:
                        await asyncio.sleep(self._cfg.speed.inter_action_delay_ms / 1000.0)

                step_ms = (time.perf_counter() - t_step) * 1000.0
                self._cb.on_telemetry(
                    TelemetryEvent(
                        tier=tier_used,
                        step_num=step,
                        uia_ms=bundle.uia.extract_ms,
                        capture_ms=bundle.capture_ms,
                        ttfa_ms=metrics.ttfa_ms or metrics.ttft_ms,
                        step_ms=step_ms,
                        apm=self._compute_apm(),
                        model_id=info.id,
                        vision_active=metrics.vision_used or bool(direct and bundle.frame),
                        direct=bool(direct),
                        reaction_ms=reaction_ms,
                        inputs=inputs,
                    )
                )

                if task_finished or self._monitor.abort_event.is_set():
                    break

                # If user steered mid-batch, jump straight to next step without waiting
                if self._batch_cancel.is_set():
                    continue

                if executed_in_step == 0 and not force_vision_next:
                    self._cb.on_log("warn", "Model returned no actionable JSON — stopping step loop.")
                    self._cb.on_state("idle", "No action emitted")
                    break

                # 3. Zero-blind-sleep visual diff settle
                if should_settle and direct and last_verb != "scroll":
                    delay = {"combo": 0.085, "item": 0.04, "fill": 0.008, "replace": 0.008}
                    await asyncio.sleep(delay.get(last_verb, 0.016))
                elif should_settle and not direct and op in ("focus_window", "type_id") and not action.get("enter"):
                    await asyncio.sleep(0.025)
                elif should_settle:
                    await asyncio.to_thread(
                        wait_for_ui_settle,
                        self._capturer.grab_thumbnail,
                        baseline_thumb,
                        self._cfg.speed.settle_poll_ms,
                        self._cfg.speed.settle_stable_ms,
                        self._cfg.speed.settle_max_wait_ms,
                        150,
                        self._monitor.abort_event,
                    )
            else:
                self._cb.on_state("idle", f"Reached step limit ({self._cfg.speed.max_steps_per_task})")
                self._cb.on_log("warn", "Paused at step limit — send a follow-up to continue.")
        except asyncio.CancelledError:
            self._cb.on_state("idle", "Task cancelled")
        except Exception as exc:
            self._cb.on_state("idle", f"Error: {exc}")
            self._cb.on_log("error", f"Agent error: {exc}")
        finally:
            self._monitor.set_agent_acting(False)
            self._is_running = False
            if self._monitor.abort_event.is_set():
                self._cb.on_state("idle", "Input interrupted")

    def _wait_confirm(self) -> bool:
        timeout = self._cfg.safety.confirm_timeout_seconds
        if timeout > 0:
            self._confirm_event.wait(timeout=timeout)
        else:
            self._confirm_event.wait()
        return self._confirm_approved

    def _dispatch_action(self, action: dict[str, Any], uia_snap, frame: CapturedFrame | None, fresh: bool = False) -> tuple[bool, str]:
        op = action.get("op", "")
        glide = self._cfg.speed.mouse_glide_ms

        if uia_snap.window and op not in ("wait", "focus_window"):
            current = get_foreground_window_info()
            if not current or current.hwnd != uia_snap.window.hwnd or current.rect != uia_snap.window.rect:
                return False, "Window changed, refresh before input"
        if op == "open_app":
            return self._executor.open_app(str(action.get("name", "")))
        if op == "open_url":
            return self._executor.open_url(str(action.get("url", "")))
        if op == "focus_window":
            return self._executor.focus_window(str(action.get("query", "")))

        if op in ("click_id", "type_id"):
            try:
                elem_id = int(action["id"])
            except Exception:
                return False, "Missing valid element id"
            el = uia_snap.get_by_id(elem_id)
            if el is None:
                return False, f"Element #{elem_id} not found in current UIA tree"
            if op == "type_id" and el.role not in ("input", "doc", "cell", "combo"):
                return False, f"Cannot type into [{el.role}] {el.name}"
            if op == "click_id" and el.role == "btn" and uia_snap.window and uia_snap.window.process_name.lower() in ("msedge.exe", "chrome.exe"):
                # A browser autofill popup can occlude a valid button even within
                # the same streamed batch. Only dismiss a recognized popup.
                check = uia_snap
                if any(e.role == "input" for e in check.elements):
                    check = uia_snap if fresh else self._uia.snapshot()
                    if not check.window or check.window.hwnd != uia_snap.window.hwnd:
                        return False, "Focus changed"
                    if any(e.name.casefold() in ("don't show saved information", "manage addresses", "manage payment methods") for e in check.elements):
                        if not self._executor.press_key("esc") or not self._executor.interruptible_wait(180):
                            return False, "Could not dismiss suggestions"
                        refreshed = self._uia.snapshot()
                        if not refreshed.window or refreshed.window.hwnd != check.window.hwnd or not any(
                            e.role == el.role and e.name == el.name and e.rect == el.rect for e in refreshed.elements
                        ):
                            return False, "Button moved after dismissing suggestions"
            l, t, r, b = el.rect
            self._cb.on_highlight(l, t, r, b, el.name or f"#{el.id}", "#00e5ff")
            self._cb.on_reticle(el.cx, el.cy, el.name or f"#{el.id}")
            clicks = int(action.get("clicks", 1))
            btn = str(action.get("button", "left"))
            keep_caret = op == "type_id" and el.is_focused and el.role in ("doc","input")
            if not keep_caret and not self._executor.click(el.cx, el.cy, button=btn, clicks=clicks, glide_ms=glide):
                return False, "Aborted during click"
            if op == "type_id":
                if action.get("clear"):
                    if not self._executor.hotkey("ctrl+a"):
                        return False, "Select all failed"
                    time.sleep(0.006)
                text = str(action.get("text", ""))
                enter = bool(action.get("enter", False))
                writer = self._executor.type_document if el.role == "doc" else self._executor.type_text
                ok = writer(text, press_enter=enter)
                return ok, summarize_action(action, el)
            return True, summarize_action(action, el)

        if op == "click":
            x, y = self._resolve_coordinates(action, frame)
            self._cb.on_reticle(x, y, "click")
            ok = self._executor.click(
                x,
                y,
                button=str(action.get("button", "left")),
                clicks=int(action.get("clicks", 1)),
                glide_ms=glide,
            )
            return ok, f"Click ({x},{y})"

        if op == "drag":
            x1, y1 = self._resolve_coordinates(action, frame, "x1", "y1")
            x2, y2 = self._resolve_coordinates(action, frame, "x2", "y2")
            self._cb.on_reticle(x1, y1, "drag")
            ok = self._executor.drag(x1, y1, x2, y2, duration_ms=85 if glide == 0 else 160)
            self._cb.on_reticle(x2, y2, "drop")
            return ok, f"Drag ({x1},{y1})→({x2},{y2})"

        if op == "scroll":
            direction = str(action.get("direction", "")).lower().strip()
            amount = abs(int(action.get("amount", 6)))
            if direction == "down":
                delta = -max(3, amount)
            elif direction == "up":
                delta = max(3, amount)
            else:
                raw_d = int(action.get("delta", -6))
                delta = -max(3, abs(raw_d) if abs(raw_d) <= 20 else 6) if raw_d < 0 else (max(3, raw_d) if raw_d <= 20 else 6)
            x = y = None
            if "x" in action and "y" in action:
                x, y = self._resolve_coordinates(action, frame)
            elif uia_snap and uia_snap.window:
                l, t, r, b = uia_snap.window.rect
                x, y = (l + r) // 2, (t + b) // 2
            ok = self._executor.scroll(delta, x=x, y=y, horizontal=bool(action.get("horizontal", False)))
            return ok, f"Scroll {'down' if delta < 0 else 'up'} ({abs(delta)})"

        if op == "type":
            text = str(action.get("text", ""))
            enter = bool(action.get("enter", False))
            focused_doc = any(e.is_focused and e.role == "doc" for e in uia_snap.elements)
            if focused_doc and uia_snap.window and uia_snap.window.process_name.lower() in ("chrome.exe", "msedge.exe"):
                return False, "No focused input. Focus the destination window or choose an editable field."
            writer = self._executor.type_document if focused_doc else self._executor.type_text
            ok = writer(text, press_enter=enter)
            return ok, summarize_action(action)

        if op == "hotkey":
            keys = str(action.get("keys", ""))
            ok = self._executor.hotkey(keys)
            return ok, f"Hotkey {keys}"

        if op == "key":
            key = str(action.get("key", ""))
            ok = self._executor.press_key(key)
            return ok, f"Key {key}"

        if op == "wait":
            ms = int(action.get("ms", 250))
            ok = self._executor.interruptible_wait(ms)
            return ok, f"Wait {ms}ms"

        return False, f"Unknown op '{op}'"
