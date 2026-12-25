"""The Freefall bar: one field you type or talk into, which opens only as far as it needs to.

At rest it is a single row at the top of the screen. While working it adds one line saying what it
is doing. Approvals, questions and results use the same place, so there is one spot to look.
"""

from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from freefall.agent.talk import plain_step
from freefall.agent.safety import RiskAssessment
from freefall.config import FreefallConfig
from freefall.ui import theme
from freefall.win32_utils import (
    floating_window_at,
    focus_window_by_hwnd,
    get_foreground_window_info,
    set_window_capture_excluded,
)

WIDTH = 480
MARGIN = 24  # room around the bar for its shadow
RADIUS = 22
EDGE = 12  # gap to the top of the screen

_APPROVE = {
    "financial": "Allow payment",
    "outgoing": "Send",
    "destructive": "Delete",
    "credentials": "Allow typing",
    "shell": "Run",
}


class LevelBars(QWidget):
    """Five bars that follow the microphone. Still when you are not talking."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(26, 16)
        self._levels = [0.0] * 5
        self.color = "#ffffff"

    def push(self, bands: list[float], talking: bool) -> None:
        n = max(1, len(bands) // 5)
        fresh = [max(bands[i * n:(i + 1) * n] or [0.0]) if talking else 0.0 for i in range(5)]
        levels = [max(new, old * 0.72) for new, old in zip(fresh, self._levels)]
        levels = [v if v > 0.04 else 0.0 for v in levels]
        if levels != self._levels:
            self._levels = levels
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        for i, v in enumerate(self._levels):
            h = 3 + 13 * min(1.0, v)
            p.drawRoundedRect(QRectF(2 + i * 5, 8 - h / 2, 2.5, h), 1.25, 1.25)


class StepList(QWidget):
    """What has been done so far, newest last."""

    ROW = 26

    def __init__(self) -> None:
        super().__init__()
        self.items: list[dict] = []
        self.colors = theme.palette()

    def set_items(self, items: list[dict]) -> None:
        self.items = items[-6:]
        self.setFixedHeight(self.ROW * len(self.items))
        self.setAccessibleName("; ".join(str(i.get("title", "")) for i in self.items))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = theme.font(13)
        p.setFont(f)
        fm = QFontMetrics(f)
        c = self.colors
        for i, item in enumerate(self.items):
            y = i * self.ROW
            ok = item.get("state") != "warn"
            theme.paint_icon(p, "check" if ok else "alert", QRectF(0, y + 6, 14, 14), c.muted if ok else c.warn)
            when = str(item.get("elapsed", ""))
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(0, y, self.width(), self.ROW), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), when)
            room = self.width() - 24 - fm.horizontalAdvance(when) - 12
            p.setPen(QColor(c.secondary))
            p.drawText(
                QRectF(24, y, room, self.ROW), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                fm.elidedText(str(item.get("title", "")), Qt.TextElideMode.ElideRight, int(room)),
            )


class CommandHUD(QWidget):
    def __init__(
        self,
        cfg: FreefallConfig,
        on_submit: Callable[[str], None],
        on_stop: Callable[[], None],
        on_confirm: Callable[[bool], None],
        on_resume: Callable[[], None],
        on_mic: Callable[[], None],
        on_menu: Callable[[QPointF], None],
        memory=None,
        voice_available: bool = True,
        last_touched: Callable[[], float] = lambda: 0.0,
    ) -> None:
        super().__init__()
        self._cfg = cfg
        self._on_submit = on_submit
        self._on_stop = on_stop
        self._on_confirm = on_confirm
        self._on_resume = on_resume
        self._on_menu = on_menu
        self._memory = memory
        self._voice_available = voice_available
        self._last_touched = last_touched
        self._asking = False
        self._sent_at = 0.0

        self._state = "idle"
        self._listening = False
        self._ready = False
        self._show_steps = False
        self._confirm_open = False
        self._confirm_deadline = 0.0
        self._drag_from: QPointF | None = None
        self._last_external_hwnd = 0
        self._history: list[str] = memory.get_command_history() if memory else []
        self._hist_idx = len(self._history)

        self.setWindowTitle("Freefall")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFont(theme.font(14))

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, EDGE, MARGIN, MARGIN + 4)
        root.setSpacing(0)
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        # Row: mark, field, level bars, mic, send/stop, hide
        top = QWidget()
        top.setFixedWidth(WIDTH)
        row = QHBoxLayout(top)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(4)
        self._mark = self._tool("mark", "Menu", lambda: on_menu(self._mark.mapToGlobal(self._mark.rect().bottomLeft())))
        self._input = QLineEdit(objectName="field")
        self._input.setFont(theme.font(15))
        self._input.setMaxLength(4000)
        self._input.setAccessibleName("Ask Freefall")
        self._input.returnPressed.connect(self._submit)
        self._input.textChanged.connect(lambda _t: self._sync())
        self._input.installEventFilter(self)
        self._bars = LevelBars()
        self._mic = self._tool("mic", "", on_mic)
        self._go = QPushButton(objectName="go")
        self._go.setFixedSize(32, 32)
        self._go.setIconSize(theme.ICON_SIZE)
        self._go.clicked.connect(self._go_clicked)
        self._hide = self._tool("close", "Hide (Alt+Space brings it back)", self.hide)
        for w in (self._mark, self._input, self._bars, self._mic, self._go, self._hide):
            row.addWidget(w, 1 if w is self._input else 0)
        root.addWidget(top)

        # One line: what is happening, or how it went
        self._line = QWidget()
        line = QHBoxLayout(self._line)
        line.setContentsMargins(18, 0, 12, 10)
        line.setSpacing(8)
        self._text = QLabel(objectName="status")
        self._text.setFont(theme.font(13))
        self._text.setWordWrap(True)
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._continue = QPushButton("Continue", objectName="quiet")
        self._continue.clicked.connect(self._resume)
        self._fix = QPushButton(objectName="quiet")
        self._fix.clicked.connect(lambda: (self._clear_notice(), self._fix_do()))
        self._fix_do: Callable[[], None] = lambda: None
        self._more = self._tool("down", "Show steps", self._toggle_steps)
        self._more.setFixedSize(24, 24)
        line.addWidget(self._text, 1)
        line.addWidget(self._continue)
        line.addWidget(self._fix)
        line.addWidget(self._more)
        root.addWidget(self._line)

        # What Freefall says to you. Bigger than status text, and you can select and copy it.
        self._reply = QLabel(objectName="reply")
        self._reply.setFont(theme.font(15))
        self._reply.setWordWrap(True)
        self._reply.setTextFormat(Qt.TextFormat.PlainText)
        self._reply.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._reply.setCursor(Qt.CursorShape.IBeamCursor)
        self._reply.setContentsMargins(18, 0, 18, 14)
        root.addWidget(self._reply)

        self._steps_box = QWidget()
        steps = QVBoxLayout(self._steps_box)
        steps.setContentsMargins(18, 0, 18, 12)
        self._steps = StepList()
        steps.addWidget(self._steps)
        root.addWidget(self._steps_box)

        # Approval
        self._confirm = QFrame(objectName="confirm")
        grid = QGridLayout(self._confirm)
        grid.setContentsMargins(18, 14, 14, 14)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self._confirm_title = QLabel(objectName="confirmTitle")
        self._confirm_title.setFont(theme.font(15, medium=True))
        self._confirm_title.setWordWrap(True)
        self._confirm_title.setTextFormat(Qt.TextFormat.PlainText)
        self._confirm_what = QLabel(objectName="status")
        self._confirm_what.setFont(theme.font(13))
        self._confirm_what.setWordWrap(True)
        self._confirm_what.setTextFormat(Qt.TextFormat.PlainText)
        self._confirm_hint = QLabel(objectName="hint")
        self._confirm_hint.setFont(theme.font(12))
        self._cancel = QPushButton("Cancel", objectName="quiet")
        self._approve = QPushButton("Allow", objectName="primary")
        self._cancel.clicked.connect(lambda: self._answer(False))
        self._approve.clicked.connect(lambda: self._answer(True))
        grid.addWidget(self._confirm_title, 0, 0, 1, 3)
        grid.addWidget(self._confirm_what, 1, 0, 1, 3)
        grid.setRowMinimumHeight(2, 8)
        grid.addWidget(self._confirm_hint, 3, 0)
        grid.setColumnStretch(0, 1)
        grid.addWidget(self._cancel, 3, 1)
        grid.addWidget(self._approve, 3, 2)
        root.addWidget(self._confirm)

        for w in (self._line, self._reply, self._steps_box, self._confirm):
            w.setFixedWidth(WIDTH)

        # Watches which app you were in, so typing here never steals the task's target window.
        self._watch = QTimer(self)
        self._watch.setInterval(300)
        self._watch.timeout.connect(self._note_foreground)
        self._fold = QTimer(self)
        self._fold.setSingleShot(True)
        self._fold.timeout.connect(self._fold_result)

        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _s: self._restyle())
        self._input.setFocus()
        self._restyle()
        self._say("Starting the model")
        self._place()

    # ---------- look

    def _tool(self, icon: str, tip: str, clicked) -> QToolButton:
        b = QToolButton(objectName="tool")
        b.setProperty("icon_name", icon)
        b.setFixedSize(32, 32)
        b.setIconSize(theme.ICON_SIZE)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setCursor(Qt.CursorShape.ArrowCursor)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.clicked.connect(lambda _checked=False: clicked())
        return b

    def _restyle(self) -> None:
        c = self._c = theme.palette()
        self.setStyleSheet(f"""
            QLabel {{ background: transparent; color: {c.text}; }}
            #status {{ color: {c.secondary}; }}
            #reply {{ color: {c.text}; selection-background-color: {c.accent}; selection-color: {c.accent_ink}; }}
            #hint {{ color: {c.muted}; }}
            #field {{ background: transparent; border: none; color: {c.text}; padding: 0 4px; min-height: 32px;
                selection-background-color: {c.accent}; selection-color: {c.accent_ink}; }}
            #tool {{ background: transparent; border: 1px solid transparent; border-radius: 16px; }}
            #tool:hover {{ background: {c.raised}; }}
            #tool:pressed {{ background: {c.hover}; }}
            #tool:focus {{ border-color: {c.accent}; }}
            #go, #primary {{ background: {c.strong}; color: {c.strong_ink}; border: 2px solid {c.strong}; }}
            #go {{ border-radius: 16px; }}
            #go:focus, #primary:focus {{ border-color: {c.accent}; }}
            #primary {{ border-radius: 8px; padding: 0 14px; min-height: 28px; }}
            #primary:disabled {{ background: {c.hover}; border-color: {c.hover}; color: {c.muted}; }}
            #quiet {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.line}; border-radius: 8px;
                padding: 0 14px; min-height: 30px; }}
            #quiet:hover {{ background: {c.hover}; }}
            #quiet:focus {{ border-color: {c.accent}; }}
            #confirm {{ background: transparent; border: none; border-top: 1px solid {c.line}; }}
            QToolTip {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.line}; padding: 4px; }}
        """)
        pal = self._input.palette()
        pal.setColor(pal.ColorRole.PlaceholderText, QColor(c.muted))
        self._input.setPalette(pal)
        self._steps.colors = c
        self._bars.color = c.accent
        for b in (self._hide, self._more):
            b.setIcon(theme.icon(b.property("icon_name"), c.muted))
        self._sync()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(MARGIN, EDGE, -MARGIN, -(MARGIN + 4))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(10, 0, -1):  # soft neutral shadow
            p.setBrush(QColor(0, 0, 0, 5))
            p.drawRoundedRect(r.adjusted(-i, -i * 0.3, i, i + 3), RADIUS + i, RADIUS + i)
        p.setBrush(QColor(self._c.surface))
        p.setPen(QPen(QColor(self._c.line), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)

    def _sync(self) -> None:
        """Bring every control in line with the current state."""
        c = self._c
        busy = self._state in ("acting", "paused", "confirm")
        typed = bool(self._input.text().strip())
        mark = {"acting": c.accent, "listening": c.accent, "paused": c.warn, "confirm": c.warn}.get(
            "listening" if self._listening and not busy else self._state, c.secondary
        )
        self._mark.setIcon(theme.icon("mark", mark))
        self._mic.setIcon(theme.icon("mic", c.accent if self._listening else c.secondary))
        self._mic.setEnabled(self._voice_available)
        tip = "Voice is off"
        if self._voice_available:
            tip = "Stop listening" if self._listening else "Start listening (or hold Ctrl+Space)"
        self._mic.setToolTip(tip)
        self._mic.setAccessibleName(tip)
        self._bars.setVisible(self._listening)
        self._go.setVisible(busy or typed)
        steer = busy and typed
        self._go.setIcon(theme.icon("send" if typed else "stop", c.strong_ink))
        go_tip = "Update the task" if steer else "Send" if typed else "Stop (Esc twice)"
        self._go.setToolTip(go_tip)
        self._go.setAccessibleName(go_tip)
        self._input.setPlaceholderText(
            "Your answer" if self._asking and not busy else "Listening" if self._listening and not busy else "Change or add something" if busy
            else "Ask Freefall" if self._history else 'Try "what can you do?"'
        )
        self._continue.setVisible(self._state == "paused")
        self._fix.setVisible(bool(self._fix.text()) and self._state == "idle")
        self._more.setVisible(bool(self._steps.items) and not self._confirm_open)
        self._more.setIcon(theme.icon("up" if self._show_steps else "down", c.muted))
        self._more.setToolTip("Hide steps" if self._show_steps else "Show steps")
        self._more.setAccessibleName(self._more.toolTip())
        talking = bool(self._reply.text())
        self._line.setVisible(bool(self._text.text()) and not self._confirm_open and not (talking and not busy))
        self._reply.setVisible(talking)
        self._steps_box.setVisible(self._show_steps and bool(self._steps.items) and not self._confirm_open)
        self._confirm.setVisible(self._confirm_open)
        self.adjustSize()

    def _say(self, text: str, tone: str = "") -> None:
        self._fold.stop()
        self._fix.setText("")
        text = " ".join(text.split())
        self._text.setText(text[:220] + ("…" if len(text) > 220 else ""))
        self._text.setStyleSheet(f"color: {getattr(self._c, tone)};" if tone else "")
        self._sync()

    def show_reply(self, text: str, asking: bool = False) -> None:
        """Freefall is talking: answer on screen, long enough to read. A question stays until answered."""
        text = " ".join(text.split())
        if not text:
            return
        self._asking = asking
        self._reply.setText(text[:900] + ("…" if len(text) > 900 else ""))
        self._reply.setAccessibleName(text)
        if not self.isVisible():
            self.show()
        self._fold.stop()
        self._sync()
        if self._state == "idle":
            self._after_reply(text)

    def _after_reply(self, text: str) -> None:
        if not self._asking:
            self._fold.start(max(12000, 380 * len(text.split())))
        # In a typed conversation, put the caret back so you can just keep typing. Skip it if you have
        # clicked or typed anywhere else since, because then you have moved on.
        if self._sent_at and time.perf_counter() - self._sent_at < 6 and self._last_touched() <= self._sent_at:
            self._sent_at = 0.0
            self.raise_()
            focus_window_by_hwnd(int(self.winId()))
            self.activateWindow()
            self._input.setFocus()

    def _clear_reply(self) -> None:
        self._asking = False
        self._reply.setText("")

    def _fold_result(self) -> None:
        if self._state == "idle" and (self._reply.hasSelectedText() or self._input.text()):
            self._fold.start(4000)
        elif self._state == "idle" and not self.underMouse():
            self._clear_reply()
            self._show_steps = False
            self._steps.set_items([])
            self._say("" if self._ready else "Starting the model")
        elif self._state == "idle":
            self._fold.start(2000)

    # ---------- place

    def _place(self) -> None:
        dock = self._memory.get_setting("dock", "center") if self._memory else "center"
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self._dock_to(area, dock)
        for drop in (76, 112):
            if not self._covered(screen):
                return
            self.move(self.x(), area.top() + drop)

    def _covered(self, screen) -> bool:
        """Another always-on-top bar, such as Skydive, already sits here and would catch the clicks."""
        dpr, origin = screen.devicePixelRatio(), screen.geometry().topLeft()
        y = self.y() + EDGE + 20
        return any(
            floating_window_at(origin.x() + (x - origin.x()) * dpr, origin.y() + (y - origin.y()) * dpr)
            for x in (self.x() + MARGIN + 30, self.x() + self.width() // 2, self.x() + self.width() - MARGIN - 30)
        )

    def _dock_to(self, area, dock: str) -> None:
        x = {
            "left": area.left() + EDGE - MARGIN,
            "right": area.right() - EDGE + MARGIN - self.width(),
        }.get(dock, area.center().x() - self.width() // 2)
        self.move(x, area.top())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition() - QPointF(self.pos())
        elif event.button() == Qt.MouseButton.RightButton:
            self._on_menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_from is not None:
            self.move((event.globalPosition() - self._drag_from).toPoint())

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        """Let go anywhere and the bar settles at the nearest top spot: left, centre or right."""
        if self._drag_from is None:
            return
        self._drag_from = None
        mid = self.frameGeometry().center()
        screen = QGuiApplication.screenAt(mid) or self.screen()
        area = screen.availableGeometry()
        third = (mid.x() - area.left()) / max(1, area.width())
        dock = "left" if third < 0.33 else "right" if third > 0.67 else "center"
        self._dock_to(area, dock)
        if self._memory:
            self._memory.set_setting("dock", dock)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._watch.start()
        if self._cfg.ui.exclude_from_capture:
            set_window_capture_excluded(int(self.winId()), True)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._watch.stop()

    def _note_foreground(self) -> None:
        if self._confirm_open and self._confirm_deadline:
            left = self._confirm_deadline - time.monotonic()
            self._confirm_hint.setText(f"Cancels in {max(0, round(left))} s")
        if self.isActiveWindow():
            return
        info = get_foreground_window_info()
        if info and info.hwnd != int(self.winId()) and "freefall" not in info.title.lower():
            self._last_external_hwnd = info.hwnd

    def _return_focus(self) -> None:
        if self._last_external_hwnd and self.isActiveWindow():
            focus_window_by_hwnd(self._last_external_hwnd)

    # ---------- keyboard

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._input and event.type() == QEvent.Type.KeyPress and self._history:
            step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(event.key())
            if step:
                self._hist_idx = max(0, min(len(self._history), self._hist_idx + step))
                self._input.setText(self._history[self._hist_idx] if self._hist_idx < len(self._history) else "")
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self._confirm_open:
                self._answer(False)
            elif self._input.text():
                self._input.clear()
            elif self._state == "idle":
                self._return_focus()
                self.hide()
            return
        super().keyPressEvent(event)

    def _go_clicked(self) -> None:
        if self._input.text().strip():
            self._submit()
        else:
            self._on_stop()

    def _submit(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.clear()
        self._sent_at = time.perf_counter()
        if not self._history or self._history[-1] != text:
            self._history = (self._history + [text])[-50:]
        self._hist_idx = len(self._history)
        if self._memory:
            self._memory.push_command(text)
        # Give the app you were in its focus back before Freefall reads the screen.
        self._return_focus()
        QTimer.singleShot(45, lambda: self._on_submit(text))

    def _resume(self) -> None:
        self._return_focus()
        QTimer.singleShot(45, self._on_resume)

    def _answer(self, approved: bool) -> None:
        if not self._confirm_open:
            return
        self._confirm_open = False
        self._sync()
        self._return_focus()
        self._on_confirm(approved)

    def _toggle_steps(self) -> None:
        self._show_steps = not self._show_steps
        if self._state == "idle":
            self._fold.start(6000)
        self._sync()

    def toggle_summon(self) -> None:
        """Alt+Space: open and focus. Press it again to put the bar away, unless a task is running."""
        if self.isVisible() and self.isActiveWindow() and self._state == "idle":
            self._return_focus()
            self.hide()
            return
        self._note_foreground()
        if not self.isVisible():
            self._place()
            self.show()
        self.raise_()
        focus_window_by_hwnd(int(self.winId()))
        self.activateWindow()
        self._input.setFocus()

    # ---------- updates from the agent

    def set_state(self, state: str, detail: str) -> None:
        was = self._state
        self._state = {"override": "idle", "loading": "idle"}.get(state, state)
        if state != "confirm":
            if self._confirm_open:
                self._clear_reply()  # it was about the approval, which has now been answered
            self._confirm_open = False
        if state == "acting":
            if was == "idle":
                self._clear_reply()
                self._steps.set_items([])
                self._show_steps = False
            if not self.isVisible():
                self.show()  # Stop must be on screen whenever Freefall is working
            self._say(detail)
        elif state == "paused":
            self._say(detail, "warn")
        elif state == "loading":  # switching models: nothing to stop, so no stop button
            self._ready = False
            self._say(detail)
        elif state == "idle":
            self._say(detail)
            if detail:
                self._fold.start(7000)
        else:
            self._sync()

    def set_listening(self, active: bool) -> None:
        self._listening = active
        if active and not self.isVisible():
            self.show()
        if not active:
            self._bars.push([0.0] * 5, False)
        self._sync()

    def show_transcript(self, text: str) -> None:
        self._say(text, "text")

    def push_levels(self, bands: list[float], talking: bool) -> None:
        if self._listening:
            self._bars.push(bands, talking)

    def model_ready(self) -> None:
        if not self._ready:
            self._ready = True
            if self._state == "idle":
                self._say("")

    def update_mission(self, payload: dict) -> None:
        items = [i for i in payload.get("items", []) if i.get("title")]
        self._steps.set_items(items)
        if payload.get("status") == "running":
            if self._state == "acting":
                self._say(str(payload.get("detail", "")))
            return
        evidence = payload.get("evidence") or []
        detail = str(payload.get("detail", ""))
        outcome = payload.get("outcome", "")
        if outcome in ("answered", "needs_clarification"):
            self._text.setText("")
            self._steps.set_items(items if outcome == "answered" and len(items) > 1 else [])
            self.show_reply(detail, asking=outcome == "needs_clarification")
            return
        self._clear_reply()
        if outcome == "verified" and evidence:
            said = "".join(ch for ch in detail.lower() if ch.isalnum())
            fresh = [e for e in evidence[:2] if "".join(ch for ch in e.lower() if ch.isalnum()) not in said]
            self._say(". ".join([detail.rstrip("."), *fresh]))
        elif outcome in ("failed", "blocked", "step_limit"):
            self._say(detail, "warn")
        else:
            self._say(detail)
        # Questions and problems stay until you deal with them.
        if outcome in ("verified", "input_sent", "interrupted", "denied"):
            self._fold.start(7000)

    def notice(self, text: str, fix: str = "", do: Callable[[], None] | None = None) -> None:
        """Something needs the person. `fix` is the label of a button that sorts it out."""
        if self._state != "idle":
            return
        self._clear_reply()
        self._say(text, "warn")
        if fix and do:
            self._fix.setText(fix)
            self._fix_do = do
            self._sync()
        else:
            self._fold.start(9000)
        if not self.isVisible():
            self.show()

    def _clear_notice(self) -> None:
        self._say("")

    def model_starting(self) -> None:
        self._ready = False
        self._say("Starting the model")

    def fill(self, text: str) -> None:
        """Put words in the field for the person to send or change."""
        self._input.setText(text)

    def show_confirm(self, risk: RiskAssessment) -> None:
        self._state = "confirm"
        self._confirm_open = True
        self._confirm_title.setText(risk.reason)
        self._confirm_what.setText(plain_step(risk.action_summary))
        self._approve.setText(_APPROVE.get(risk.category, "Allow"))
        limit = self._cfg.safety.confirm_timeout_seconds
        self._confirm_deadline = time.monotonic() + limit if limit > 0 else 0.0
        self._confirm_hint.setText(f"Cancels in {limit} s" if limit > 0 else "Freefall is waiting for you")
        # A click already on its way must not approve something you have not read.
        self._approve.setEnabled(False)
        QTimer.singleShot(500, lambda: self._approve.setEnabled(True))
        self._sync()
        self.show()  # shown without taking focus, so a stray Enter cannot approve
        self.raise_()
