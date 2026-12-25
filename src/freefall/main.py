"""Freefall main desktop application entrypoint."""

from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import socket
import sys
import threading

from freefall.win32_utils import enable_dpi_awareness

_SINGLE_INSTANCE_PORT = 47831


def _try_summon_existing() -> bool:
    """If Freefall is already running, tell it to summon the HUD and return True."""
    try:
        with socket.create_connection(("127.0.0.1", _SINGLE_INSTANCE_PORT), timeout=0.35) as sock:
            sock.sendall(b"SUMMON\n")
            return True
    except OSError:
        return False


def _already_running() -> bool:
    try:
        socket.create_connection(("127.0.0.1", _SINGLE_INSTANCE_PORT), timeout=0.35).close()
        return True
    except OSError:
        return False


def _start_instance_listener(on_summon, on_quit=None) -> socket.socket | None:
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", _SINGLE_INSTANCE_PORT))
        srv.listen(4)
    except OSError:
        return None

    def _serve() -> None:
        while True:
            try:
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(64)
                    # Whole-message match: a web page can reach this port, but cannot send only this.
                    if data == b"SUMMON\n":
                        on_summon()
                    elif data == b"QUIT\n" and on_quit is not None:
                        on_quit()
            except OSError:
                break

    threading.Thread(target=_serve, name="freefall-ipc", daemon=True).start()
    return srv


def _find_icon_path() -> Path | None:
    here = Path(__file__).resolve()
    for base in (here.parent.parent.parent, Path.cwd()):
        for name in ("assets/freefall.ico", "assets/freefall.png"):
            p = base / name
            if p.exists():
                return p
    return None


def _ensure_stdio_for_pythonw() -> None:
    """Under pythonw.exe (no console), stdout/stderr are None; redirect to a log file so tqdm/libs never crash."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir = Path.home() / ".freefall"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = open(log_dir / "freefall.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file
    except Exception:
        pass


def main() -> int:
    _ensure_stdio_for_pythonw()
    # Enable Per-Monitor DPI v2 and set explicit AppUserModelID for Windows taskbar grouping
    enable_dpi_awareness()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Freefall.Desktop.App")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Freefall: say it or type it, and it happens on your PC")
    parser.add_argument("--config", type=str, default=None, help="Path to config.yaml")
    parser.add_argument("--no-voice", action="store_true", help="Disable microphone / local Whisper STT")
    parser.add_argument(
        "--backend",
        choices=["auto", "llama", "lmstudio", "strata", "ollama"],
        default=None,
        help="Inference backend (default: llama — headless CUDA 12 llama-server)",
    )
    parser.add_argument("--quiet", action="store_true", help="Start out of sight (used when opening at sign-in)")
    parser.add_argument("--model", type=str, default=None, help="Override LLM model id")
    args = parser.parse_args()

    if args.quiet and _already_running():
        return 0
    if _try_summon_existing():
        return 0

    from PySide6.QtGui import QAction, QIcon
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    from freefall.agent.loop import AgentCallbacks, AgentController
    from freefall.capture.screen import ScreenCapturer
    from freefall.capture.uia import UIAExtractor
    from freefall.config import load_config
    from freefall.input.executor import InputExecutor
    from freefall.input.monitor import HardwareSafetyMonitor
    from freefall.ui.hud import CommandHUD
    from freefall.ui.overlay import VisualOverlay
    from freefall.ui import theme
    from freefall.ui.settings import SettingsWindow
    from freefall.ui.setup_window import SetupWindow
    from freefall import setup
    from freefall.llm.launcher import has_fast_engine, has_model, own_engine, server_running
    from freefall.ui.signals import UISignals
    from freefall.voice.audio import VoicePipeline
    from freefall.voice.cues import SpatialSoundCues
    from freefall.voice.stt import voice_on_disk
    from freefall.voice.tts import LocalTTS
    from freefall.win32_utils import get_window_rect, pass_clicks_through
    from freefall.agent.memory import UserMemory

    cfg = load_config(args.config)
    if args.no_voice:
        cfg.voice.enabled = False
    if args.backend:
        cfg.llm.backend = args.backend
    if args.model:
        cfg.llm.model = args.model

    # Choices made in Settings outlive a restart. config.yaml holds the defaults.
    saved = UserMemory(cfg.memory.path or None, enabled=cfg.memory.enabled)
    if saved.get_setting("speed") in ("turbo", "fast", "careful"):
        cfg.speed.preset = saved.get_setting("speed")
    if isinstance(saved.get_setting("spoken_replies"), bool):
        cfg.voice.tts_enabled = saved.get_setting("spoken_replies")
    if isinstance(saved.get_setting("sounds"), bool):
        cfg.voice.sound_cues_enabled = saved.get_setting("sounds")
    model = saved.get_setting("model")
    if not args.model and cfg.llm.backend == "llama" and isinstance(model, str) and Path(model).is_file():
        cfg.llm.model = model
    if isinstance(saved.get_setting("web_lookup"), bool):
        cfg.web.enabled = saved.get_setting("web_lookup")
    if isinstance(saved.get_setting("plan_ahead"), bool):
        cfg.planner.mode = "auto" if saved.get_setting("plan_ahead") else "off"

    app = QApplication(sys.argv)
    app.setApplicationName("Freefall")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(theme.font(14))
    icon_path = _find_icon_path()
    app_icon = QIcon(str(icon_path)) if icon_path else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    signals = UISignals()
    overlay = VisualOverlay(cfg.ui)
    capturer = ScreenCapturer(prefer_dxgi=True)
    uia = UIAExtractor(
        max_elements=cfg.uia.max_elements,
        include_offscreen=cfg.uia.include_offscreen,
    )
    executor = InputExecutor()

    # Forward declarations wired via closures
    controller_holder: list[AgentController] = []
    voice_holder: list[VoicePipeline] = []
    tts = LocalTTS(enabled=cfg.voice.tts_enabled, rate=cfg.voice.tts_rate)
    cues = SpatialSoundCues(enabled=cfg.voice.sound_cues_enabled)

    def _on_override(reason: str) -> None:
        tts.stop_speaking()
        cues.play("override")
        if controller_holder:
            controller_holder[0].pause(reason)

    def _on_kill(reason: str) -> None:
        tts.stop_speaking()
        cues.play("override")
        if controller_holder:
            controller_holder[0].abort(f"Kill switch: {reason}")
        signals.kill_pressed.emit()

    def _on_ptt_down() -> None:
        tts.stop_speaking()
        cues.play("ptt")
        if voice_holder:
            voice_holder[0].ptt_press()

    def _on_ptt_up() -> None:
        if voice_holder:
            voice_holder[0].ptt_release()

    monitor = HardwareSafetyMonitor(
        mouse_override_px=cfg.safety.mouse_override_px,
        keyboard_override=cfg.safety.keyboard_override,
        double_esc_window_ms=cfg.safety.double_esc_window_ms,
        on_human_override=_on_override,
        on_kill_switch=_on_kill,
        on_ptt_down=_on_ptt_down,
        on_ptt_up=_on_ptt_up,
        on_toggle_hud=signals.toggle_hud.emit,
    )
    executor.set_abort_event(monitor.abort_event)

    callbacks = AgentCallbacks(
        on_state=signals.state_changed.emit,
        on_log=signals.log_event.emit,
        on_reticle=signals.reticle_event.emit,
        on_highlight=signals.highlight_event.emit,
        on_annotation=signals.annotation_event.emit,
        on_confirm_needed=signals.confirm_needed.emit,
        on_model_ready=signals.model_ready.emit,
        on_problem=signals.problem.emit,
        on_speak=tts.speak,
        on_mission=signals.mission_event.emit,
        on_spec_pill=signals.spec_pill_event.emit,
        on_clear_marks=signals.clear_marks.emit,
    )

    controller = AgentController(
        cfg=cfg,
        capturer=capturer,
        uia=uia,
        executor=executor,
        monitor=monitor,
        callbacks=callbacks,
    )
    controller_holder.append(controller)

    voice = VoicePipeline(
        cfg=cfg.voice,
        on_preview=signals.voice_preview.emit,
        on_transcript=signals.voice_transcript.emit,
        on_spectrum=signals.voice_spectrum.emit,
        on_listening=signals.voice_listening.emit,
        on_status=lambda msg: signals.log_event.emit("system", msg),
        on_problem=signals.voice_problem.emit,
        # Holding the talk key silences Freefall at once. When always listening, the sound that started
        # may be its own voice, so it keeps talking until real words from someone else arrive.
        on_speech_start=lambda: tts.stop_speaking() if voice_holder and voice_holder[0].is_push_to_talk else None,
        # Nothing starts early while someone is still learning the keys.
        on_speculative=lambda action: None if practising() else controller.execute_speculative(action),
    )
    voice_holder.append(voice)

    memory = controller.memory
    settings_holder: list[SettingsWindow] = []
    setup_holder: list[SetupWindow] = []
    asked_model: list[str] = []  # the model just picked in Settings, saved once it has loaded

    def practising() -> bool:
        return bool(setup_holder) and setup_holder[0].phase == "ready"

    def _submit(text: str) -> None:
        if practising():
            memory.set_setting("welcomed", True)
            setup_holder[0].step_aside()  # out of the way before Freefall looks at the screen
            hud.show()
        tts.stop_speaking()
        controller.submit_command(text)

    def _set_listening(on: bool) -> None:
        if (voice.mode == "hands_free") != on:
            voice.toggle_mode()

    def _set_speed(preset: str) -> None:
        controller.set_speed_preset(preset)
        memory.set_setting("speed", preset)

    def _set_spoken(on: bool) -> None:
        tts.set_enabled(on)
        memory.set_setting("spoken_replies", on)

    def _set_sounds(on: bool) -> None:
        if cues.enabled != on:
            cues.toggle()
        memory.set_setting("sounds", on)

    def _set_plan(on: bool) -> None:
        controller.set_planner_mode("auto" if on else "off")
        memory.set_setting("plan_ahead", on)

    def _set_web(on: bool) -> None:
        cfg.web.enabled = on
        memory.set_setting("web_lookup", on)

    def _switch_model(model_id: str) -> None:
        if controller.is_running:
            hud.notice("Finish or stop the current task, then switch models.")
            return
        asked_model[:] = [model_id]
        controller.switch_model(model_id)

    def _local_models() -> list[dict]:
        return controller.llm_client.list_local_models_metadata()

    def _open_settings() -> None:
        if settings_holder and settings_holder[0].isVisible():
            settings_holder[0].raise_()
            settings_holder[0].activateWindow()
            return
        active = controller.llm_client.active_model
        win = SettingsWindow(
            speed=cfg.speed.preset,
            spoken_replies=tts.enabled,
            sounds=cues.enabled,
            always_listen=voice.mode == "hands_free",
            voice_available=cfg.voice.enabled,
            plan_ahead=cfg.planner.mode != "off",
            instructions=str(memory.get_setting("instructions", "") or ""),
            on_speed=_set_speed,
            on_spoken_replies=_set_spoken,
            on_sounds=_set_sounds,
            on_always_listen=_set_listening,
            on_plan_ahead=_set_plan,
            on_instructions=lambda text: memory.set_setting("instructions", text),
            on_model=_switch_model,
            opens_at_sign_in=setup.opens_at_sign_in(),
            on_sign_in=setup.set_open_at_sign_in,
            on_show_keys=_show_keys,
            web_lookup=cfg.web.enabled,
            on_web_lookup=_set_web,
        )
        if not app_icon.isNull():
            win.setWindowIcon(app_icon)
        win.set_models(_local_models(), active.id if active else "")
        settings_holder[:] = [win]
        win.show()
        win.activateWindow()

    menu = QMenu()
    act_show = QAction("Open Freefall\tAlt+Space", menu)
    act_stop = QAction("Stop the current task\tEsc twice", menu)
    act_clear = QAction("Clear drawings", menu)
    act_settings = QAction("Settings", menu)
    act_quit = QAction("Quit Freefall", menu)
    for act in (act_show, act_stop, act_clear, None, act_settings, act_quit):
        menu.addAction(act) if act is not None else menu.addSeparator()
    act_stop.triggered.connect(lambda: controller.abort("Stopped"))
    act_clear.triggered.connect(overlay.clear_annotations)
    act_settings.triggered.connect(_open_settings)
    act_quit.triggered.connect(app.quit)

    def _show_menu(at) -> None:
        act_stop.setEnabled(controller.is_running)
        menu.popup(at)

    menu.aboutToShow.connect(lambda: act_stop.setEnabled(controller.is_running))

    hud = CommandHUD(
        cfg=cfg,
        on_submit=_submit,
        on_stop=lambda: (tts.stop_speaking(), controller.abort("Stopped")),
        on_confirm=controller.resolve_confirmation,
        on_resume=controller.resume,
        on_mic=lambda: _set_listening(voice.mode != "hands_free"),
        on_menu=_show_menu,
        memory=memory,
        voice_available=cfg.voice.enabled,
        last_touched=lambda: monitor.last_human_commit,
    )
    act_show.triggered.connect(lambda: _summon())

    # The bar floats over other apps. If Freefall needs to click something beneath it, let that click through.
    hud_hwnd = int(hud.winId())

    def _clear_the_way(points: list[tuple[int, int]]) -> None:
        l, t, r, b = get_window_rect(hud_hwnd)
        if any(l <= x < r and t <= y < b for x, y in points):
            pass_clicks_through(hud_hwnd, 0.6)

    executor.set_pointer_guard(_clear_the_way)

    def _on_state(state: str, detail: str) -> None:
        overlay.set_state(state)
        hud.set_state(state, detail)

    def _on_log(kind: str, message: str) -> None:
        print(f"[{kind}] {message}", flush=True)
        if kind == "done":
            cues.play("done")
        elif kind in ("reply", "ask"):
            hud.show_reply(message, asking=kind == "ask")

    def _on_problem(text: str, fix: str) -> None:
        asked_model.clear()
        if settings_holder and settings_holder[0].isVisible():
            active = controller.llm_client.active_model
            settings_holder[0].set_models(_local_models(), active.id if active else "")
        if setup_holder and setup_holder[0].phase == "load":
            window = setup_holder[0]
            again = lambda: (window.show_loading(), controller.retry_model())  # noqa: E731
            # Another app's engine may be too old for this model. Our own always matches it.
            if own_engine() is None and cfg.llm.backend in ("llama", "auto"):
                gpu = setup.find_gpu()
                items = setup.missing(False, True, True, gpu)
                window.show_problem(text, again, "Get Freefall's engine", lambda: window.show_start(items, gpu))
            else:
                window.show_problem(text, again)
        elif fix == "setup":
            hud.notice(text, "Fix", _open_setup)
        else:
            hud.notice(text)

    def _on_voice_problem(text: str) -> None:
        if practising():
            setup_holder[0].voice_problem(text or "Voice needs a small download first")
        elif text:
            hud.notice(text)
        else:
            hud.notice("Voice needs a small download first.", "Add voice", _open_setup)

    def _on_model_ready(info) -> None:
        hud.model_ready()
        if asked_model and Path(asked_model[0]).stem.lower() in info.id.lower():
            memory.set_setting("model", asked_model.pop())
        if setup_holder and setup_holder[0].phase == "load":
            _show_keys(first_time=True)
        if settings_holder and settings_holder[0].isVisible():
            settings_holder[0].set_models(_local_models(), info.id)

    def _on_listening(active: bool) -> None:
        cues.set_mic_active(active)
        if practising():
            if active:
                setup_holder[0].tried("talk")
            setup_holder[0].push_levels([0.0] * 5, active)
            return
        hud.set_listening(active)

    def _on_transcript(text: str, _ms: float) -> None:
        if tts.heard_itself(text):
            return  # the microphone picked up Freefall's own voice
        tts.stop_speaking()
        hud.show_transcript(text)
        _submit(text)

    def _on_confirm(risk) -> None:
        cues.play("confirm")
        hud.show_confirm(risk)

    def _on_levels(_level: float, bands: list, talking: bool) -> None:
        (setup_holder[0] if practising() else hud).push_levels(bands, talking)

    # ---------- setup and the introduction

    live: list[bool] = []

    def _go_live(show_bar: bool) -> None:
        """Start the model and the ears. Safe to call again after setup added something."""
        if live:
            controller.retry_model()
            voice.warm_up() if voice.has_microphone else voice.start()
            return
        live.append(True)
        overlay.show()
        if show_bar:
            hud.show()
        monitor.start()
        controller.start()
        voice.start()

    def _summon() -> None:
        window = setup_holder[0] if setup_holder else None
        if window is not None and window.phase not in ("ready", "closed"):
            window.showNormal()
            window.raise_()
            window.activateWindow()
            return
        if window is not None:
            window.tried("open")
        hud.toggle_summon()

    def _after_setup() -> None:
        memory.set_setting("welcomed", True)
        _go_live(False) if not live else None
        if not hud.isVisible() or not hud.isActiveWindow():
            hud.toggle_summon()

    def _without_voice() -> None:
        """They would rather type. The mic button offers the download again if they change their mind."""
        memory.set_setting("skip_voice", True)
        if not live:
            _go_live(True)
            if not memory.get_setting("welcomed"):
                _show_keys()

    def _new_window() -> SetupWindow:
        if setup_holder:
            setup_holder[0].phase = "closed"
            setup_holder[0].hide()
            setup_holder[0].deleteLater()
        window = SetupWindow(
            on_ready_to_load=lambda: (hud.model_starting(), _go_live(False)),
            on_done=_after_setup,
            on_quit=(lambda: None) if live else app.quit,
            on_skip=_without_voice,
            leave_label="Not now" if live else "Quit",
            voice_wanted=cfg.voice.enabled,
        )
        if not app_icon.isNull():
            window.setWindowIcon(app_icon)
        setup_holder[:] = [window]
        return window

    def _show_keys(first_time: bool = False) -> None:
        window = setup_holder[0] if first_time and setup_holder else _new_window()
        window.show_ready(voice.has_microphone, first_time, setup.opens_at_sign_in())
        window.show()
        window.raise_()
        window.activateWindow()

    def _missing() -> list[setup.Item]:
        local = cfg.llm.backend in ("llama", "auto") and cfg.llm.auto_start_backend
        has_voice = not cfg.voice.enabled or voice_on_disk(cfg.voice)
        if local and controller.llm_client.active_model is None and server_running():
            local = False  # a model is already being served on this PC
        if not local or (controller.llm_client.active_model is not None and has_voice):
            return []
        return setup.missing(has_fast_engine(), has_model(cfg.llm.model), has_voice, setup.find_gpu())

    def _open_setup() -> None:
        """Opened from the bar: fetch what is missing, or start the model again if nothing is."""
        items = _missing()
        if not items:
            hud.model_starting()
            controller.retry_model()
            return
        window = _new_window()
        window.show_start(items, setup.find_gpu(), only_voice=all(i.what == "voice" for i in items))
        window.show()
        window.activateWindow()

    # Every signal arrives on the Qt thread, whichever thread sent it
    signals.state_changed.connect(_on_state)
    signals.log_event.connect(_on_log)
    signals.reticle_event.connect(overlay.add_reticle)
    signals.highlight_event.connect(overlay.add_highlight)
    signals.annotation_event.connect(overlay.add_annotation)
    signals.clear_marks.connect(overlay.clear_annotations)
    signals.confirm_needed.connect(_on_confirm)
    signals.model_ready.connect(_on_model_ready)
    signals.mission_event.connect(hud.update_mission)
    signals.spec_pill_event.connect(lambda _pid, _label, st, _ms: cues.play("spec") if st == "verified" else None)
    signals.voice_spectrum.connect(_on_levels)
    signals.problem.connect(_on_problem)
    signals.voice_problem.connect(_on_voice_problem)
    signals.kill_pressed.connect(lambda: setup_holder[0].tried("stop") if practising() else None)
    signals.voice_listening.connect(_on_listening)
    signals.voice_preview.connect(lambda text: setup_holder[0].heard(text) if practising() else hud.show_transcript(text))
    signals.voice_transcript.connect(_on_transcript)
    signals.toggle_hud.connect(_summon)

    # System tray icon + single-instance summon listener
    ipc_sock = _start_instance_listener(signals.toggle_hud.emit, signals.quit_asked.emit)
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable() and not app_icon.isNull():
        tray = QSystemTrayIcon(app_icon, app)
        tray.setToolTip("Freefall (Alt+Space)")
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: _summon()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()

    signals.quit_asked.connect(app.quit)

    # Start. A PC that lacks something gets the setup window first, and nothing else on screen.
    tts.start()
    needs = _missing()
    only_voice = all(i.what == "voice" for i in needs)
    if needs and not (only_voice and (args.quiet or memory.get_setting("skip_voice"))):
        _open_setup()
    else:
        _go_live(show_bar=not args.quiet)
        if not memory.get_setting("welcomed") and not args.quiet:
            _show_keys()

    def _cleanup() -> None:
        tts.stop()
        if ipc_sock is not None:
            try:
                ipc_sock.close()
            except Exception:
                pass
        if tray is not None:
            tray.hide()
        voice.stop()
        controller.stop_service()
        monitor.stop()
        uia.close()
        capturer.close()

    app.aboutToQuit.connect(_cleanup)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
