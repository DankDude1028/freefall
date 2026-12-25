"""What Freefall draws on top of your screen: its cursor, the control it is about to use, and notes for you.

One click-through window per display, so coordinates stay exact when displays use different scaling.
Nothing repaints while Freefall is idle, and only the changed area repaints while it works. The
windows are left out of screen capture, so the model never sees its own drawings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QWidget

from freefall.config import UIConfig
from freefall.ui import theme
from freefall.win32_utils import make_window_clickthrough, set_window_capture_excluded

_LABEL_SECONDS = 1.6


@dataclass(slots=True)
class Mark:
    """A box, circle or arrow left on screen until the person clears it."""

    rect: QRectF  # local to its display
    text: str
    shape: str
    born: float = field(default_factory=time.perf_counter)


@dataclass(slots=True)
class _Target:
    rect: QRectF
    label: str
    role: str  # "target" or "confirm"
    born: float = field(default_factory=time.perf_counter)


def to_local(screen_px: tuple[float, float], origin: tuple[int, int], dpr: float) -> QPointF:
    """Physical screen pixels to logical pixels inside one display's window."""
    return QPointF((screen_px[0] - origin[0]) / dpr, (screen_px[1] - origin[1]) / dpr)


class _CloseMark(QPushButton):
    """The small X on a drawing. The only part of the overlay that takes clicks."""

    def __init__(self, colors: theme.Palette, on_close) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Remove this drawing")
        self.setAccessibleName("Remove this drawing")
        self._c = colors
        self.clicked.connect(on_close)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(self._c.line), 1))
        p.setBrush(QColor(self._c.hover if self.underMouse() else self._c.surface))
        p.drawEllipse(QRectF(1.5, 1.5, 21, 21))
        theme.paint_icon(p, "close", QRectF(6, 6, 12, 12), self._c.text)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        set_window_capture_excluded(int(self.winId()), True)


class _DisplayOverlay(QWidget):
    def __init__(self, cfg: UIConfig, screen) -> None:
        super().__init__()
        self._cfg = cfg
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.dpr = screen.devicePixelRatio()
        geo = screen.geometry()
        self.origin = (geo.x(), geo.y())  # Qt keeps each display's native origin on Windows
        self.setScreen(screen)
        self.setGeometry(geo)
        self.colors = theme.palette()
        self.cursor: QPointF | None = None
        self.cursor_label = ""
        self.target: _Target | None = None
        self.marks: list[Mark] = []

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        hwnd = int(self.winId())
        make_window_clickthrough(hwnd)
        if self._cfg.exclude_from_capture:
            set_window_capture_excluded(hwnd, True)

    def contains_px(self, x: float, y: float) -> bool:
        w, h = self.width() * self.dpr, self.height() * self.dpr
        return 0 <= x - self.origin[0] < w and 0 <= y - self.origin[1] < h

    def local(self, x: float, y: float) -> QPointF:
        return to_local((x, y), self.origin, self.dpr)

    # ---------- painting

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.perf_counter()
        if self.target is not None:
            self._paint_target(p, self.target, now)
        for m in self.marks:
            self._paint_mark(p, m, now)
        if self.cursor is not None:
            self._paint_cursor(p, self.cursor)

    def _paint_tag(self, p: QPainter, text: str, at: QPointF, fill: str, ink: str, wrap: float = 280) -> QRectF:
        f = theme.font(13)
        fm = QFontMetricsF(f)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap)
        box = fm.boundingRect(QRectF(0, 0, wrap, 400), flags, text)
        w, h = math.ceil(box.width()) + 20, math.ceil(box.height()) + 10
        x = max(8.0, min(self.width() - w - 8.0, at.x()))
        y = max(8.0, min(self.height() - h - 8.0, at.y()))
        r = QRectF(x, y, w, h)
        p.setPen(QPen(QColor(self.colors.line), 1))
        p.setBrush(QColor(fill))
        p.drawRoundedRect(r, 8, 8)
        p.setFont(f)
        p.setPen(QColor(ink))
        p.drawText(r.adjusted(10, 5, -8, -5), flags, text)
        return r

    def _outline(self, p: QPainter, color: str, width: float, draw) -> None:
        """Stroke twice, so the shape reads on both light and dark pages."""
        p.setBrush(Qt.BrushStyle.NoBrush)
        for c, w in (("#66000000", width + 2.5), (color, width)):
            pen = QPen(QColor(c), w)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            draw()

    def _paint_target(self, p: QPainter, t: _Target, now: float) -> None:
        held = t.role == "confirm"
        life = 1.0 if held else max(0.0, 1.0 - (now - t.born) / 0.7)
        p.save()
        p.setOpacity(min(1.0, life * 2))
        color = self.colors.warn if held else self.colors.accent
        r = t.rect.adjusted(-4, -4, 4, 4)
        self._outline(p, color, 2, lambda: p.drawRoundedRect(r, 6, 6))
        if held and t.label:
            self._paint_tag(p, t.label, QPointF(r.left(), r.bottom() + 6), self.colors.surface, self.colors.text)
        p.restore()

    def _paint_mark(self, p: QPainter, m: Mark, now: float) -> None:
        # The stroke draws itself once, the way a hand would, then stays still.
        t = min(1.0, (now - m.born) / 0.38)
        t = 1 - (1 - t) ** 3
        r = m.rect.adjusted(-6, -6, 6, 6)
        path = QPainterPath()
        if m.shape == "circle":
            path.arcMoveTo(r.adjusted(-4, -4, 4, 4), 100)
            path.arcTo(r.adjusted(-4, -4, 4, 4), 100, -360 * t)
        elif m.shape == "arrow":
            tip = QPointF(r.left() - 4, r.center().y())
            sign = 1
            if tip.x() < 96:
                tip, sign = QPointF(r.right() + 4, r.center().y()), -1
            tail = tip + QPointF(-64 * sign, 36)
            path.moveTo(tail)
            end = tail + (tip - tail) * t
            path.lineTo(end)
            if t >= 1:
                back = math.atan2(tail.y() - tip.y(), tail.x() - tip.x())
                for turn in (-0.5, 0.5):
                    path.moveTo(tip)
                    path.lineTo(tip + QPointF(math.cos(back + turn), math.sin(back + turn)) * 14)
        else:
            path.addRoundedRect(r, 8, 8)
            p.setOpacity(t)
        self._outline(p, self.colors.accent, 2.5, lambda: p.drawPath(path))
        p.setOpacity(1.0)
        if m.text:
            below = r.bottom() + 14
            y = below if below + 40 < self.height() else r.top() - 44
            x = r.left() - 68 if m.shape == "arrow" else r.left()
            self._paint_tag(p, m.text, QPointF(x, y + (10 if m.shape == "arrow" else 0)), self.colors.surface, self.colors.text)

    def _paint_cursor(self, p: QPainter, at: QPointF) -> None:
        """Freefall's own pointer, so you can always tell its moves from yours."""
        path = QPainterPath(QPointF(0, 0))
        for x, y in ((0.0, 20.0), (5.6, 15.2), (14.2, 14.2)):
            path.lineTo(x, y)
        path.closeSubpath()
        p.save()
        p.translate(at)
        pen = QPen(QColor("#ffffff"), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QColor(self.colors.accent))
        p.drawPath(path)
        p.restore()
        if self.cursor_label:
            self._paint_tag(
                p, self.cursor_label, at + QPointF(18, 18), self.colors.accent, self.colors.accent_ink, wrap=220
            )

    def cursor_area(self) -> QRect:
        if self.cursor is None:
            return QRect()
        # Labels flip back inside near an edge, so cover both sides.
        return QRectF(self.cursor.x() - 260, self.cursor.y() - 100, 520, 220).toAlignedRect()


class VisualOverlay:
    """Routes screen-pixel drawing requests to the display they belong to."""

    def __init__(self, cfg: UIConfig) -> None:
        self._cfg = cfg
        self._state = "idle"
        self._label_until = 0.0
        self._closers: list[tuple[_CloseMark, _DisplayOverlay, Mark]] = []
        self._shown = False
        self.displays: list[_DisplayOverlay] = []
        self._timer = QTimer()
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        app = QGuiApplication.instance()
        app.screenAdded.connect(lambda _s: self._rebuild())
        app.screenRemoved.connect(lambda _s: self._rebuild())
        app.styleHints().colorSchemeChanged.connect(lambda _s: self._rebuild())
        for s in app.screens():
            s.geometryChanged.connect(lambda _g: self._rebuild())
        self._rebuild()

    def _rebuild(self) -> None:
        self.clear_annotations()
        for d in self.displays:
            d.hide()
            d.deleteLater()
        self.displays = [_DisplayOverlay(self._cfg, s) for s in QGuiApplication.screens()]
        if self._shown:
            self.show()

    def show(self) -> None:
        self._shown = True
        for d in self.displays:
            d.show()

    def _display_at(self, x: float, y: float) -> _DisplayOverlay | None:
        return next((d for d in self.displays if d.contains_px(x, y)), None)

    # ---------- requests from the agent

    def set_state(self, state: str) -> None:
        self._state = state
        if state != "confirm":
            for d in self.displays:
                if d.target is not None and d.target.role == "confirm":
                    d.target = None
                    d.update()
        if state == "acting":
            self._timer.start()
        elif state != "confirm":
            self._hide_cursor()

    def add_reticle(self, x: int, y: int, label: str) -> None:
        """Freefall is about to act at this point. Name the control beside its cursor."""
        for d in self.displays:
            d.cursor_label = label[:48] if self._cfg.show_reticles and label not in ("click", "drag", "drop") else ""
        self._label_until = time.perf_counter() + _LABEL_SECONDS
        self._timer.start()

    def add_highlight(self, l: int, t: int, r: int, b: int, label: str = "", role: str = "target") -> None:
        d = self._display_at((l + r) / 2, (t + b) / 2)
        if d is None or not self._cfg.show_reticles:
            return
        for other in self.displays:
            if other.target is not None:
                other.target = None
                other.update()
        d.target = _Target(QRectF(d.local(l, t), d.local(r, b)), label, role)
        d.update()
        self._timer.start()

    def add_annotation(self, x: int, y: int, w: int, h: int, text: str, shape: str = "box") -> None:
        d = self._display_at(x + w / 2, y + h / 2)
        if d is None:
            return
        mark = Mark(
            QRectF(d.local(x, y), d.local(x + w, y + h)), text[:160],
            shape if shape in ("box", "circle", "arrow") else "box",
        )
        d.marks.append(mark)
        closer = _CloseMark(d.colors, lambda: self._remove(mark))
        spot = mark.rect.topLeft() - QPointF(26, 26)
        closer.move(
            d.x() + round(max(4.0, min(d.width() - 28.0, spot.x()))),
            d.y() + round(max(4.0, min(d.height() - 28.0, spot.y()))),
        )
        if self._shown:
            closer.show()
        self._closers.append((closer, d, mark))
        d.update()
        self._timer.start()

    def _remove(self, mark: Mark) -> None:
        for item in list(self._closers):
            closer, d, m = item
            if m is mark:
                self._closers.remove(item)
                closer.hide()
                closer.deleteLater()
                d.marks.remove(m)
                d.update()

    def clear_annotations(self) -> None:
        for _closer, _d, mark in list(self._closers):
            self._remove(mark)

    # ---------- animation, only while something moves

    def _hide_cursor(self) -> None:
        for d in self.displays:
            if d.cursor is not None:
                d.cursor = None
                d.cursor_label = ""
                d.update()

    def _tick(self) -> None:
        now = time.perf_counter()
        busy = False
        if self._state == "acting":
            busy = True
            pos = QPointF(QCursor.pos())
            for d in self.displays:
                here = pos - QPointF(d.pos()) if d.geometry().contains(pos.toPoint()) else None
                label = d.cursor_label if now < self._label_until else ""
                if here != d.cursor or label != d.cursor_label:
                    old = d.cursor_area()
                    d.cursor, d.cursor_label = here, label
                    d.update(old.united(d.cursor_area()))
        for d in self.displays:
            if d.target is not None and d.target.role == "target":
                busy = True
                if now - d.target.born > 0.7:
                    d.target = None
                    d.update()
                else:
                    d.update(d.target.rect.toAlignedRect().adjusted(-10, -10, 10, 10))
            for m in d.marks:
                if now - m.born < 0.45:
                    busy = True
                    d.update(m.rect.toAlignedRect().adjusted(-90, -90, 330, 130))
        if not busy:
            self._timer.stop()
