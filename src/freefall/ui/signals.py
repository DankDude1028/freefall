"""Thread-safe Qt signal bridge connecting agent, Win32 hooks, and voice spectrum threads to the UI."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class UISignals(QObject):
    state_changed = Signal(str, str)  # (state, detail)
    log_event = Signal(str, str)  # (kind, message)
    reticle_event = Signal(int, int, str)  # (x, y, label)
    highlight_event = Signal(int, int, int, int, str, str)  # (l, t, r, b, label, hex_color)
    annotation_event = Signal(int, int, int, int, str, str)  # (x, y, w, h, text, shape)
    subtitle_event = Signal(str, str)  # (speaker_tag, text)
    telemetry_event = Signal(object)  # TelemetryEvent
    confirm_needed = Signal(object)  # RiskAssessment
    model_ready = Signal(object)  # ModelInfo
    models_listed = Signal(list, str)  # (models, active_id)
    voice_spectrum = Signal(float, list, bool)  # (rms_level, 14_fft_bands, is_actively_talking)
    voice_listening = Signal(bool)
    voice_preview = Signal(str)
    voice_transcript = Signal(str, float)  # (text, latency_ms)
    mission_event = Signal(object)  # dict payload for MissionChecklistDrawer
    spec_pill_event = Signal(str, str, str, float)  # (pill_id, label, state, latency_ms)
    toggle_hud = Signal()
