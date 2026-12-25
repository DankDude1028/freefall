"""Flagship Skydive+ transparent click-through desktop overlay.

60 FPS GPU-friendly vector animations excluded from capture (WDA_EXCLUDEFROMCAPTURE):
- Smooth state-ramped multi-layer holographic aurora edge bloom (voice-reactive)
- Smooth quadratic Bezier plasma cursor trail with glowing head spark
- Spring-overshoot (easeOutBack) lock-on corner brackets + auto-clamped glass tag
- Dual-harmonic click shockwaves + precision micro-crosshair flash
- Curved coaching callout arrows, breathing circles, and frosted Dynamic-Island subtitles
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from freefall.config import UIConfig
from freefall.win32_utils import (
    get_primary_screen_size,
    get_virtual_screen_rect,
    make_window_clickthrough,
    set_window_capture_excluded,
)


def _ease_out_back(t: float, overshoot: float = 1.7) -> float:
    t = max(0.0, min(1.0, t))
    inv = t - 1.0
    return 1.0 + (overshoot + 1.0) * (inv ** 3) + overshoot * (inv ** 2)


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
    "listening": ("#38bdf8", "#818cf8", "#2dd4bf"),
    "acting": ("#10b981", "#06b6d4", "#38bdf8"),
    "confirm": ("#f59e0b", "#f43f5e", "#fb923c"),
    "override": ("#f43f5e", "#fb7185", "#e11d48"),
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

        vx, vy, vw, vh = get_virtual_screen_rect()
        pw, ph = get_primary_screen_size()
        self._vx = vx
        self._vy = vy
        self._primary_w = pw
        self._primary_h = ph
        self.setGeometry(vx, vy, vw, vh)

        self._state = "idle"
        self._last_active_state = "acting"
        self._state_changed_at = time.perf_counter()
        self._glow_alpha = 0.0
        self._voice_energy = 0.0
        self._smooth_energy = 0.0
        self._reticles: list[_ReticleItem] = []
        self._trail: deque[_TrailPoint] = deque(maxlen=14)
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
        if state in STATE_AURORA:
            self._last_active_state = state
        self._state_changed_at = time.perf_counter()
        self._ensure_animating()

    def set_voice_energy(self, level: float) -> None:
        self._voice_energy = max(0.0, min(1.0, level))
        if self._state == "listening" and level > 0.04:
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
        # Adaptive cadence: during high-APM bursts (<240ms between actions), tighten reticle lifetime
        # and cap active reticles so visuals stay razor-sharp instead of stacking 8-deep.
        recent_burst = bool(self._reticles and (now - self._reticles[-1].created_at) < 0.24)
        dur_s = 0.22 if recent_burst else max(0.36, self._cfg.reticle_duration_ms / 1000.0)
        if len(self._reticles) >= 3:
            self._reticles = self._reticles[-2:]
        self._reticles.append(
            _ReticleItem(
                x=x,
                y=y,
                label=label[:32],
                created_at=now,
                duration_s=dur_s,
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
        dur = duration_s or (3.6 if color == "#ff4d6d" else 1.05)
        self._highlights.append(
            _HighlightItem(
                rect=(left, top, right, bottom),
                label=label[:40],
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
                duration_s=max(2.0, self._cfg.annotation_duration_ms / 1000.0),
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
        while self._trail and (now - self._trail[0].created_at) > 1.25:
            self._trail.popleft()
        if self._subtitle and (now - self._subtitle.created_at) >= self._subtitle.duration_s:
            self._subtitle = None

        if self._state == "override" and (now - self._state_changed_at) > 1.25:
            self._state = "idle"

        # Smooth spring ramp for border aurora glow and voice reactivity
        target_alpha = 1.0 if (self._cfg.show_edge_glow and self._state in STATE_AURORA) else 0.0
        k_alpha = 0.22 if target_alpha > self._glow_alpha else 0.14
        self._glow_alpha += (target_alpha - self._glow_alpha) * k_alpha
        if self._glow_alpha < 0.01 and target_alpha == 0.0:
            self._glow_alpha = 0.0

        self._smooth_energy += (self._voice_energy - self._smooth_energy) * 0.28

        if (
            self._glow_alpha <= 0.005
            and not self._reticles
            and not self._trail
            and not self._highlights
            and not self._annotations
            and self._subtitle is None
        ):
            self._timer.stop()
        self.update()

    def _to_local(self, x: float, y: float) -> tuple[float, float]:
        # Support both full virtual-desktop geometry and explicit offscreen preview sizes
        if self.width() < self._primary_w and self.x() == 0 and self.y() == 0:
            return x, y
        return x - self._vx, y - self._vy

    def _primary_box(self) -> QRectF:
        if self.width() < self._primary_w and self.x() == 0 and self.y() == 0:
            return QRectF(0, 0, self.width(), self.height())
        return QRectF(-self._vx, -self._vy, self._primary_w, self._primary_h)

    def paintEvent(self, event) -> None:  # noqa: N802
        now = time.perf_counter()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        pbox = self._primary_box()

        # 1. Fluid Multi-Layer Holographic Aurora Screen-Edge Glow (anchored cleanly to primary monitor)
        if self._cfg.show_edge_glow and self._glow_alpha > 0.01:
            palette_key = self._state if self._state in STATE_AURORA else self._last_active_state
            c1_hex, c2_hex, c3_hex = STATE_AURORA[palette_key]
            pulse = 0.72 + 0.28 * math.sin(now * 4.2)
            if palette_key == "listening":
                pulse = min(1.0, 0.56 + self._smooth_energy * 0.72 + 0.14 * math.sin(now * 5.6))
            elif palette_key == "override":
                pulse = max(0.0, 1.0 - (now - self._state_changed_at) / 1.25)
            intensity = pulse * self._glow_alpha

            spin = 95.0 if palette_key == "acting" else (65.0 + 90.0 * self._smooth_energy)
            angle = (now * spin) % 360.0
            cx_w, cy_h = pbox.center().x(), pbox.center().y()

            # Outer atmospheric vignette bloom
            outer_bloom = QConicalGradient(cx_w, cy_h, angle)
            for pos, hx in ((0.0, c1_hex), (0.35, c2_hex), (0.7, c3_hex), (1.0, c1_hex)):
                col = QColor(hx)
                col.setAlpha(int(34 * intensity))
                outer_bloom.setColorAt(pos, col)

            mid_bloom = QConicalGradient(cx_w, cy_h, angle)
            for pos, hx in ((0.0, c1_hex), (0.5, c2_hex), (1.0, c1_hex)):
                col = QColor(hx)
                col.setAlpha(int(82 * intensity))
                mid_bloom.setColorAt(pos, col)

            laser = QConicalGradient(cx_w, cy_h, angle)
            for pos, hx in ((0.0, c1_hex), (0.33, c2_hex), (0.66, c3_hex), (1.0, c1_hex)):
                col = QColor(hx)
                col.setAlpha(int(230 * intensity))
                laser.setColorAt(pos, col)

            painter.setBrush(Qt.BrushStyle.NoBrush)
            extra = 10.0 * self._smooth_energy if palette_key == "listening" else 0.0
            painter.setPen(QPen(outer_bloom, 24.0 + extra))
            painter.drawRoundedRect(pbox.adjusted(9, 9, -9, -9), 16, 16)
            painter.setPen(QPen(mid_bloom, 9.5 + extra * 0.45))
            painter.drawRoundedRect(pbox.adjusted(4.5, 4.5, -4.5, -4.5), 13, 13)
            painter.setPen(QPen(laser, 2.5))
            painter.drawRoundedRect(pbox.adjusted(1.5, 1.5, -1.5, -1.5), 10, 10)

        # 2. Smooth Curved Plasma Cursor Ribbon Trail + Head Spark (works across all monitors!)
        if len(self._trail) >= 2:
            pts = list(self._trail)
            for i in range(1, len(pts)):
                p0, p1 = pts[i - 1], pts[i]
                age = now - p1.created_at
                fade = max(0.0, 1.0 - age / 1.25)
                if fade <= 0.02:
                    continue
                x0, y0 = self._to_local(p0.x, p0.y)
                x1, y1 = self._to_local(p1.x, p1.y)
                mx = (x0 + x1) / 2.0
                my = (y0 + y1) / 2.0
                dx, dy = x1 - x0, y1 - y0
                dist = max(1.0, math.hypot(dx, dy))
                # Suppress plasma trails across huge cross-monitor jumps so dual-monitor views stay clean
                if dist > 1400.0:
                    continue
                bend = min(28.0, dist * 0.12)
                ctrl = QPointF(mx - (dy / dist) * bend, my + (dx / dist) * bend)

                curve = QPainterPath()
                curve.moveTo(x0, y0)
                curve.quadTo(ctrl, QPointF(x1, y1))

                grad = QLinearGradient(x0, y0, x1, y1)
                c_start = QColor("#38bdf8")
                c_start.setAlpha(int(24 * fade))
                c_end = QColor("#00f5a0")
                c_end.setAlpha(int(215 * fade))
                grad.setColorAt(0.0, c_start)
                grad.setColorAt(1.0, c_end)

                halo_grad = QLinearGradient(x0, y0, x1, y1)
                h0 = QColor("#06b6d4")
                h0.setAlpha(int(12 * fade))
                h1 = QColor("#2dd4bf")
                h1.setAlpha(int(72 * fade))
                halo_grad.setColorAt(0.0, h0)
                halo_grad.setColorAt(1.0, h1)

                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(halo_grad, 9.0 * fade + 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(curve)
                painter.setPen(QPen(grad, 2.8 * fade + 0.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(curve)

            last = pts[-1]
            head_fade = max(0.0, 1.0 - (now - last.created_at) / 0.85)
            if head_fade > 0.04:
                lx, ly = self._to_local(last.x, last.y)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(240, 253, 250, int(230 * head_fade)))
                painter.drawEllipse(QPointF(lx, ly), 4.0 * head_fade, 4.0 * head_fade)

        # 3. Spring-Overshoot (easeOutBack) Lock-On Corner Brackets + Frosted Tag
        badge_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(badge_font)
        for h in self._highlights:
            prog = min(1.0, (now - h.created_at) / h.duration_s)
            lock_t = min(1.0, prog * 4.5)
            snap = (1.0 - _ease_out_back(lock_t, 1.35)) * 12.0
            fade = 1.0 - max(0.0, (prog - 0.72) / 0.28)
            col = QColor(h.color)
            col.setAlpha(int(245 * fade))
            fill = QColor(h.color)
            fill.setAlpha(int(24 * fade))

            rl, rt, rr, rb = h.rect
            l, t = self._to_local(rl, rt)
            r, b = self._to_local(rr, rb)
            rect = QRectF(l - snap, t - snap, max(16, (r - l) + 2 * snap), max(16, (b - t) + 2 * snap))
            painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(70 * fade)), 1.0))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 8, 8)

            blen = min(18.0, rect.width() * 0.34, rect.height() * 0.34)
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
                tw = fm.horizontalAdvance(h.label) + 20
                th = fm.height() + 8
                pill_x = max(12.0, min(self.width() - tw - 12.0, rect.left()))
                pill_y = rect.top() - th - 7.0
                if pill_y < 12.0:
                    pill_y = min(self.height() - th - 12.0, rect.bottom() + 7.0)
                pill = QRectF(pill_x, pill_y, tw, th)
                painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(185 * fade)), 1.2))
                painter.setBrush(QColor(10, 15, 28, int(238 * fade)))
                painter.drawRoundedRect(pill, 8, 8)
                painter.setPen(QColor(241, 245, 249, int(255 * fade)))
                painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, h.label)

        # 4. Tactical Corner-Bracket Reticle Choreography (Acquire -> Snap -> Verify Fade)
        for r in self._reticles:
            rx, ry = self._to_local(r.x, r.y)
            prog = min(1.0, (now - r.created_at) / r.duration_s)
            snap_t = min(1.0, prog / 0.35)
            snap = _ease_out_back(snap_t, 1.35)
            ease = 1.0 - (1.0 - prog) ** 3
            fade = (1.0 - prog) ** 1.15

            # Soft radial acquisition glow
            glow = QRadialGradient(rx, ry, 30.0)
            g0 = QColor("#10b981" if prog > 0.45 else "#22d3ee")
            g0.setAlpha(int(108 * fade))
            g1 = QColor("#06b6d4")
            g1.setAlpha(0)
            glow.setColorAt(0.0, g0)
            glow.setColorAt(1.0, g1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(rx, ry), 30.0, 30.0)

            # 4 tactical corner brackets snapping inward from 24px -> 12px
            half = 24.0 - 12.0 * min(1.05, snap) + 5.0 * max(0.0, prog - 0.55)
            blen = 7.5
            bcol = QColor("#34d399" if prog > 0.45 else "#38bdf8")
            bcol.setAlpha(int(245 * fade))
            painter.setPen(QPen(bcol, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for sx, sy in ((-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)):
                cx, cy = rx + sx * half, ry + sy * half
                painter.drawLine(QPointF(cx, cy), QPointF(cx - sx * blen, cy))
                painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - sy * blen))

            # Crisp expanding click shockwave ring
            rad1 = 6.0 + 26.0 * ease
            c1 = QColor("#2dd4bf")
            c1.setAlpha(int(185 * fade))
            painter.setPen(QPen(c1, 1.6))
            painter.drawEllipse(QPointF(rx, ry), rad1, rad1)

            # Center precision dot
            core = QColor("#f8fafc")
            core.setAlpha(int(255 * fade))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(core)
            painter.drawEllipse(QPointF(rx, ry), 3.0, 3.0)

        # 5. Flagship Coaching Annotations (Spring Box / Breathing Circle / Curved Filled Arrow)
        callout_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(callout_font)
        for a in self._annotations:
            ax, ay = self._to_local(a.x, a.y)
            prog = min(1.0, (now - a.created_at) / a.duration_s)
            pop_scale = 0.78 + 0.22 * _ease_out_back(min(1.0, prog * 5.5), 1.4)
            fade = 1.0 - max(0.0, (prog - 0.82) / 0.18)
            accent = QColor("#38bdf8")
            accent.setAlpha(int(245 * fade))
            box_fill = QColor(56, 189, 248, int(34 * fade))

            sw = a.w * pop_scale
            sh = a.h * pop_scale
            box = QRectF(ax - sw / 2.0, ay - sh / 2.0, sw, sh)
            painter.setPen(QPen(accent, 2.6))
            painter.setBrush(box_fill)
            if a.shape == "circle":
                pulse_r = 1.0 + 0.04 * math.sin(now * 6.0)
                cbox = QRectF(ax - (sw * pulse_r) / 2.0, ay - (sh * pulse_r) / 2.0, sw * pulse_r, sh * pulse_r)
                painter.drawEllipse(cbox)
            elif a.shape == "arrow":
                start_pt = QPointF(ax + 82.0, max(40.0, ay - 72.0))
                ctrl_pt = QPointF(ax + 28.0, max(24.0, ay - 62.0))
                end_pt = QPointF(ax + 9.0, ay - 9.0)
                apath = QPainterPath()
                apath.moveTo(start_pt)
                apath.quadTo(ctrl_pt, end_pt)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(accent, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(apath)
                ang = math.atan2(end_pt.y() - ctrl_pt.y(), end_pt.x() - ctrl_pt.x())
                head_len = 15.0
                p1 = QPointF(end_pt.x() - head_len * math.cos(ang - 0.42), end_pt.y() - head_len * math.sin(ang - 0.42))
                p2 = QPointF(end_pt.x() - head_len * math.cos(ang + 0.42), end_pt.y() - head_len * math.sin(ang + 0.42))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawPolygon(QPolygonF([end_pt, p1, p2]))
                painter.setBrush(QColor(16, 185, 129, int(245 * fade)))
                painter.drawEllipse(QPointF(ax, ay), 5.5, 5.5)
            else:
                painter.drawRoundedRect(box, 11, 11)

            if a.text:
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(a.text) + 32
                th = fm.height() + 14
                if a.shape == "arrow":
                    cx = max(14.0, min(self.width() - tw - 14.0, (ax + 82.0) - tw / 2.0))
                    cy = max(14.0, (ay - 72.0) - th - 10.0)
                else:
                    cx = max(14.0, min(self.width() - tw - 14.0, box.center().x() - tw / 2.0))
                    cy = box.top() - th - 12.0
                    if cy < 14.0:
                        cy = box.bottom() + 12.0
                card = QRectF(cx, cy, tw, th)
                path = QPainterPath()
                path.addRoundedRect(card, 11, 11)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.fillPath(path, QColor(9, 14, 26, int(244 * fade)))
                painter.setPen(QPen(accent, 1.4))
                painter.drawPath(path)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(16, 185, 129, int(235 * fade)))
                painter.drawRoundedRect(QRectF(cx + 7.0, cy + 6.0, 3.2, th - 12.0), 1.6, 1.6)
                painter.setPen(QColor(245, 250, 255, int(255 * fade)))
                painter.drawText(QRectF(cx + 14.0, cy, tw - 18.0, th), Qt.AlignmentFlag.AlignCenter, a.text)

        # 6. Dynamic-Island Style Live Subtitle Pill (centered on primary monitor)
        if self._subtitle is not None:
            sub = self._subtitle
            prog = min(1.0, (now - sub.created_at) / sub.duration_s)
            enter = min(1.0, prog * 7.5)
            enter_ease = 1.0 - (1.0 - enter) ** 3
            fade = enter_ease * (1.0 - max(0.0, (prog - 0.82) / 0.18))
            sub_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.setFont(sub_font)
            fm = painter.fontMetrics()
            tag_w = fm.horizontalAdvance(sub.tag) + 16
            body_w = fm.horizontalAdvance(sub.text)
            tw = min(pbox.width() - 80, tag_w + body_w + 38)
            th = fm.height() + 16
            sx = pbox.left() + (pbox.width() - tw) / 2.0
            sy = pbox.top() + 10.0 + 14.0 * enter_ease
            pill = QRectF(sx, sy, tw, th)

            painter.setPen(QPen(QColor(56, 189, 248, int(185 * fade)), 1.3))
            painter.setBrush(QColor(9, 14, 26, int(236 * fade)))
            painter.drawRoundedRect(pill, th / 2.0, th / 2.0)

            tag_col = "#10b981" if sub.tag == "YOU" else ("#f59e0b" if sub.tag in ("GUARD", "WARN") else "#38bdf8")
            tc = QColor(tag_col)
            tag_rect = QRectF(sx + 8.0, sy + 5.0, tag_w, th - 10.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tc.red(), tc.green(), tc.blue(), int(46 * fade)))
            painter.drawRoundedRect(tag_rect, (th - 10.0) / 2.0, (th - 10.0) / 2.0)
            painter.setPen(QColor(tc.red(), tc.green(), tc.blue(), int(255 * fade)))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, sub.tag)

            painter.setPen(QColor(241, 245, 249, int(255 * fade)))
            body_rect = QRectF(sx + tag_w + 16.0, sy, tw - tag_w - 26.0, th)
            painter.drawText(body_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sub.text)

        painter.end()
