"""Next-gen floating Skydive+ Voice Bar & Command Dock with 28-bar mirrored FFT visualizer, traveling shimmer border, and compact capsule mode."""

from __future__ import annotations

from datetime import datetime
import math
import time
from typing import Callable

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QConicalGradient, QKeyEvent, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from freefall.agent.loop import TelemetryEvent
from freefall.agent.safety import RiskAssessment
from freefall.config import FreefallConfig
from freefall.llm.client import ModelInfo
from freefall.win32_utils import get_primary_screen_size, set_window_capture_excluded

HUD_STYLESHEET = """
QLabel {
    color: #dbeafe;
    background: transparent;
    font-family: "Segoe UI";
}
QLabel#BrandTitle {
    color: #38bdf8;
    font-weight: 800;
    font-size: 13px;
    letter-spacing: 1.0px;
}
QLabel#TelemetryBadge {
    color: #5eead4;
    background-color: rgba(15, 23, 42, 195);
    border: 1px solid rgba(45, 212, 191, 85);
    border-radius: 9px;
    padding: 3px 9px;
    font-size: 11px;
    font-family: "Cascadia Mono", "Consolas", monospace;
}
QLabel#VoiceChip {
    color: #e0f2fe;
    background-color: rgba(14, 116, 144, 150);
    border: 1px solid rgba(34, 211, 238, 130);
    border-radius: 9px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit#CmdInput {
    background-color: rgba(15, 23, 42, 225);
    border: 1px solid rgba(100, 116, 139, 115);
    border-radius: 11px;
    padding: 9px 13px;
    color: #f8fafc;
    font-size: 13px;
    selection-background-color: #0284c7;
}
QLineEdit#CmdInput:focus {
    border: 1px solid #38bdf8;
}
QPushButton {
    background-color: rgba(30, 41, 59, 215);
    border: 1px solid rgba(100, 116, 139, 105);
    border-radius: 9px;
    color: #e2e8f0;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: rgba(51, 65, 85, 240);
    border-color: #38bdf8;
}
QPushButton#RunBtn {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}
QPushButton#RunBtn:hover {
    background-color: #0ea5e9;
}
QPushButton#StopBtn {
    background-color: rgba(190, 18, 60, 230);
    border-color: #fb7185;
    color: #ffffff;
}
QPushButton#StopBtn:hover {
    background-color: #e11d48;
}
QPushButton#MicBtn[active="true"] {
    background-color: rgba(8, 145, 178, 230);
    border-color: #22d3ee;
    color: #ffffff;
}
QPushButton#ApproveBtn {
    background-color: #059669;
    border-color: #34d399;
    color: #ffffff;
}
QPushButton#CancelBtn {
    background-color: #be123c;
    border-color: #fb7185;
    color: #ffffff;
}
QComboBox {
    background-color: rgba(15, 23, 42, 225);
    border: 1px solid rgba(100, 116, 139, 100);
    border-radius: 8px;
    color: #cbd5e1;
    padding: 3px 8px;
    font-size: 11px;
}
QComboBox QAbstractItemView {
    background-color: #0f172a;
    color: #f1f5f9;
    selection-background-color: #0284c7;
}
QFrame#ConfirmBanner {
    background-color: rgba(127, 29, 29, 225);
    border: 1px solid #fb7185;
    border-radius: 11px;
}
QTextEdit#ActionLog {
    background-color: rgba(7, 11, 20, 225);
    border: 1px solid rgba(51, 65, 85, 125);
    border-radius: 11px;
    color: #cbd5e1;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    padding: 6px;
}
"""


class GlowingDockFrame(QFrame):
    """Dark obsidian frosted-glass dock with a live traveling holographic light-beam border."""

    def __init__(self) -> None:
        super().__init__()
        self._state = "idle"
        self._energy = 0.0
        self._phase = 0.0

    def set_visual_state(self, state: str, energy: float = 0.0) -> None:
        self._state = state
        self._energy = energy

    def advance(self, dt: float) -> None:
        speed = 1.9 if self._state in ("acting", "listening") else 0.45
        self._phase = (self._phase + dt * speed) % 1.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)

        # Obsidian glass fill with subtle vertical sheen
        bg = QLinearGradient(0, 0, 0, self.height())
        bg.setColorAt(0.0, QColor(15, 21, 35, 242))
        bg.setColorAt(1.0, QColor(9, 13, 24, 248))
        p.fillPath(path, bg)

        # Animated traveling aura rim based on live state
        palettes = {
            "idle": ("#38bdf8", "#1e293b", "#0ea5e9"),
            "listening": ("#22d3ee", "#818cf8", "#00f5a0"),
            "acting": ("#00f5a0", "#00d9f5", "#38bdf8"),
            "confirm": ("#fbbf24", "#ff4d6d", "#f97316"),
            "override": ("#ff4d6d", "#f43f5e", "#fb7185"),
        }
        c1, c2, c3 = palettes.get(self._state, palettes["idle"])
        conic = QConicalGradient(self.width() / 2.0, self.height() / 2.0, self._phase * 360.0)
        alpha = 235 if self._state != "idle" else 135
        for pos, hx in ((0.0, c1), (0.35, c2), (0.7, c3), (1.0, c1)):
            col = QColor(hx)
            col.setAlpha(alpha)
            conic.setColorAt(pos, col)

        pen_w = 2.4 if self._state != "idle" else 1.4
        p.setPen(QPen(conic, pen_w))
        p.drawPath(path)
        p.end()


class AuroraVoiceBar(QWidget):
    """Lush 28-bar mirrored symmetric live voice equalizer with spring physics and aurora glow."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(36)
        self.setMinimumWidth(148)
        self._n_half = 14
        self._targets = [0.08] * self._n_half
        self._display = [0.08] * self._n_half
        self._talking = False
        self._state = "idle"
        self._t0 = time.perf_counter()

    def push_spectrum(self, level: float, bands: list[float], talking: bool) -> None:
        self._talking = talking
        if len(bands) >= self._n_half:
            self._targets = [max(0.06, min(1.0, float(v))) for v in bands[: self._n_half]]
        else:
            self._targets = [max(0.06, min(1.0, level))] * self._n_half

    def set_state(self, state: str) -> None:
        self._state = state

    def tick(self) -> None:
        now = time.perf_counter() - self._t0
        for i in range(self._n_half):
            if self._talking:
                tgt = self._targets[i]
            elif self._state == "acting":
                # Silky energetic neural wave while Gemma 4 E4B is firing actions
                tgt = 0.24 + 0.28 * abs(math.sin(now * 6.5 - i * 0.42))
            elif self._state == "listening":
                tgt = 0.16 + 0.14 * abs(math.sin(now * 4.0 - i * 0.35))
            else:
                # Subtle calm breathing wave when idle
                tgt = 0.09 + 0.06 * math.sin(now * 2.2 + i * 0.45)
            # Fast attack, smooth spring decay
            k = 0.48 if tgt > self._display[i] else 0.22
            self._display[i] += (tgt - self._display[i]) * k
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        h = self.height()

        # Subtle dark capsule bed
        bed = QRectF(0.5, 2.0, w - 1.0, h - 4.0)
        p.setPen(QPen(QColor(56, 189, 248, 110 if self._talking else 45), 1.0))
        p.setBrush(QColor(8, 13, 24, 210))
        p.drawRoundedRect(bed, 12, 12)

        # Mirrored 28-bar spectrum (bass/mid strong in center, treble shimmering outward!)
        mirrored = list(reversed(self._display)) + self._display
        total_bars = len(mirrored)
        pad_x = 10.0
        usable_w = max(20.0, w - 2.0 * pad_x)
        slot_w = usable_w / total_bars
        bar_w = max(2.2, slot_w * 0.56)

        grad = QLinearGradient(pad_x, 0, w - pad_x, 0)
        if self._talking or self._state == "listening":
            grad.setColorAt(0.0, QColor("#38bdf8"))
            grad.setColorAt(0.35, QColor("#22d3ee"))
            grad.setColorAt(0.5, QColor("#00f5a0"))
            grad.setColorAt(0.65, QColor("#818cf8"))
            grad.setColorAt(1.0, QColor("#38bdf8"))
        elif self._state == "acting":
            grad.setColorAt(0.0, QColor("#00f5a0"))
            grad.setColorAt(0.5, QColor("#00d9f5"))
            grad.setColorAt(1.0, QColor("#00f5a0"))
        elif self._state == "confirm":
            grad.setColorAt(0.0, QColor("#fbbf24"))
            grad.setColorAt(0.5, QColor("#ff4d6d"))
            grad.setColorAt(1.0, QColor("#fbbf24"))
        else:
            grad.setColorAt(0.0, QColor("#334155"))
            grad.setColorAt(0.5, QColor("#38bdf8"))
            grad.setColorAt(1.0, QColor("#334155"))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        max_bh = h - 10.0
        for idx, val in enumerate(mirrored):
            # Subtle center-weighted envelope for that iconic voice-orb silhouette
            dist_center = abs(idx - (total_bars - 1) / 2.0) / (total_bars / 2.0)
            envelope = 1.0 - 0.35 * (dist_center ** 1.6)
            bh = max(3.5, val * max_bh * envelope)
            x = pad_x + idx * slot_w + (slot_w - bar_w) / 2.0
            y = (h - bh) / 2.0
            p.drawRoundedRect(QRectF(x, y, bar_w, bh), bar_w / 2.0, bar_w / 2.0)

        p.end()


class CommandHUD(QWidget):
    """Floating draggable Skydive+ Voice Bar & Command Dock."""

    def __init__(
        self,
        cfg: FreefallConfig,
        on_submit: Callable[[str], None],
        on_stop: Callable[[], None],
        on_confirm: Callable[[bool], None],
        on_model_select: Callable[[str], None],
        on_refresh_models: Callable[[], None],
        on_speed_change: Callable[[str], None],
        on_voice_mode_toggle: Callable[[], str],
        on_tts_toggle: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self._cfg = cfg
        self._on_submit = on_submit
        self._on_stop = on_stop
        self._on_confirm = on_confirm
        self._on_model_select = on_model_select
        self._on_refresh_models = on_refresh_models
        self._on_speed_change = on_speed_change
        self._on_voice_mode_toggle = on_voice_mode_toggle
        self._on_tts_toggle = on_tts_toggle

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._drag_offset: QPoint | None = None
        self._win32_configured = False
        self._suppress_model_signal = False
        self._confirm_visible = False
        self._compact_mode = False
        self._state = "idle"
        self._last_tick = time.perf_counter()

        self._build_ui()
        self._position_bottom_center()

        # 60 FPS spring & border shimmer driver
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._animate)
        self._anim_timer.start()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)

        self._root = GlowingDockFrame()
        self._root.setStyleSheet(HUD_STYLESHEET)
        outer.addWidget(self._root)

        layout = QVBoxLayout(self._root)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(9)

        # Row 1: Brand + Live Status + Telemetry Speedometer + Controls
        top = QHBoxLayout()
        top.setSpacing(8)

        self._dot = QLabel("●")
        self._dot.setStyleSheet("color: #38bdf8; font-size: 14px;")
        top.addWidget(self._dot)

        brand = QLabel("FREEFALL")
        brand.setObjectName("BrandTitle")
        top.addWidget(brand)

        self._status_lbl = QLabel("Gemma 4 E4B · Alt+Space HUD · Hold Ctrl+Space to Talk")
        self._status_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        top.addWidget(self._status_lbl, stretch=1)

        self._telemetry_lbl = QLabel("E4B · MTP · READY")
        self._telemetry_lbl.setObjectName("TelemetryBadge")
        top.addWidget(self._telemetry_lbl)

        self._speed_combo = QComboBox()
        self._speed_combo.addItems(["fast", "turbo", "careful"])
        self._speed_combo.setCurrentText(self._cfg.speed.preset)
        self._speed_combo.setFixedWidth(72)
        self._speed_combo.currentTextChanged.connect(self._on_speed_change)
        top.addWidget(self._speed_combo)

        self._model_combo = QComboBox()
        self._model_combo.setMinimumWidth(140)
        self._model_combo.setMaximumWidth(205)
        self._model_combo.addItem("gemma-4-E4B-it")
        self._model_combo.currentTextChanged.connect(self._handle_model_changed)
        top.addWidget(self._model_combo)

        refresh_btn = QPushButton("↻")
        refresh_btn.setToolTip("Refresh local models")
        refresh_btn.setFixedWidth(28)
        refresh_btn.clicked.connect(self._on_refresh_models)
        top.addWidget(refresh_btn)

        self._compact_btn = QPushButton("Pill")
        self._compact_btn.setToolTip("Toggle sleek Voice-Pill compact mode")
        self._compact_btn.setFixedWidth(42)
        self._compact_btn.clicked.connect(self._toggle_compact)
        top.addWidget(self._compact_btn)

        self._log_toggle_btn = QPushButton("Log")
        self._log_toggle_btn.setFixedWidth(42)
        self._log_toggle_btn.clicked.connect(self._toggle_log)
        top.addWidget(self._log_toggle_btn)

        hide_btn = QPushButton("—")
        hide_btn.setToolTip("Hide HUD (Alt+Space to summon)")
        hide_btn.setFixedWidth(28)
        hide_btn.clicked.connect(self.hide)
        top.addWidget(hide_btn)

        layout.addLayout(top)

        # Row 2: Live Voice Speech Bubble (shows talking status & instant recognized speech!)
        self._voice_chip = QLabel("")
        self._voice_chip.setObjectName("VoiceChip")
        self._voice_chip.setTextFormat(Qt.TextFormat.PlainText)
        self._voice_chip.setVisible(False)
        layout.addWidget(self._voice_chip)

        # Row 3: Inline Safety Confirmation Gate Banner
        self._confirm_frame = QFrame()
        self._confirm_frame.setObjectName("ConfirmBanner")
        self._confirm_frame.setVisible(False)
        cf_lay = QHBoxLayout(self._confirm_frame)
        cf_lay.setContentsMargins(10, 7, 10, 7)
        cf_lay.setSpacing(8)

        self._confirm_lbl = QLabel("")
        self._confirm_lbl.setWordWrap(True)
        self._confirm_lbl.setStyleSheet("color: #ffe4e6; font-size: 12px; font-weight: 600;")
        cf_lay.addWidget(self._confirm_lbl, stretch=1)

        approve_btn = QPushButton("Approve (Enter)")
        approve_btn.setObjectName("ApproveBtn")
        approve_btn.clicked.connect(lambda: self._resolve_confirm(True))
        cf_lay.addWidget(approve_btn)

        cancel_btn = QPushButton("Cancel (Esc)")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.clicked.connect(lambda: self._resolve_confirm(False))
        cf_lay.addWidget(cancel_btn)
        layout.addWidget(self._confirm_frame)

        # Row 4: Lush Mirrored 28-Bar Aurora Voice Equalizer + Voice Toggles + Command Input + STOP
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(8)

        self._voice_bar = AuroraVoiceBar()
        cmd_row.addWidget(self._voice_bar)

        self._mic_btn = QPushButton("PTT" if self._cfg.voice.mode == "ptt" else "LIVE")
        self._mic_btn.setObjectName("MicBtn")
        self._mic_btn.setProperty("active", self._cfg.voice.mode == "hands_free")
        self._mic_btn.setToolTip("Toggle Push-to-Talk (Ctrl+Space) vs Hands-Free live listening")
        self._mic_btn.setFixedWidth(52)
        self._mic_btn.clicked.connect(self._toggle_voice_mode)
        cmd_row.addWidget(self._mic_btn)

        self._tts_btn = QPushButton("TTS" if self._cfg.voice.tts_enabled else "MUTE")
        self._tts_btn.setObjectName("MicBtn")
        self._tts_btn.setProperty("active", self._cfg.voice.tts_enabled)
        self._tts_btn.setToolTip("Toggle local spoken replies (auto-mutes on barge-in)")
        self._tts_btn.setFixedWidth(52)
        self._tts_btn.clicked.connect(self._toggle_tts)
        cmd_row.addWidget(self._tts_btn)

        self._input = QLineEdit()
        self._input.setObjectName("CmdInput")
        self._input.setPlaceholderText("Talk (hold Ctrl+Space) or type to command / steer live…")
        self._input.returnPressed.connect(self._submit_input)
        cmd_row.addWidget(self._input, stretch=1)

        self._run_btn = QPushButton("Run")
        self._run_btn.setObjectName("RunBtn")
        self._run_btn.setFixedWidth(56)
        self._run_btn.clicked.connect(self._submit_input)
        cmd_row.addWidget(self._run_btn)

        stop_btn = QPushButton("STOP")
        stop_btn.setObjectName("StopBtn")
        stop_btn.setToolTip("Instant Stop (or move mouse / start typing / double-tap Esc)")
        stop_btn.setFixedWidth(62)
        stop_btn.clicked.connect(self._on_stop)
        cmd_row.addWidget(stop_btn)

        layout.addLayout(cmd_row)

        # Row 5: Collapsible Action Feed
        self._log_box = QTextEdit()
        self._log_box.setObjectName("ActionLog")
        self._log_box.setReadOnly(True)
        self._log_box.setFixedHeight(150)
        self._log_box.setVisible(False)
        layout.addWidget(self._log_box)

        self.setFixedWidth(890)
        self.adjustSize()

    def _animate(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, now - self._last_tick)
        self._last_tick = now
        self._voice_bar.tick()
        self._root.advance(dt)

    def _position_bottom_center(self) -> None:
        sw, sh = get_primary_screen_size()
        self.adjustSize()
        x = max(16, (sw - self.width()) // 2)
        y = max(16, sh - self.height() - 56)
        self.move(x, y)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._win32_configured and self._cfg.ui.exclude_from_capture:
            set_window_capture_excluded(int(self.winId()), True)
            self._win32_configured = True

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._confirm_visible:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._resolve_confirm(True)
                return
            if event.key() == Qt.Key.Key_Escape:
                self._resolve_confirm(False)
                return
        super().keyPressEvent(event)

    def _submit_input(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self._on_submit(text)

    def _toggle_compact(self) -> None:
        self._compact_mode = not self._compact_mode
        show_full = not self._compact_mode
        self._input.setVisible(show_full)
        self._run_btn.setVisible(show_full)
        self._speed_combo.setVisible(show_full)
        self._model_combo.setVisible(show_full)
        if self._compact_mode:
            self._log_box.setVisible(False)
            self._voice_bar.setMinimumWidth(240)
            self.setFixedWidth(560)
            self._compact_btn.setText("Full")
        else:
            self._voice_bar.setMinimumWidth(148)
            self.setFixedWidth(890)
            self._compact_btn.setText("Pill")
        self._position_bottom_center()

    def _toggle_log(self) -> None:
        if self._compact_mode:
            self._toggle_compact()
        vis = not self._log_box.isVisible()
        self._log_box.setVisible(vis)
        self.adjustSize()

    def _toggle_voice_mode(self) -> None:
        mode = self._on_voice_mode_toggle()
        is_live = mode == "hands_free"
        self._mic_btn.setText("LIVE" if is_live else "PTT")
        self._mic_btn.setProperty("active", is_live)
        self._mic_btn.style().unpolish(self._mic_btn)
        self._mic_btn.style().polish(self._mic_btn)

    def _toggle_tts(self) -> None:
        if not self._on_tts_toggle:
            return
        on = self._on_tts_toggle()
        self._tts_btn.setText("TTS" if on else "MUTE")
        self._tts_btn.setProperty("active", on)
        self._tts_btn.style().unpolish(self._tts_btn)
        self._tts_btn.style().polish(self._tts_btn)

    def _handle_model_changed(self, text: str) -> None:
        if self._suppress_model_signal or not text or text.startswith("Connecting"):
            return
        self._on_model_select(text)

    def _resolve_confirm(self, approved: bool) -> None:
        self._confirm_visible = False
        self._confirm_frame.setVisible(False)
        self.adjustSize()
        self._on_confirm(approved)

    # ---------- Slots updated by UISignals ----------

    def set_state(self, state: str, detail: str) -> None:
        self._state = state
        self._root.set_visual_state(state)
        self._voice_bar.set_state(state)
        dot_colors = {
            "idle": "#38bdf8",
            "listening": "#22d3ee",
            "acting": "#00f5a0",
            "confirm": "#fbbf24",
            "override": "#fb7185",
        }
        col = dot_colors.get(state, "#38bdf8")
        self._dot.setStyleSheet(f"color: {col}; font-size: 14px;")
        trimmed = detail[:68] + ("…" if len(detail) > 68 else "")
        self._status_lbl.setText(trimmed)

        if state == "listening":
            self._voice_chip.setText("🎙 Listening — speak naturally (release Ctrl+Space to fire)")
            self._voice_chip.setVisible(True)
            self.adjustSize()
        elif state == "idle" and self._voice_chip.isVisible() and "Listening" in self._voice_chip.text():
            self._voice_chip.setVisible(False)
            self.adjustSize()

        if state != "confirm" and self._confirm_visible:
            self._confirm_visible = False
            self._confirm_frame.setVisible(False)
            self.adjustSize()

    def show_voice_preview(self, text: str) -> None:
        if self._state == "listening":
            self._voice_chip.setText("🎙 Listening · " + text[-65:] + "…")

    def finish_voice_preview(self) -> None:
        if self._state == "listening":
            self.set_state("idle", "Ready")

    def show_voice_transcript(self, text: str, stt_ms: float) -> None:
        self._voice_chip.setText(f'🎙 "{text}"  ·  {stt_ms:.0f} ms')
        self._voice_chip.setVisible(True)
        self.adjustSize()
        QTimer.singleShot(3800, self._hide_voice_chip_if_idle)

    def _hide_voice_chip_if_idle(self) -> None:
        if self._state != "listening":
            self._voice_chip.setVisible(False)
            self.adjustSize()

    def push_voice_spectrum(self, level: float, bands: list[float], talking: bool) -> None:
        self._voice_bar.push_spectrum(level, bands, talking)
        self._root.set_visual_state("listening" if talking else self._state, level)

    def append_log(self, kind: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        colors = {
            "user": "#38bdf8",
            "steer": "#c084fc",
            "action": "#5eead4",
            "say": "#e2e8f0",
            "done": "#4ade80",
            "warn": "#fbbf24",
            "error": "#fb7185",
            "system": "#94a3b8",
            "ask": "#f472b6",
        }
        col = colors.get(kind, "#cbd5e1")
        safe_msg = message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self._log_box.append(
            f'<span style="color:#64748b">[{ts}]</span> '
            f'<span style="color:{col}">[{kind.upper()}]</span> {safe_msg}'
        )
        if kind in ("error", "ask", "done"):
            self._status_lbl.setText(message[:68] + ("…" if len(message) > 68 else ""))

    def update_telemetry(self, ev: TelemetryEvent) -> None:
        self._telemetry_lbl.setText(
            f"{ev.tier} · TTFA {ev.ttfa_ms:.0f}ms · {ev.apm:.0f} APM"
        )

    def show_confirm(self, risk: RiskAssessment) -> None:
        self._confirm_visible = True
        self._confirm_lbl.setText(
            f"[{risk.category.upper()} GUARD] {risk.reason} — {risk.action_summary}"
        )
        self._confirm_frame.setVisible(True)
        self.adjustSize()
        self.show()
        self.raise_()
        self.activateWindow()

    def set_model_info(self, info: ModelInfo) -> None:
        self._suppress_model_signal = True
        try:
            short = info.id.split("\\")[-1].split("/")[-1]
            idx = self._model_combo.findText(short)
            if idx == -1:
                if self._model_combo.count() == 1 and self._model_combo.itemText(0) in ("Connecting…", "gemma-4-E4B-it"):
                    self._model_combo.clear()
                self._model_combo.addItem(short, info.id)
                idx = self._model_combo.findText(short)
            self._model_combo.setCurrentIndex(idx)
            badge = "E4B · VISION" if "gemma" in short.lower() else ("VISION+UIA" if info.vision_capable else "UIA-FAST")
            self._telemetry_lbl.setText(f"{badge} · READY")
        finally:
            self._suppress_model_signal = False

    def set_model_list(self, models: list[str], active_id: str) -> None:
        self._suppress_model_signal = True
        try:
            self._model_combo.clear()
            if not models:
                self._model_combo.addItem("No server detected")
                return
            for m in models:
                short = m.split("\\")[-1].split("/")[-1]
                self._model_combo.addItem(short, m)
            if active_id:
                short_active = active_id.split("\\")[-1].split("/")[-1]
                idx = self._model_combo.findText(short_active)
                if idx >= 0:
                    self._model_combo.setCurrentIndex(idx)
        finally:
            self._suppress_model_signal = False

    def toggle_summon(self) -> None:
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            if not self._compact_mode:
                self._input.setFocus()
