"""Flagship Skydive+ Floating Voice Island & Command Dock.

Features:
- Midnight obsidian glassmorphic dock with soft floating drop shadow + specular top rim
  and animated holographic conical aurora perimeter synced to live agent/voice state
- Custom glowing vector StatusOrb + 32-bar mirrored spring-damped AuroraVoiceBar
  with ambient vocal nebula glow & gravity-assisted peak-hold caps
- Live Tier/Latency/APM telemetry badge with color-coded tier dot
- Seamless Compact Voice-Pill <-> Full Command Dock toggle + double-click re-center
- Inline Confirm-Before-Fire safety banner with animated countdown progress bar
"""

from __future__ import annotations

from datetime import datetime
import math
import os
import time
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from freefall.agent.loop import TelemetryEvent
from freefall.agent.memory import UserMemory
from freefall.agent.safety import RiskAssessment
from freefall.config import FreefallConfig
from freefall.llm.client import ModelInfo
from freefall.ui.mission_drawer import MissionChecklistDrawer
from freefall.ui.runtime_panel import RuntimeModelPopover
from freefall.ui.speech_pills import SpeculativeSpeechPillBar
from freefall.win32_utils import (
    focus_window_by_hwnd,
    get_foreground_window_info,
    get_primary_screen_size,
    get_virtual_screen_rect,
    set_window_capture_excluded,
)

HUD_STYLESHEET = """
QLabel {
    color: #e2e8f0;
    background: transparent;
    font-family: "Segoe UI";
}
QLabel#BrandTitle {
    color: #f8fafc;
    font-weight: 800;
    font-size: 13px;
    letter-spacing: 1.6px;
}
QLabel#TelemetryBadge {
    color: #5eead4;
    background-color: rgba(15, 23, 42, 215);
    border: 1px solid rgba(45, 212, 191, 105);
    border-radius: 10px;
    padding: 4px 12px;
    font-size: 11px;
    font-weight: 600;
    font-family: "Cascadia Mono", "Consolas", monospace;
}
QLabel#VoiceChip {
    color: #f0f9ff;
    background-color: rgba(14, 116, 144, 145);
    border: 1px solid rgba(56, 189, 248, 155);
    border-radius: 10px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit#CmdInput {
    background-color: rgba(12, 19, 34, 235);
    border: 1px solid rgba(100, 116, 139, 105);
    border-radius: 12px;
    padding: 9px 14px;
    color: #f8fafc;
    font-size: 13px;
    selection-background-color: #0284c7;
}
QLineEdit#CmdInput:focus {
    border: 1px solid #38bdf8;
    background-color: rgba(15, 23, 42, 248);
}
QPushButton {
    background-color: rgba(30, 41, 59, 200);
    border: 1px solid rgba(100, 116, 139, 95);
    border-radius: 10px;
    color: #e2e8f0;
    padding: 6px 10px;
    font-size: 11.5px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: rgba(51, 65, 85, 235);
    border-color: #38bdf8;
    color: #ffffff;
}
QPushButton#RunBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0284c7, stop:1 #06b6d4);
    border: 1px solid #38bdf8;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#RunBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0ea5e9, stop:1 #22d3ee);
}
QPushButton#StopBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #be123c, stop:1 #e11d48);
    border: 1px solid #fb7185;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#StopBtn:hover {
    background: #f43f5e;
}
QPushButton#MicBtn[active="true"] {
    background-color: rgba(8, 145, 178, 225);
    border-color: #22d3ee;
    color: #ffffff;
}
QPushButton#ApproveBtn {
    background-color: #059669;
    border-color: #34d399;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#ApproveBtn:hover {
    background-color: #10b981;
}
QPushButton#CancelBtn {
    background-color: #be123c;
    border-color: #fb7185;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#CancelBtn:hover {
    background-color: #e11d48;
}
QComboBox {
    background-color: rgba(15, 23, 42, 230);
    border: 1px solid rgba(100, 116, 139, 95);
    border-radius: 9px;
    color: #cbd5e1;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 600;
}
QComboBox:hover {
    border-color: #38bdf8;
}
QComboBox QAbstractItemView {
    background-color: #0f172a;
    color: #f1f5f9;
    selection-background-color: #0284c7;
    border: 1px solid #334155;
}
QFrame#ConfirmBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(69, 10, 26, 238), stop:1 rgba(120, 24, 38, 228));
    border: 1px solid rgba(251, 113, 133, 210);
    border-radius: 12px;
}
QProgressBar#ConfirmBar {
    background-color: rgba(15, 23, 42, 160);
    border: none;
    border-radius: 2px;
    max-height: 4px;
}
QProgressBar#ConfirmBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #fbbf24, stop:1 #fb7185);
    border-radius: 2px;
}
QTextEdit#ActionLog {
    background-color: rgba(6, 10, 19, 235);
    border: 1px solid rgba(51, 65, 85, 135);
    border-radius: 12px;
    color: #cbd5e1;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    padding: 7px;
}
"""


class StatusOrb(QWidget):
    """Anti-aliased glowing radial status orb with smooth breathing pulse."""

    COLORS = {
        "idle": "#38bdf8",
        "listening": "#22d3ee",
        "acting": "#10b981",
        "confirm": "#f59e0b",
        "override": "#f43f5e",
    }

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(18, 18)
        self._state = "idle"
        self._energy = 0.0
        self._t0 = time.perf_counter()

    def set_state(self, state: str, energy: float = 0.0) -> None:
        self._state = state
        self._energy = energy

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.perf_counter() - self._t0
        col = QColor(self.COLORS.get(self._state, "#38bdf8"))
        pulse = 0.72 + 0.28 * math.sin(now * (5.5 if self._state != "idle" else 2.2))
        if self._state == "listening":
            pulse = min(1.0, 0.65 + self._energy * 0.5)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        halo = QRadialGradient(cx, cy, 8.5)
        c_mid = QColor(col)
        c_mid.setAlpha(int(145 * pulse))
        c_out = QColor(col)
        c_out.setAlpha(0)
        halo.setColorAt(0.0, c_mid)
        halo.setColorAt(1.0, c_out)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), 8.5, 8.5)

        # Bright luminous core + tiny specular highlight
        p.setBrush(col)
        p.drawEllipse(QPointF(cx, cy), 4.3, 4.3)
        p.setBrush(QColor(255, 255, 255, 195))
        p.drawEllipse(QPointF(cx - 1.2, cy - 1.2), 1.4, 1.4)
        p.end()


class GlowingDockFrame(QFrame):
    """Midnight obsidian frosted-glass dock with soft floating drop halo, specular top edge, and traveling aurora rim."""

    def __init__(self) -> None:
        super().__init__()
        self._state = "idle"
        self._energy = 0.0
        self._phase = 0.0

    def set_visual_state(self, state: str, energy: float = 0.0) -> None:
        self._state = state
        self._energy = max(0.0, min(1.0, energy))

    def advance(self, dt: float) -> None:
        speed = 2.15 if self._state == "acting" else (1.5 + 1.8 * self._energy if self._state == "listening" else 0.38)
        self._phase = (self._phase + dt * speed) % 1.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        m = 6.0  # room for soft outer atmospheric halo
        rect = QRectF(m, m, self.width() - 2.0 * m, self.height() - 2.0 * m)
        path = QPainterPath()
        path.addRoundedRect(rect, 20, 20)

        # 1. Soft dark floating shadow halo
        for spread, alpha in ((5.0, 26), (3.0, 48), (1.5, 72)):
            srect = rect.adjusted(-spread, -spread + 1.5, spread, spread + 2.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(2, 6, 18, alpha))
            p.drawRoundedRect(srect, 20 + spread, 20 + spread)

        # 2. Deep obsidian glass gradient fill
        bg = QLinearGradient(0, rect.top(), 0, rect.bottom())
        bg.setColorAt(0.0, QColor(17, 25, 42, 245))
        bg.setColorAt(0.45, QColor(11, 17, 30, 248))
        bg.setColorAt(1.0, QColor(7, 11, 22, 252))
        p.fillPath(path, bg)

        # 3. Subtle specular top-edge glass sheen
        sheen = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
        sheen.setColorAt(0.0, QColor(255, 255, 255, 0))
        sheen.setColorAt(0.25, QColor(255, 255, 255, 36))
        sheen.setColorAt(0.75, QColor(255, 255, 255, 36))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(sheen, 1.0))
        p.drawLine(QPointF(rect.left() + 20, rect.top() + 1.2), QPointF(rect.right() - 20, rect.top() + 1.2))

        # 4. Traveling holographic aurora rim synced to live state
        palettes = {
            "idle": ("#38bdf8", "#1e293b", "#0ea5e9"),
            "listening": ("#38bdf8", "#818cf8", "#2dd4bf"),
            "acting": ("#10b981", "#06b6d4", "#38bdf8"),
            "confirm": ("#f59e0b", "#f43f5e", "#fb923c"),
            "override": ("#f43f5e", "#fb7185", "#e11d48"),
        }
        c1, c2, c3 = palettes.get(self._state, palettes["idle"])
        conic = QConicalGradient(self.width() / 2.0, self.height() / 2.0, self._phase * 360.0)
        alpha = 242 if self._state != "idle" else 130
        for pos, hx in ((0.0, c1), (0.35, c2), (0.7, c3), (1.0, c1)):
            col = QColor(hx)
            col.setAlpha(alpha)
            conic.setColorAt(pos, col)

        pen_w = 2.4 if self._state != "idle" else 1.35
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(conic, pen_w))
        p.drawPath(path)
        p.end()


class AuroraVoiceBar(QWidget):
    """Flagship 32-bar mirrored organic voice visualizer with ambient vocal nebula & gravity peak-hold caps."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(38)
        self.setMinimumWidth(164)
        self._n_half = 16
        self._targets = [0.08] * self._n_half
        self._display = [0.08] * self._n_half
        self._peaks = [0.08] * self._n_half
        self._talking = False
        self._energy = 0.0
        self._state = "idle"
        self._t0 = time.perf_counter()

    def push_spectrum(self, level: float, bands: list[float], talking: bool) -> None:
        self._talking = talking
        self._energy = max(0.0, min(1.0, float(level)))
        if bands:
            # Smoothly interpolate incoming 14-band FFT onto 16 mirrored half-bars
            n_in = len(bands)
            mapped: list[float] = []
            for i in range(self._n_half):
                pos = (i / max(1, self._n_half - 1)) * (n_in - 1)
                lo = int(math.floor(pos))
                hi = min(n_in - 1, lo + 1)
                frac = pos - lo
                val = bands[lo] * (1.0 - frac) + bands[hi] * frac
                mapped.append(max(0.06, min(1.0, float(val))))
            self._targets = mapped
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
                # Fluid dual-harmonic neural flow while executing desktop steps
                w1 = abs(math.sin(now * 6.8 - i * 0.36))
                w2 = abs(math.cos(now * 3.9 + i * 0.24))
                tgt = 0.22 + 0.36 * (0.65 * w1 + 0.35 * w2)
            elif self._state == "listening":
                tgt = 0.16 + 0.16 * abs(math.sin(now * 4.2 - i * 0.30))
            elif self._state == "confirm":
                tgt = 0.18 + 0.20 * abs(math.sin(now * 5.0 - i * 0.25))
            else:
                # Calm breathing horizon line when idle
                tgt = 0.09 + 0.06 * math.sin(now * 2.0 + i * 0.42)
            # Crisp attack, organic spring decay
            k = 0.52 if tgt > self._display[i] else 0.21
            self._display[i] += (tgt - self._display[i]) * k
            # Gravity-assisted peak-hold caps
            if self._display[i] >= self._peaks[i]:
                self._peaks[i] = self._display[i]
            else:
                self._peaks[i] = max(self._display[i], self._peaks[i] - 0.014)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        h = self.height()

        # Frosted capsule bed
        bed = QRectF(0.5, 2.0, w - 1.0, h - 4.0)
        active = self._talking or self._state in ("listening", "acting")
        p.setPen(QPen(QColor(56, 189, 248, 130 if self._talking else (85 if active else 44)), 1.0))
        p.setBrush(QColor(7, 11, 22, 224))
        p.drawRoundedRect(bed, 13, 13)

        # Ambient vocal nebula glow inside capsule
        neb = QRadialGradient(w / 2.0, h / 2.0, w * 0.46)
        glow_hex = "#10b981" if self._state == "acting" else ("#f59e0b" if self._state == "confirm" else "#22d3ee")
        g_in = QColor(glow_hex)
        g_in.setAlpha(int(68 if self._talking else (46 if active else 18)))
        g_out = QColor(glow_hex)
        g_out.setAlpha(0)
        neb.setColorAt(0.0, g_in)
        neb.setColorAt(1.0, g_out)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(neb)
        p.drawRoundedRect(bed.adjusted(1, 1, -1, -1), 12, 12)

        mirrored = list(reversed(self._display)) + self._display
        mirrored_peaks = list(reversed(self._peaks)) + self._peaks
        total_bars = len(mirrored)
        pad_x = 10.0
        usable_w = max(24.0, w - 2.0 * pad_x)
        slot_w = usable_w / total_bars
        bar_w = max(2.0, slot_w * 0.54)

        grad = QLinearGradient(pad_x, 0, w - pad_x, 0)
        if self._talking or self._state == "listening":
            grad.setColorAt(0.0, QColor("#38bdf8"))
            grad.setColorAt(0.28, QColor("#22d3ee"))
            grad.setColorAt(0.50, QColor("#10b981"))
            grad.setColorAt(0.72, QColor("#818cf8"))
            grad.setColorAt(1.0, QColor("#38bdf8"))
        elif self._state == "acting":
            grad.setColorAt(0.0, QColor("#10b981"))
            grad.setColorAt(0.5, QColor("#06b6d4"))
            grad.setColorAt(1.0, QColor("#38bdf8"))
        elif self._state == "confirm":
            grad.setColorAt(0.0, QColor("#fbbf24"))
            grad.setColorAt(0.5, QColor("#f43f5e"))
            grad.setColorAt(1.0, QColor("#fbbf24"))
        else:
            grad.setColorAt(0.0, QColor("#334155"))
            grad.setColorAt(0.5, QColor("#38bdf8"))
            grad.setColorAt(1.0, QColor("#334155"))

        max_bh = h - 10.0
        p.setPen(Qt.PenStyle.NoPen)
        for idx, val in enumerate(mirrored):
            dist_center = abs(idx - (total_bars - 1) / 2.0) / (total_bars / 2.0)
            envelope = 1.0 - 0.34 * (dist_center ** 1.55)
            bh = max(3.2, val * max_bh * envelope)
            x = pad_x + idx * slot_w + (slot_w - bar_w) / 2.0
            y = (h - bh) / 2.0
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(x, y, bar_w, bh), bar_w / 2.0, bar_w / 2.0)

            # Floating micro peak-hold shimmer dot when speaking or acting
            if active:
                pk_h = max(3.2, mirrored_peaks[idx] * max_bh * envelope)
                if pk_h > bh + 1.5:
                    py_top = (h - pk_h) / 2.0 - 1.2
                    p.setBrush(QColor(240, 253, 255, 180))
                    p.drawEllipse(QPointF(x + bar_w / 2.0, py_top), 1.15, 1.15)

        p.end()


class CommandHUD(QWidget):
    """Floating draggable Skydive+ Voice Island & Command Dock."""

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
        on_cues_toggle: Callable[[], bool] | None = None,
        on_planner_toggle: Callable[[], str] | None = None,
        memory: UserMemory | None = None,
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
        self._on_cues_toggle = on_cues_toggle
        self._on_planner_toggle = on_planner_toggle
        self._memory = memory
        self._mission_pinned = False
        self._local_models_meta: list[dict] = []
        self._active_model_id: str = ""

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._drag_offset: QPoint | None = None
        self._win32_configured = False
        self._suppress_model_signal = False
        self._confirm_visible = False
        self._confirm_started_at = 0.0
        self._compact_mode = False
        self._state = "idle"
        self._last_tick = time.perf_counter()
        self._own_pid = os.getpid()
        self._last_external_hwnd: int = 0
        self._fg_poll_counter = 0
        self._cmd_history: list[str] = memory.get_command_history() if memory else []
        self._hist_idx: int = len(self._cmd_history)

        self._build_ui()
        self._restore_or_center_position()

        # 60 FPS spring, orb, countdown & border shimmer driver
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._animate)
        self._anim_timer.start()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self._root = GlowingDockFrame()
        self._root.setStyleSheet(HUD_STYLESHEET)
        outer.addWidget(self._root)

        layout = QVBoxLayout(self._root)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        # Row 1: Vector StatusOrb + Brand + Live Status + Live Telemetry Pill + Controls
        top = QHBoxLayout()
        top.setSpacing(8)

        self._orb = StatusOrb()
        top.addWidget(self._orb)

        brand = QLabel("FREEFALL")
        brand.setObjectName("BrandTitle")
        top.addWidget(brand)

        self._status_lbl = QLabel("Gemma 4 E4B · Alt+Space HUD · Hold Ctrl+Space to Talk")
        self._status_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        top.addWidget(self._status_lbl, stretch=1)

        self._telemetry_btn = QPushButton("E4B · MTP · READY")
        self._telemetry_btn.setObjectName("TelemetryBadge")
        self._telemetry_btn.setStyleSheet(
            "QPushButton#TelemetryBadge { background: rgba(16, 185, 129, 0.14); "
            "border: 1px solid rgba(52, 211, 153, 0.42); border-radius: 10px; "
            "color: #6ee7b7; font-family: 'Cascadia Mono', 'Consolas', monospace; "
            "font-size: 10px; font-weight: 700; padding: 3px 10px; } "
            "QPushButton#TelemetryBadge:hover { background: rgba(16, 185, 129, 0.28); border-color: #34d399; }"
        )
        self._telemetry_btn.setToolTip("Open Local Runtime Model Switcher & Latency Waterfall")
        self._telemetry_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._telemetry_btn.clicked.connect(self._toggle_runtime_popover)
        self._telemetry_lbl = self._telemetry_btn
        top.addWidget(self._telemetry_btn)

        self._speed_combo = QComboBox()
        self._speed_combo.addItems(["fast", "turbo", "careful"])
        self._speed_combo.setCurrentText(self._cfg.speed.preset)
        self._speed_combo.setFixedWidth(72)
        self._speed_combo.currentTextChanged.connect(self._on_speed_change)
        top.addWidget(self._speed_combo)

        self._plan_btn = QPushButton(self._plan_label(self._cfg.planner.mode))
        self._plan_btn.setObjectName("MicBtn")
        self._plan_btn.setProperty("active", self._cfg.planner.mode == "always")
        self._plan_btn.setToolTip("Cycle adaptive 1-shot Planner mode: Auto / On / Off")
        self._plan_btn.setFixedWidth(64)
        self._plan_btn.clicked.connect(self._toggle_planner_mode)
        top.addWidget(self._plan_btn)

        self._model_combo = QComboBox()
        self._voice_chip_gen = 0
        self._model_combo.setMinimumWidth(138)
        self._model_combo.setMaximumWidth(190)
        self._model_combo.addItem("gemma-4-E4B-it")
        self._model_combo.currentTextChanged.connect(self._handle_model_changed)
        top.addWidget(self._model_combo)

        self._refresh_btn = QPushButton("↻")
        self._refresh_btn.setToolTip("Refresh local models")
        self._refresh_btn.setFixedWidth(28)
        self._refresh_btn.clicked.connect(self._on_refresh_models)
        top.addWidget(self._refresh_btn)

        self._mission_btn = QPushButton("Mission")
        self._mission_btn.setToolTip("Toggle live Mission Checklist & Operational Thought-Stream drawer")
        self._mission_btn.setFixedWidth(64)
        self._mission_btn.clicked.connect(self._toggle_mission_drawer)
        top.addWidget(self._mission_btn)

        self._compact_btn = QPushButton("Pill")
        self._compact_btn.setToolTip("Toggle sleek Voice-Island compact mode")
        self._compact_btn.setFixedWidth(44)
        self._compact_btn.clicked.connect(self._toggle_compact)
        top.addWidget(self._compact_btn)

        self._log_toggle_btn = QPushButton("Log")
        self._log_toggle_btn.setFixedWidth(44)
        self._log_toggle_btn.clicked.connect(self._toggle_log)
        top.addWidget(self._log_toggle_btn)

        hide_btn = QPushButton("—")
        hide_btn.setToolTip("Hide HUD (Alt+Space to summon)")
        hide_btn.setFixedWidth(28)
        hide_btn.clicked.connect(self.hide)
        top.addWidget(hide_btn)

        layout.addLayout(top)

        # Row 2: Live Karaoke Speculative Speech Pill Rail (with -X.XXs AHEAD badge)
        self._speech_pills = SpeculativeSpeechPillBar(self)
        layout.addWidget(self._speech_pills)

        # Row 2b: Collapsible Glassmorphic Mission Checklist & Operational Micro-Display
        self._mission_drawer = MissionChecklistDrawer(
            on_steer_click=self._focus_steer_input,
            parent=self,
        )
        layout.addWidget(self._mission_drawer)

        # Floating Transactional Local Model Switcher & Latency Waterfall Popover
        self._runtime_popover = RuntimeModelPopover(
            on_select_model=self._on_model_select,
            on_refresh=self._on_refresh_models,
            parent=None,
        )

        # Row 3: Inline Safety Confirmation Gate Banner with Animated Countdown
        self._confirm_frame = QFrame()
        self._confirm_frame.setObjectName("ConfirmBanner")
        self._confirm_frame.setVisible(False)
        cf_outer = QVBoxLayout(self._confirm_frame)
        cf_outer.setContentsMargins(12, 8, 12, 8)
        cf_outer.setSpacing(6)

        cf_row = QHBoxLayout()
        cf_row.setSpacing(8)
        self._confirm_lbl = QLabel("")
        self._confirm_lbl.setWordWrap(True)
        self._confirm_lbl.setStyleSheet("color: #ffe4e6; font-size: 12px; font-weight: 600;")
        cf_row.addWidget(self._confirm_lbl, stretch=1)

        approve_btn = QPushButton("Approve (Enter)")
        approve_btn.setObjectName("ApproveBtn")
        approve_btn.clicked.connect(lambda: self._resolve_confirm(True))
        cf_row.addWidget(approve_btn)

        cancel_btn = QPushButton("Cancel (Esc)")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.clicked.connect(lambda: self._resolve_confirm(False))
        cf_row.addWidget(cancel_btn)
        cf_outer.addLayout(cf_row)

        self._confirm_bar = QProgressBar()
        self._confirm_bar.setObjectName("ConfirmBar")
        self._confirm_bar.setRange(0, 1000)
        self._confirm_bar.setValue(1000)
        self._confirm_bar.setTextVisible(False)
        cf_outer.addWidget(self._confirm_bar)
        layout.addWidget(self._confirm_frame)

        # Row 4: 32-Bar Mirrored Aurora Voice Equalizer + Voice Toggles + Command Input + STOP
        cmd_row = QHBoxLayout()
        cmd_row.setSpacing(8)

        self._voice_bar = AuroraVoiceBar()
        cmd_row.addWidget(self._voice_bar)

        self._mic_btn = QPushButton("PTT" if self._cfg.voice.mode == "ptt" else "LIVE")
        self._mic_btn.setObjectName("MicBtn")
        self._mic_btn.setProperty("active", self._cfg.voice.mode == "hands_free")
        self._mic_btn.setToolTip("Toggle Push-to-Talk (Ctrl+Space) vs Hands-Free live listening")
        self._mic_btn.setFixedWidth(56)
        self._mic_btn.clicked.connect(self._toggle_voice_mode)
        cmd_row.addWidget(self._mic_btn)

        self._tts_btn = QPushButton("TTS" if self._cfg.voice.tts_enabled else "MUTE")
        self._tts_btn.setObjectName("MicBtn")
        self._tts_btn.setProperty("active", self._cfg.voice.tts_enabled)
        self._tts_btn.setToolTip("Toggle local spoken replies (auto-mutes on barge-in)")
        self._tts_btn.setFixedWidth(52)
        self._tts_btn.clicked.connect(self._toggle_tts)
        cmd_row.addWidget(self._tts_btn)

        self._sfx_btn = QPushButton("SFX" if self._cfg.voice.sound_cues_enabled else "QUIET")
        self._sfx_btn.setObjectName("MicBtn")
        self._sfx_btn.setProperty("active", self._cfg.voice.sound_cues_enabled)
        self._sfx_btn.setToolTip("Toggle subtle spatial audio micro-cues")
        self._sfx_btn.setFixedWidth(50)
        self._sfx_btn.clicked.connect(self._toggle_cues)
        cmd_row.addWidget(self._sfx_btn)

        self._input = QLineEdit()
        self._input.setObjectName("CmdInput")
        self._input.setPlaceholderText("Talk (hold Ctrl+Space) or type (↑/↓ history) to command / steer live…")
        self._input.returnPressed.connect(self._submit_input)
        self._input.installEventFilter(self)
        cmd_row.addWidget(self._input, stretch=1)

        self._run_btn = QPushButton("Run")
        self._run_btn.setObjectName("RunBtn")
        self._run_btn.setFixedWidth(62)
        self._run_btn.clicked.connect(self._submit_input)
        cmd_row.addWidget(self._run_btn)

        stop_btn = QPushButton("STOP")
        stop_btn.setObjectName("StopBtn")
        stop_btn.setToolTip("Instant Stop (or move mouse / start typing / double-tap Esc)")
        stop_btn.setFixedWidth(68)
        stop_btn.clicked.connect(self._on_stop)
        cmd_row.addWidget(stop_btn)

        layout.addLayout(cmd_row)

        # Row 5: Collapsible Action Feed
        self._log_box = QTextEdit()
        self._log_box.setObjectName("ActionLog")
        self._log_box.setReadOnly(True)
        self._log_box.setFixedHeight(156)
        self._log_box.setVisible(False)
        layout.addWidget(self._log_box)

        self.setFixedWidth(1060)
        self.adjustSize()

    def _animate(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, now - self._last_tick)
        self._last_tick = now
        self._voice_bar.tick()
        self._speech_pills.tick()
        self._orb.update()
        self._root.advance(dt)
        # Track the last non-Freefall foreground window (~5 Hz) so typing in HUD restores focus cleanly on Enter
        self._fg_poll_counter = (self._fg_poll_counter + 1) % 12
        if self._fg_poll_counter == 0:
            try:
                fg = get_foreground_window_info()
                if fg and fg.pid != self._own_pid and fg.hwnd:
                    self._last_external_hwnd = fg.hwnd
            except Exception:
                pass
        if self._confirm_visible:
            timeout = float(self._cfg.safety.confirm_timeout_seconds or 0.0)
            if timeout > 0.0:
                rem = max(0.0, 1.0 - (now - self._confirm_started_at) / timeout)
                self._confirm_bar.setValue(int(rem * 1000))
            else:
                # Smooth breathing amber-coral pulse when no hard timeout is configured
                pulse = 0.55 + 0.45 * abs(math.sin((now - self._confirm_started_at) * 2.2))
                self._confirm_bar.setValue(int(pulse * 1000))

    def _fit_height(self) -> None:
        self.layout().activate()
        self._root.layout().activate()
        self.adjustSize()
        sh = self.sizeHint().height()
        if sh > 0:
            self.setFixedHeight(sh)

    def _restore_or_center_position(self) -> None:
        self._fit_height()
        saved = self._memory.get_hud_pos() if self._memory else None
        if saved is not None:
            vx, vy, vw, vh = get_virtual_screen_rect()
            sx, sy = saved
            if vx <= sx <= vx + vw - 120 and vy <= sy <= vy + vh - 60:
                self.move(sx, sy)
                return
        self._position_bottom_center()

    def _position_bottom_center(self) -> None:
        sw, sh = get_primary_screen_size()
        self._fit_height()
        x = max(16, (sw - self.width()) // 2)
        y = max(16, sh - self.height() - 54)
        self.move(x, y)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._win32_configured and self._cfg.ui.exclude_from_capture:
            set_window_capture_excluded(int(self.winId()), True)
            self._win32_configured = True

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._position_bottom_center()
            if self._memory:
                self._memory.save_hud_pos(self.x(), self.y())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint() - self._drag_offset
            # Clamp cleanly to full multi-monitor virtual desktop with magnetic snap to primary center
            vx, vy, vw, vh = get_virtual_screen_rect()
            pw, _ = get_primary_screen_size()
            cx = (pw - self.width()) // 2
            if abs(pos.x() - cx) < 18:
                pos.setX(cx)
            pos.setX(max(vx + 8, min(vx + vw - self.width() - 8, pos.x())))
            pos.setY(max(vy + 8, min(vy + vh - self.height() - 8, pos.y())))
            self.move(pos)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and self._memory:
            self._memory.save_hud_pos(self.x(), self.y())
        self._drag_offset = None

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Up and self._cmd_history:
                self._hist_idx = max(0, self._hist_idx - 1)
                self._input.setText(self._cmd_history[self._hist_idx])
                return True
            if key == Qt.Key.Key_Down and self._cmd_history:
                self._hist_idx = min(len(self._cmd_history), self._hist_idx + 1)
                self._input.setText(
                    self._cmd_history[self._hist_idx] if self._hist_idx < len(self._cmd_history) else ""
                )
                return True
        return super().eventFilter(obj, event)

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
        if not self._cmd_history or self._cmd_history[-1] != text:
            self._cmd_history.append(text)
            if len(self._cmd_history) > 50:
                del self._cmd_history[:-50]
        self._hist_idx = len(self._cmd_history)
        if self._memory:
            self._memory.push_command(text)
        # Restore focus to the real target application behind the HUD before Freefall captures UIA/Vision!
        target_hwnd = self._last_external_hwnd
        if target_hwnd:
            try:
                focus_window_by_hwnd(target_hwnd)
            except Exception:
                pass
            QTimer.singleShot(45, lambda cmd=text: self._on_submit(cmd))
        else:
            self._on_submit(text)

    @staticmethod
    def _plan_label(mode: str) -> str:
        return {"auto": "Plan:A", "always": "Plan:ON", "off": "Plan:0"}.get(mode, "Plan:A")

    def _toggle_planner_mode(self) -> None:
        if not self._on_planner_toggle:
            return
        mode = self._on_planner_toggle()
        self._plan_btn.setText(self._plan_label(mode))
        self._plan_btn.setProperty("active", mode == "always")
        self._plan_btn.style().unpolish(self._plan_btn)
        self._plan_btn.style().polish(self._plan_btn)

    def _toggle_compact(self) -> None:
        self._compact_mode = not self._compact_mode
        show_full = not self._compact_mode
        self._input.setVisible(show_full)
        self._run_btn.setVisible(show_full)
        self._speed_combo.setVisible(show_full)
        self._plan_btn.setVisible(show_full)
        self._model_combo.setVisible(show_full)
        self._refresh_btn.setVisible(show_full)
        self._mission_btn.setVisible(show_full)
        self._sfx_btn.setVisible(show_full)
        if self._compact_mode:
            self._log_box.setVisible(False)
            self._mission_drawer.setVisible(False)
            self._runtime_popover.hide()
            self._status_lbl.setVisible(False)
            self._voice_bar.setMinimumWidth(260)
            self.setFixedWidth(590)
            self._compact_btn.setText("Full")
        else:
            self._status_lbl.setVisible(True)
            self._voice_bar.setMinimumWidth(164)
            self.setFixedWidth(1060)
            self._compact_btn.setText("Pill")
        self._position_bottom_center()

    def _toggle_log(self) -> None:
        if self._compact_mode:
            self._toggle_compact()
        vis = not self._log_box.isVisible()
        self._log_box.setVisible(vis)
        self._fit_height()

    def _toggle_voice_mode(self) -> None:
        mode = self._on_voice_mode_toggle()
        is_live = mode == "hands_free"
        self._mic_btn.setText("LIVE" if is_live else "PTT")
        self._mic_btn.setProperty("active", is_live)
        self._mic_btn.style().unpolish(self._mic_btn)
        self._mic_btn.style().polish(self._mic_btn)

    def _toggle_cues(self) -> None:
        if not self._on_cues_toggle:
            return
        on = self._on_cues_toggle()
        self._sfx_btn.setText("SFX" if on else "QUIET")
        self._sfx_btn.setProperty("active", on)
        self._sfx_btn.style().unpolish(self._sfx_btn)
        self._sfx_btn.style().polish(self._sfx_btn)

    def _toggle_mission_drawer(self) -> None:
        if self._compact_mode:
            self._toggle_compact()
        vis = not self._mission_drawer.isVisible()
        self._mission_pinned = vis
        self._mission_drawer.setVisible(vis)
        self._fit_height()

    def _focus_steer_input(self) -> None:
        if self._compact_mode:
            self._toggle_compact()
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def _toggle_runtime_popover(self) -> None:
        if self._runtime_popover.isVisible():
            self._runtime_popover.hide()
            return
        if self._local_models_meta:
            self._runtime_popover.set_models(self._local_models_meta, self._active_model_id)
        self._runtime_popover.adjustSize()
        gx = self.x() + self.width() - self._runtime_popover.width() - 24
        gy = max(24, self.y() - self._runtime_popover.height() - 10)
        self._runtime_popover.move(gx, gy)
        self._runtime_popover.show()
        self._runtime_popover.raise_()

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
        model_id = self._model_combo.currentData() or text
        self._on_model_select(str(model_id))

    def _resolve_confirm(self, approved: bool) -> None:
        self._confirm_visible = False
        self._confirm_frame.setVisible(False)
        self._fit_height()
        self._on_confirm(approved)

    # ---------- Slots updated by UISignals ----------

    def set_state(self, state: str, detail: str) -> None:
        self._state = state
        self._root.set_visual_state(state)
        self._orb.set_state(state)
        self._voice_bar.set_state(state)
        trimmed = detail[:68] + ("…" if len(detail) > 68 else "")
        self._status_lbl.setText(trimmed)

        if state == "listening":
            self._speech_pills.start_listening()
            self._fit_height()
        elif state == "idle" and self._speech_pills.isVisible():
            self._speech_pills.finish_without_transcript()
            self._fit_height()

        if state not in ("confirm", "listening") and self._confirm_visible:
            self._confirm_visible = False
            self._confirm_frame.setVisible(False)
            self._fit_height()

    def show_voice_preview(self, text: str) -> None:
        self._speech_pills.set_preview(text)
        self._fit_height()

    def upsert_spec_pill(self, pill_id: str, label: str, state: str, latency_ms: float = 0.0) -> None:
        self._speech_pills.upsert_pill(pill_id, label, state, latency_ms)
        self._fit_height()

    def finish_voice_preview(self) -> None:
        if self._state == "listening":
            self.set_state("idle", "Ready")

    def show_voice_transcript(self, text: str, stt_ms: float) -> None:
        self._speech_pills.set_final_transcript(text, stt_ms)
        self._fit_height()

    def update_mission(self, payload: dict) -> None:
        self._mission_drawer.update_mission(payload)
        if not self._compact_mode and (payload.get("status") == "running" or self._mission_pinned or self._mission_drawer.isVisible()):
            self._mission_drawer.setVisible(True)
            self._fit_height()

    def set_local_models(self, models: list[dict], active_id: str = "") -> None:
        self._local_models_meta = models
        if active_id:
            self._active_model_id = active_id
        self._runtime_popover.set_models(models, self._active_model_id)

    def push_voice_spectrum(self, level: float, bands: list[float], talking: bool) -> None:
        self._voice_bar.push_spectrum(level, bands, talking)
        vis_state = "listening" if talking else self._state
        self._orb.set_state(vis_state, level)
        self._root.set_visual_state(vis_state, level)

    def append_log(self, kind: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        colors = {
            "user": "#38bdf8",
            "steer": "#c084fc",
            "action": "#5eead4",
            "think": "#a78bfa",
            "spec": "#22d3ee",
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
        tier_short = "UIA" if "UIA" in ev.tier else ("VISION" if "Vision" in ev.tier else "OS")
        lat = ev.reaction_ms or ev.ttfa_ms
        self._telemetry_lbl.setText(f"{tier_short} · {lat:.0f}ms · {ev.apm:.0f} APM")
        self._runtime_popover.update_waterfall(ev)

    def show_confirm(self, risk: RiskAssessment) -> None:
        self._confirm_visible = True
        self._confirm_started_at = time.perf_counter()
        self._confirm_bar.setValue(1000)
        self._confirm_lbl.setText(
            f"[{risk.category.upper()} GUARD] {risk.reason} — {risk.action_summary}"
        )
        self._confirm_frame.setVisible(True)
        self._fit_height()
        self.show()
        self.raise_()
        self.activateWindow()

    def set_model_info(self, info: ModelInfo) -> None:
        self._active_model_id = info.id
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
            badge = (
                "E4B · VISION" if ("gemma" in short.lower() and info.vision_capable)
                else ("VISION+UIA" if info.vision_capable else "UIA-FAST")
            )
            self._telemetry_lbl.setText(f"{badge} · READY")
            if self._local_models_meta:
                self._runtime_popover.set_models(self._local_models_meta, info.id)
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
