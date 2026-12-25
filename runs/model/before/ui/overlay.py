"""Cinematic Skydive+ transparent click-through desktop overlay (aurora glow, comet trails, lock-on brackets, callouts, live subtitles)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from freefall.config import UIConfig
from freefall.win32_utils import (
    get_primary_screen_size,
    make_window_clickthrough,
    set_window_capture_excluded,
)


@dataclass(slots=True)
class _ReticleItem:
    x: int
    y: int
    label: str
    created_at: float
    duration_s: float


@dataclass(slots=True)
class _TrailPoint:
    x: int
    y: int
    created_at: float


@dataclass(slots=True)
class _HighlightItem:
    rect: tuple[int, int, int, int]
    label: str
    color: str
    created_at: float
    duration_s: float


@dataclass(slots=True)
class _AnnotationItem:
    x: int
    y: int
    w: int
    h: int
    text: str
    shape: str  # "box", "circle", "arrow"
    created_at: float
    duration_s: float


@dataclass(slots=True)
class _SubtitleItem:
    tag: str
    text: str
    created_at: float
    duration_s: float


STATE_AURORA: dict[str, tuple[str, str, str]] = {
    "listening": ("#00e5ff", "#818cf8", "#38bdf8"),
    "acting": ("#00f5a0", "#00d9f5", "#38bdf8"),
    "confirm": ("#fbbf24", "#ff4d6d", "#f97316"),
    "override": ("#ff4d6d", "#fb7185", "#f43f5e"),
}


class VisualOverlay(QWidget):
    """60 FPS click-through Skydive+ visual overlay excluded from capture (WDA_EXCLUDEFROMCAPTURE)."""

    def __init__(self, cfg: UIConfig) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self._cfg = cfg
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        sw, sh = get_primary_screen_size()
        self.setGeometry(0, 0, sw, sh)

        self._state = "idle"
        self._state_changed_at = time.perf_counter()
        self._voice_energy = 0.0
        self._reticles: list[_ReticleItem] = []
        self._trail: deque[_TrailPoint] = deque(maxlen=10)
        self._highlights: list[_HighlightItem] = []
        self._annotations: list[_AnnotationItem] = []
        self._subtitle: _SubtitleItem | None = None
        self._win32_configured = False

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # silky 60 FPS only when animating
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._win32_configured:
            hwnd = int(self.winId())
            make_window_clickthrough(hwnd)
            if self._cfg.exclude_from_capture:
                set_window_capture_excluded(hwnd, True)
            self._win32_configured = True

    def _ensure_animating(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def set_state(self, state: str) -> None:
        self._state = state
        self._state_changed_at = time.perf_counter()
        self._ensure_animating()

    def set_voice_energy(self, level: float) -> None:
        self._voice_energy = max(0.0, min(1.0, level))
        if self._state == "listening" and level > 0.05:
            self._ensure_animating()

    def set_subtitle(self, tag: str, text: str, duration_s: float = 3.2) -> None:
        if not text.strip():
            return
        self._subtitle = _SubtitleItem(
            tag=tag.upper()[:12],
            text=text.strip()[:110],
            created_at=time.perf_counter(),
            duration_s=duration_s,
        )
        self._ensure_animating()

    def add_reticle(self, x: int, y: int, label: str = "") -> None:
        if not self._cfg.show_reticles:
            return
        now = time.perf_counter()
        self._reticles.append(
            _ReticleItem(
                x=x,
                y=y,
                label=label[:32],
                created_at=now,
                duration_s=max(0.35, self._cfg.reticle_duration_ms / 1000.0),
            )
        )
        self._trail.append(_TrailPoint(x=x, y=y, created_at=now))
        self._ensure_animating()

    def add_highlight(
        self,
        left: int,
        top: int,
        right: int,
        bottom: int,
        label: str = "",
        color: str = "#00e5ff",
        duration_s: float | None = None,
    ) -> None:
        if not self._cfg.show_reticles:
            return
        dur = duration_s or (3.6 if color == "#ff4d6d" else 0.95)
        self._highlights.append(
            _HighlightItem(
                rect=(left, top, right, bottom),
                label=label[:38],
                color=color,
                created_at=time.perf_counter(),
                duration_s=dur,
            )
        )
        self._ensure_animating()

    def add_annotation(self, x: int, y: int, w: int, h: int, text: str, shape: str = "box") -> None:
        self._annotations.append(
            _AnnotationItem(
                x=x,
                y=y,
                w=w,
                h=h,
                text=text[:120],
                shape=shape if shape in ("box", "circle", "arrow") else "box",
                created_at=time.perf_counter(),
                duration_s=max(1.8, self._cfg.annotation_duration_ms / 1000.0),
            )
        )
        self._ensure_animating()

    def clear_annotations(self) -> None:
        self._reticles.clear()
        self._trail.clear()
        self._highlights.clear()
        self._annotations.clear()
        self._subtitle = None
        self.update()

    def _tick(self) -> None:
        now = time.perf_counter()
        self._reticles = [r for r in self._reticles if (now - r.created_at) < r.duration_s]
        self._highlights = [h for h in self._highlights if (now - h.created_at) < h.duration_s]
        self._annotations = [a for a in self._annotations if (now - a.created_at) < a.duration_s]
        while self._trail and (now - self._trail[0].created_at) > 1.1:
            self._trail.popleft()
        if self._subtitle and (now - self._subtitle.created_at) >= self._subtitle.duration_s:
            self._subtitle = None

        if self._state == "override" and (now - self._state_changed_at) > 1.25:
            self._state = "idle"

        active_glow = self._cfg.show_edge_glow and (self._state in STATE_AURORA)
        if (
            not active_glow
            and not self._reticles
            and not self._trail
            and not self._highlights
            and not self._annotations
            and self._subtitle is None
        ):
            self._timer.stop()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        now = time.perf_counter()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Holographic Rotating Aurora Screen-Edge Glow (reacts to voice energy when listening!)
        if self._cfg.show_edge_glow and self._state in STATE_AURORA:
            c1_hex, c2_hex, c3_hex = STATE_AURORA[self._state]
            pulse = 0.65 + 0.35 * math.sin(now * 4.5)
            if self._state == "listening":
                pulse = min(1.0, 0.55 + self._voice_energy * 0.75 + 0.15 * math.sin(now * 6.0))
            elif self._state == "override":
                pulse = max(0.0, 1.0 - (now - self._state_changed_at) / 1.25)

            angle = (now * 75.0) % 360.0
            conic = QConicalGradient(self.width() / 2.0, self.height() / 2.0, angle)
            for pos, hx in ((0.0, c1_hex), (0.33, c2_hex), (0.66, c3_hex), (1.0, c1_hex)):
                col = QColor(hx)
                col.setAlpha(int(215 * pulse))
                conic.setColorAt(pos, col)

            # Soft outer bloom + crisp inner laser edge
            bloom = QConicalGradient(self.width() / 2.0, self.height() / 2.0, angle)
            for pos, hx in ((0.0, c1_hex), (0.5, c2_hex), (1.0, c1_hex)):
                col = QColor(hx)
                col.setAlpha(int(58 * pulse))
                bloom.setColorAt(pos, col)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(bloom, 14.0 if self._state != "listening" else (12.0 + 10.0 * self._voice_energy)))
            painter.drawRoundedRect(QRectF(5, 5, self.width() - 10, self.height() - 10), 12, 12)
            painter.setPen(QPen(conic, 3.2))
            painter.drawRoundedRect(QRectF(2, 2, self.width() - 4, self.height() - 4), 10, 10)

        # 2. Neon Comet Cursor Trail connecting recent waypoints
        if len(self._trail) >= 2:
            pts = list(self._trail)
            for i in range(1, len(pts)):
                p0, p1 = pts[i - 1], pts[i]
                age = now - p1.created_at
                fade = max(0.0, 1.0 - age / 1.1)
                if fade <= 0.02:
                    continue
                grad = QLinearGradient(p0.x, p0.y, p1.x, p1.y)
                c_start = QColor("#00e5ff")
                c_start.setAlpha(int(45 * fade))
                c_end = QColor("#00f5a0")
                c_end.setAlpha(int(210 * fade))
                grad.setColorAt(0.0, c_start)
                grad.setColorAt(1.0, c_end)
                pen = QPen(grad, 3.5 * fade + 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))

        # 3. Sci-Fi Animated Lock-On Corner Bracket Element Highlights
        badge_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(badge_font)
        for h in self._highlights:
            prog = min(1.0, (now - h.created_at) / h.duration_s)
            snap = (1.0 - min(1.0, prog * 5.0)) * 10.0  # crisp 200ms inward lock-on snap
            fade = 1.0 - max(0.0, (prog - 0.68) / 0.32)
            col = QColor(h.color)
            col.setAlpha(int(240 * fade))
            fill = QColor(h.color)
            fill.setAlpha(int(26 * fade))

            l, t, r, b = h.rect
            rect = QRectF(l - snap, t - snap, max(16, (r - l) + 2 * snap), max(16, (b - t) + 2 * snap))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 7, 7)

            # Draw 4 crisp animated targeting corner brackets
            blen = min(18.0, rect.width() * 0.35, rect.height() * 0.35)
            painter.setPen(QPen(col, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            x1, y1, x2, y2 = rect.left(), rect.top(), rect.right(), rect.bottom()
            for (cx, cy, dx, dy) in (
                (x1, y1, blen, blen),
                (x2, y1, -blen, blen),
                (x1, y2, blen, -blen),
                (x2, y2, -blen, -blen),
            ):
                painter.drawLine(QPointF(cx, cy), QPointF(cx + dx, cy))
                painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy))

            if h.label:
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(h.label) + 16
                th = fm.height() + 6
                pill_y = max(8.0, rect.top() - th - 6.0)
                pill = QRectF(rect.left(), pill_y, tw, th)
                painter.setPen(QPen(col, 1.2))
                painter.setBrush(QColor(10, 15, 26, int(230 * fade)))
                painter.drawRoundedRect(pill, 7, 7)
                painter.setPen(QColor(240, 248, 255, int(255 * fade)))
                painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, h.label)

        # 4. Double Shockwave Click Reticles + Precision Crosshair + Tag
        for r in self._reticles:
            prog = min(1.0, (now - r.created_at) / r.duration_s)
            ease = 1.0 - (1.0 - prog) ** 3
            fade = 1.0 - prog

            # Soft radial neon glow
            glow = QRadialGradient(r.x, r.y, 34.0)
            g0 = QColor("#00f5a0")
            g0.setAlpha(int(120 * fade))
            g1 = QColor("#00e5ff")
            g1.setAlpha(0)
            glow.setColorAt(0.0, g0)
            glow.setColorAt(1.0, g1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(r.x, r.y), 34.0, 34.0)

            # Outer shockwave ring
            rad1 = 8.0 + 34.0 * ease
            c1 = QColor("#00f5d4")
            c1.setAlpha(int(240 * fade))
            painter.setPen(QPen(c1, 2.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(r.x, r.y), rad1, rad1)

            # Delayed inner secondary shockwave
            if prog > 0.14:
                p2 = min(1.0, (prog - 0.14) / 0.86)
                rad2 = 5.0 + 22.0 * (1.0 - (1.0 - p2) ** 2)
                c2 = QColor("#38bdf8")
                c2.setAlpha(int(200 * (1.0 - p2)))
                painter.setPen(QPen(c2, 1.8))
                painter.drawEllipse(QPointF(r.x, r.y), rad2, rad2)

            # Crisp center core dot + micro-ticks
            core = QColor("#f0fdfa")
            core.setAlpha(int(255 * fade))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(core)
            painter.drawEllipse(QPointF(r.x, r.y), 3.8, 3.8)

        # 5. Skydive Coaching Annotations (Pop-In Box / Pulsing Circle / Glowing Vector Arrow)
        callout_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(callout_font)
        for a in self._annotations:
            prog = min(1.0, (now - a.created_at) / a.duration_s)
            pop = min(1.0, prog * 7.0)
            pop_scale = 0.82 + 0.18 * (1.0 - (1.0 - pop) ** 3)
            fade = 1.0 - max(0.0, (prog - 0.82) / 0.18)
            accent = QColor("#38bdf8")
            accent.setAlpha(int(245 * fade))
            box_fill = QColor(56, 189, 248, int(38 * fade))

            sw = a.w * pop_scale
            sh = a.h * pop_scale
            box = QRectF(a.x - sw / 2.0, a.y - sh / 2.0, sw, sh)
            painter.setPen(QPen(accent, 2.8))
            painter.setBrush(box_fill)
            if a.shape == "circle":
                pulse_r = 1.0 + 0.04 * math.sin(now * 6.5)
                cbox = QRectF(a.x - (sw * pulse_r) / 2.0, a.y - (sh * pulse_r) / 2.0, sw * pulse_r, sh * pulse_r)
                painter.drawEllipse(cbox)
            elif a.shape == "arrow":
                start_pt = QPointF(a.x + 76.0, max(38.0, a.y - 68.0))
                end_pt = QPointF(a.x + 7.0, a.y - 7.0)
                painter.setPen(QPen(accent, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(start_pt, end_pt)
                ang = math.atan2(end_pt.y() - start_pt.y(), end_pt.x() - start_pt.x())
                head_len = 16.0
                p1 = QPointF(end_pt.x() - head_len * math.cos(ang - 0.45), end_pt.y() - head_len * math.sin(ang - 0.45))
                p2 = QPointF(end_pt.x() - head_len * math.cos(ang + 0.45), end_pt.y() - head_len * math.sin(ang + 0.45))
                painter.drawLine(end_pt, p1)
                painter.drawLine(end_pt, p2)
                painter.setBrush(QColor(0, 245, 160, int(245 * fade)))
                painter.drawEllipse(QPointF(a.x, a.y), 6.0, 6.0)
            else:
                painter.drawRoundedRect(box, 10, 10)

            if a.text:
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(a.text) + 24
                th = fm.height() + 12
                cx = max(14.0, min(self.width() - tw - 14.0, box.center().x() - tw / 2.0))
                cy = box.top() - th - 12.0
                if cy < 14.0:
                    cy = box.bottom() + 12.0
                card = QRectF(cx, cy, tw, th)
                path = QPainterPath()
                path.addRoundedRect(card, 11, 11)
                painter.fillPath(path, QColor(9, 13, 24, int(238 * fade)))
                painter.setPen(QPen(accent, 1.5))
                painter.drawPath(path)
                painter.setPen(QColor(245, 250, 255, int(255 * fade)))
                painter.drawText(card, Qt.AlignmentFlag.AlignCenter, a.text)

        # 6. Floating Skydive Live Subtitle Toast (top-center subtle pill for voice & status clarity)
        if self._subtitle is not None:
            sub = self._subtitle
            prog = min(1.0, (now - sub.created_at) / sub.duration_s)
            fade = min(1.0, prog * 8.0) * (1.0 - max(0.0, (prog - 0.8) / 0.2))
            sub_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.setFont(sub_font)
            full_txt = f"{sub.tag}:  {sub.text}"
            fm = painter.fontMetrics()
            tw = min(self.width() - 80, fm.horizontalAdvance(full_txt) + 34)
            th = fm.height() + 14
            sx = (self.width() - tw) / 2.0
            sy = 24.0
            pill = QRectF(sx, sy, tw, th)
            painter.setPen(QPen(QColor(56, 189, 248, int(190 * fade)), 1.4))
            painter.setBrush(QColor(10, 15, 26, int(228 * fade)))
            painter.drawRoundedRect(pill, th / 2.0, th / 2.0)
            painter.setPen(QColor(236, 253, 255, int(255 * fade)))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, full_txt)

        painter.end()
