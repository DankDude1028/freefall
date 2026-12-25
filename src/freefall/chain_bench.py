"""Live Speculative Voice + Real-Web Long-Horizon Task-Chaining Benchmark (`freefall-chain`).

Tests the exact real-world human workflow:
  Turn 1 (Speculative Act-As-You-Speak + Live YouTube):
    Simulated streaming partial voice transcripts fire Tier-0 speculative actions
    MID-SPEECH before the final command submits:
      "Open Google Chrome, go to YouTube, and play the newest Cleetus McFarland video"
  Turn 2 (Conversational Session Chaining):
      "Alright close it out"
  Turn 3 (Seamless Cross-App Follow-Up):
      "Now open Calculator, figure out what 18 percent of 475 is, and copy the answer."

Runs strictly with `direct_resolver=False` (pure local model + Freefall exoskeleton).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import statistics
import subprocess
import threading
import time
from typing import Any

from freefall.agent.loop import AgentCallbacks, AgentController, TelemetryEvent
from freefall.agent.safety import RiskAssessment
from freefall.capture.screen import ScreenCapturer
from freefall.capture.uia import UIAExtractor
from freefall.config import load_config
from freefall.input.executor import InputExecutor
from freefall.input.monitor import HardwareSafetyMonitor
from freefall.voice.speculative import SpeculativeClauseDispatcher
from freefall.win32_utils import (
    enable_dpi_awareness,
    get_clipboard_text,
    get_foreground_window_info,
    list_visible_windows,
    set_clipboard_text,
)


@dataclass
class ChainTurnResult:
    turn: int
    name: str
    prompt: str
    passed: bool
    speculative_actions: list[str]
    speculative_ms: float
    post_speech_s: float
    steps: int
    vision_steps: int
    avg_reaction_ms: float
    detail: str


def _inspect_chrome_youtube(uia: UIAExtractor) -> tuple[bool, str]:
    """Check whether Chrome is showing a real YouTube watch/video page."""
    fg = get_foreground_window_info()
    snap = uia.snapshot()
    title = fg.title if fg else ""
    proc = fg.process_name.lower() if fg else ""
    # Check address bar value in UIA elements (Chrome exposes Address and search bar as input/edit)
    addr = ""
    for el in snap.elements:
        if "address" in el.name.lower() and el.value:
            addr = el.value
            break
    vis_text = " ".join(e.name for e in snap.elements[:30])
    combined = f"{title} | {addr}".lower()
    is_watch = (
        ("youtube.com/watch" in addr.lower() or "youtu.be/" in addr.lower())
        or (
            "youtube" in title.lower()
            and "chrome" in proc
            and not title.lower().strip().startswith("youtube - google chrome")
            and "results" not in addr.lower()
            and bool(re.search(r"(cleetus|mcfarland|freedom factory|dale|leroy|mullet|ruby|eagle|c8|drag|race|truck|jet|boat|plane|build|hp)", combined, re.I))
        )
    )
    if not is_watch and "youtube" in title.lower() and "chrome" in proc:
        # Also check if a YouTube video player / Subscribe button is visible on a Cleetus watch page
        if ("watch" in addr.lower() or ("subscribe" in vis_text.lower() and "cleetus" in (title + " " + vis_text).lower())):
            is_watch = True
    return is_watch, f"proc={proc}, title={title!r}, url={addr!r}"


def run_chain_benchmark(model_hint: str = "", out_path: str = "", max_steps: int = 16) -> dict[str, Any]:
    enable_dpi_awareness()
    cfg = load_config()
    cfg.speed.preset = "turbo"
    cfg.speed.direct_resolver = False
    cfg.speed.max_steps_per_task = max_steps
    if model_hint:
        cfg.llm.model = model_hint

    capturer = ScreenCapturer(prefer_dxgi=True)
    uia = UIAExtractor(max_elements=cfg.uia.max_elements)
    executor = InputExecutor()
    monitor = HardwareSafetyMonitor(mouse_override_px=99999, keyboard_override=False)
    executor.set_abort_event(monitor.abort_event)
    monitor.start()

    done_ev = threading.Event()
    tels: list[TelemetryEvent] = []
    ctrl_ref: list[AgentController] = []

    def _on_state(state: str, detail: str) -> None:
        if state == "idle":
            done_ev.set()

    def _on_confirm(risk: RiskAssessment) -> None:
        if ctrl_ref:
            ctrl_ref[0].resolve_confirmation(False)

    cb = AgentCallbacks(
        on_state=_on_state,
        on_log=lambda k, m: print(f"    [{k.upper():<6}] {m}", flush=True),
        on_telemetry=lambda ev: tels.append(ev),
        on_confirm_needed=_on_confirm,
    )
    ctrl = AgentController(cfg, capturer, uia, executor, monitor, cb)
    ctrl_ref.append(ctrl)
    ctrl.start()

    t_boot = time.perf_counter()
    while time.perf_counter() - t_boot < 45.0:
        if ctrl.llm_client.active_model is not None:
            break
        time.sleep(0.25)
    if ctrl.llm_client.active_model is None:
        raise RuntimeError("Backend failed to start")

    model_name = Path(ctrl.llm_client.active_model.id).name
    print("=" * 88)
    print("  FREEFALL LIVE SPECULATIVE VOICE + LONG-HORIZON CHAIN TEST")
    print(f"  model={model_name} | direct_resolver=False | Live Chrome + YouTube + Calculator")
    print("=" * 88)

    results: list[ChainTurnResult] = []
    prev_clip = get_clipboard_text()

    def _run_turn(goal: str, timeout_s: float = 45.0) -> tuple[float, list[TelemetryEvent]]:
        tels.clear()
        done_ev.clear()
        t0 = time.perf_counter()
        ctrl.submit_command(goal)
        if not done_ev.wait(timeout=timeout_s):
            ctrl.abort("Chain turn timeout")
            time.sleep(0.3)
        return time.perf_counter() - t0, list(tels)

    try:
        # ------------------------------------------------------------------
        # TURN 1: Speculative Act-As-You-Speak + Live YouTube Cleetus Video
        # ------------------------------------------------------------------
        print("\n--- [Turn 1/3] Speculative Voice + Live YouTube (Newest Cleetus McFarland) ---", flush=True)
        spec = SpeculativeClauseDispatcher()
        spec_fired: list[str] = []
        t_spec_start = time.perf_counter()
        first_spec_ms = 0.0

        partials = [
            (0.00, "Open Google Chrome,"),
            (0.45, "Open Google Chrome, go to YouTube, and"),
            (0.95, "Open Google Chrome, go to YouTube, and play the newest Cleetus McFarland video"),
        ]
        t_speech0 = time.perf_counter()
        for delay_s, partial in partials:
            wait = delay_s - (time.perf_counter() - t_speech0)
            if wait > 0:
                time.sleep(wait)
            print(f"    [VOICE ] Partial ({delay_s:.2f}s): \"{partial}\"", flush=True)
            for act in spec.feed_partial(partial):
                t_a = time.perf_counter()
                ok_s, note_s = ctrl.execute_speculative(act)
                if ok_s:
                    if not first_spec_ms:
                        first_spec_ms = (time.perf_counter() - t_spec_start) * 1000.0
                    spec_fired.append(f"{act['op']}:{note_s} ({(time.perf_counter()-t_a)*1000:.0f}ms)")

        # Allow browser launch / YouTube page mount briefly just as real speech trailing pause finishes
        time.sleep(1.2)
        goal1 = "Open Google Chrome, go to YouTube, and play the newest Cleetus McFarland video"
        w1, st1 = _run_turn(goal1, timeout_s=50.0)
        time.sleep(1.0)
        ok1, det1 = _inspect_chrome_youtube(uia)
        rx1 = [t.reaction_ms or t.ttfa_ms for t in st1 if (t.reaction_ms or t.ttfa_ms) > 0]
        r1 = ChainTurnResult(
            turn=1,
            name="Speculative_Chrome_YouTube_Cleetus",
            prompt=goal1,
            passed=ok1,
            speculative_actions=spec_fired,
            speculative_ms=round(first_spec_ms, 1),
            post_speech_s=round(w1, 2),
            steps=len(st1),
            vision_steps=sum(1 for t in st1 if t.vision_active),
            avg_reaction_ms=round(statistics.mean(rx1), 1) if rx1 else 0.0,
            detail=det1,
        )
        results.append(r1)
        print(f"  => [{'PASS' if ok1 else 'FAIL'}] Turn 1 (spec={first_spec_ms:.0f}ms, post={w1:.2f}s, {r1.steps} stp) {det1}", flush=True)

        # ------------------------------------------------------------------
        # TURN 2: Conversational Follow-Up ("Alright close it out")
        # ------------------------------------------------------------------
        print("\n--- [Turn 2/3] Session Follow-Up: 'Alright close it out' ---", flush=True)
        fg_before = get_foreground_window_info()
        title_before = fg_before.title if fg_before else ""
        goal2 = "Alright close it out"
        w2, st2 = _run_turn(goal2, timeout_s=20.0)
        time.sleep(0.5)
        fg_after = get_foreground_window_info()
        title_after = fg_after.title if fg_after else ""
        hwnd_before = fg_before.hwnd if fg_before else 0
        hwnd_after = fg_after.hwnd if fg_after else 0
        tab_or_win_closed = bool(title_before) and (title_after != title_before or hwnd_after != hwnd_before)
        ok2 = tab_or_win_closed and any(t.inputs > 0 for t in st2)
        rx2 = [t.reaction_ms or t.ttfa_ms for t in st2 if (t.reaction_ms or t.ttfa_ms) > 0]
        r2 = ChainTurnResult(
            turn=2,
            name="FollowUp_Close_It_Out",
            prompt=goal2,
            passed=ok2,
            speculative_actions=[],
            speculative_ms=0.0,
            post_speech_s=round(w2, 2),
            steps=len(st2),
            vision_steps=sum(1 for t in st2 if t.vision_active),
            avg_reaction_ms=round(statistics.mean(rx2), 1) if rx2 else 0.0,
            detail=f"before={title_before!r} -> after={title_after!r}",
        )
        results.append(r2)
        print(f"  => [{'PASS' if ok2 else 'FAIL'}] Turn 2 ({w2:.2f}s, {r2.steps} stp) {r2.detail}", flush=True)

        # ------------------------------------------------------------------
        # TURN 3: Cross-App Chained Task (Calculator 18% of 475 -> clipboard)
        # ------------------------------------------------------------------
        print("\n--- [Turn 3/3] Chained Cross-App Task (Calculator 18% of 475) ---", flush=True)
        set_clipboard_text("")
        goal3 = "Now open Calculator, figure out what 18 percent of 475 is, and copy the answer."
        w3, st3 = _run_turn(goal3, timeout_s=28.0)
        time.sleep(0.4)
        clip = (get_clipboard_text() or "").strip()
        ok3 = "85.5" in clip.replace(",", "")
        rx3 = [t.reaction_ms or t.ttfa_ms for t in st3 if (t.reaction_ms or t.ttfa_ms) > 0]
        r3 = ChainTurnResult(
            turn=3,
            name="Chained_Calculator_Percent",
            prompt=goal3,
            passed=ok3,
            speculative_actions=[],
            speculative_ms=0.0,
            post_speech_s=round(w3, 2),
            steps=len(st3),
            vision_steps=sum(1 for t in st3 if t.vision_active),
            avg_reaction_ms=round(statistics.mean(rx3), 1) if rx3 else 0.0,
            detail=f"clipboard={clip!r}",
        )
        results.append(r3)
        print(f"  => [{'PASS' if ok3 else 'FAIL'}] Turn 3 ({w3:.2f}s, {r3.steps} stp) clipboard={clip!r}", flush=True)
    finally:
        # Cleanly close Calculator if open and restore user's clipboard
        subprocess.run(["taskkill", "/IM", "CalculatorApp.exe", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if prev_clip is not None:
            set_clipboard_text(prev_clip)
        ctrl.stop_service()
        monitor.stop()
        uia.close()
        capturer.close()

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    wall_total = round(sum(r.post_speech_s for r in results), 2)
    print("\n" + "=" * 88)
    print(f"  LIVE SPECULATIVE + CHAIN SCORECARD: {model_name}")
    print("=" * 88)
    for r in results:
        print(f"  [{'PASS' if r.passed else 'FAIL'}] Turn {r.turn} {r.name:<34} | post={r.post_speech_s:>5.2f}s | spec={r.speculative_ms:>4.0f}ms | {r.steps:>2} stp | {r.detail[:56]}")
    print("-" * 88)
    print(f"  Chain Pass Rate : {passed}/{total} ({passed/total*100:.1f}%) | Post-Speech Wall: {wall_total:.2f}s")
    print("=" * 88)

    report = {
        "suite": "live_speculative_youtube_chain",
        "model": model_name,
        "direct_resolver": False,
        "turns_passed": passed,
        "turns_total": total,
        "post_speech_wall_s": wall_total,
        "turns": [asdict(r) for r in results],
    }
    out = Path(out_path) if out_path else (Path.cwd() / "chain_report.json")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved report: {out}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Live Speculative Voice + YouTube Chained Benchmark")
    parser.add_argument("--model", type=str, default="", help="Preferred local GGUF model hint")
    parser.add_argument("--out", type=str, default="", help="Output JSON report path")
    args = parser.parse_args()
    run_chain_benchmark(model_hint=args.model, out_path=args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
