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


def _start_instance_listener(on_summon) -> socket.socket | None:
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
                    if b"SUMMON" in data:
                        on_summon()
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

    parser = argparse.ArgumentParser(description="Freefall — Lightning-fast local Windows Skydive agent")
    parser.add_argument("--config", type=str, default=None, help="Path to config.yaml")
    parser.add_argument("--no-voice", action="store_true", help="Disable microphone / local Whisper STT")
    parser.add_argument(
        "--backend",
        choices=["auto", "llama", "lmstudio", "strata", "ollama"],
        default=None,
        help="Inference backend (default: llama — headless CUDA 12 llama-server)",
    )
    parser.add_argument("--model", type=str, default=None, help="Override LLM model id")
    args = parser.parse_args()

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
    from freefall.ui.signals import UISignals
    from freefall.voice.audio import VoicePipeline
    from freefall.voice.cues import SpatialSoundCues
    from freefall.voice.tts import LocalTTS

    cfg = load_config(args.config)
    if args.no_voice:
        cfg.voice.enabled = False
    if args.backend:
        cfg.llm.backend = args.backend
    if args.model:
        cfg.llm.model = args.model

    app = QApplication(sys.argv)
    app.setApplicationName("Freefall")
    app.setQuitOnLastWindowClosed(False)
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
            controller_holder[0].abort(f"Human override: {reason}")

    def _on_kill(reason: str) -> None:
        tts.stop_speaking()
        cues.play("override")
        if controller_holder:
            controller_holder[0].abort(f"Kill switch: {reason}")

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
        on_telemetry=signals.telemetry_event.emit,
        on_confirm_needed=signals.confirm_needed.emit,
        on_model_ready=signals.model_ready.emit,
        on_speak=tts.speak,
        on_mission=signals.mission_event.emit,
        on_spec_pill=signals.spec_pill_event.emit,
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
        on_speech_start=tts.stop_speaking,
        on_speculative=controller.execute_speculative,
    )
    voice_holder.append(voice)

    def _cycle_planner_mode() -> str:
        order = ("auto", "always", "off")
        cur = cfg.planner.mode
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "auto"
        return controller.set_planner_mode(nxt)

    hud = CommandHUD(
        cfg=cfg,
        on_submit=lambda txt: (
            tts.stop_speaking(),
            signals.subtitle_event.emit("YOU", txt),
            controller.submit_command(txt),
        ),
        on_stop=lambda: (tts.stop_speaking(), controller.abort("Stopped from HUD")),
        on_confirm=controller.resolve_confirmation,
        on_model_select=controller.switch_model,
        on_refresh_models=lambda: controller.refresh_models(signals.models_listed.emit),
        on_speed_change=controller.set_speed_preset,
        on_voice_mode_toggle=voice.toggle_mode,
        on_tts_toggle=tts.toggle,
        on_cues_toggle=cues.toggle,
        on_planner_toggle=_cycle_planner_mode,
        memory=controller.memory,
    )
    hud.set_local_models(controller.llm_client.list_local_models_metadata())

    # Wire cross-thread signals into Qt main thread
    signals.state_changed.connect(lambda st, det: (overlay.set_state(st), hud.set_state(st, det)))
    signals.log_event.connect(
        lambda kind, msg: (
            hud.append_log(kind, msg),
            cues.play("done") if kind == "done" else None,
            overlay.set_subtitle("FREEFALL", msg, 3.0) if kind in ("say", "done", "ask", "warn") else None,
        )
    )
    signals.reticle_event.connect(overlay.add_reticle)
    signals.highlight_event.connect(
        lambda l, t, r, b, lbl, col: overlay.add_highlight(l, t, r, b, lbl, col)
    )
    signals.annotation_event.connect(overlay.add_annotation)
    signals.subtitle_event.connect(overlay.set_subtitle)
    signals.telemetry_event.connect(hud.update_telemetry)
    signals.confirm_needed.connect(lambda risk: (cues.play("confirm"), hud.show_confirm(risk)))
    signals.model_ready.connect(
        lambda info: (
            hud.set_model_info(info),
            hud.set_local_models(controller.llm_client.list_local_models_metadata(), info.id),
        )
    )
    signals.models_listed.connect(
        lambda mods, act: (
            hud.set_model_list(mods, act),
            hud.set_local_models(controller.llm_client.list_local_models_metadata(), act),
        )
    )
    signals.mission_event.connect(hud.update_mission)
    signals.spec_pill_event.connect(
        lambda pid, lbl, st, ms: (
            cues.play("spec") if st == "verified" else None,
            hud.upsert_spec_pill(pid, lbl, st, ms),
        )
    )
    signals.voice_spectrum.connect(
        lambda lvl, bands, talking: (
            hud.push_voice_spectrum(lvl, bands, talking),
            overlay.set_voice_energy(lvl if talking else 0.0),
        )
    )
    signals.voice_listening.connect(
        lambda active: (
            cues.set_mic_active(active),
            overlay.set_state("listening" if active else ("acting" if controller.is_running else "idle")),
            hud.set_state("listening", "Listening… speak naturally") if active else hud.finish_voice_preview(),
        )
    )
    signals.voice_preview.connect(hud.show_voice_preview)
    signals.voice_transcript.connect(
        lambda txt, ms: (
            hud.show_voice_transcript(txt, ms),
            overlay.set_subtitle("YOU", txt, 3.2),
            hud.append_log("system", f'Voice ({ms:.0f}ms): "{txt}"'),
            controller.submit_command(txt),
        )
    )
    signals.toggle_hud.connect(hud.toggle_summon)

    # System tray icon + single-instance summon listener
    ipc_sock = _start_instance_listener(signals.toggle_hud.emit)
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable() and not app_icon.isNull():
        tray = QSystemTrayIcon(app_icon, app)
        tray.setToolTip("Freefall — Alt+Space HUD · Ctrl+Space Voice · Double-Esc Stop")
        menu = QMenu()
        act_show = QAction("Toggle HUD (Alt+Space)", menu)
        act_show.triggered.connect(hud.toggle_summon)
        act_stop = QAction("Emergency Stop", menu)
        act_stop.triggered.connect(lambda: controller.abort("Stopped from tray"))
        act_quit = QAction("Quit Freefall", menu)
        act_quit.triggered.connect(app.quit)
        menu.addAction(act_show)
        menu.addAction(act_stop)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: hud.toggle_summon()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()

    # Start subsystems
    tts.start()
    overlay.show()
    hud.show()
    monitor.start()
    controller.start()
    voice.start()
    controller.refresh_models(signals.models_listed.emit)
    hud.append_log(
        "system",
        f"Freefall ready · Capture={capturer.backend.upper()} · Alt+Space HUD · Ctrl+Space Voice · Double-Esc Stop",
    )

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
