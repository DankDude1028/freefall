"""The one place for Freefall's settings. Opens from the taskbar icon or the mark in the bar."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from freefall.ui import theme
from freefall.win32_utils import set_window_capture_excluded

SPEEDS = (
    ("careful", "Careful", "Slower moves you can follow"),
    ("fast", "Balanced", "Quick, with visible movement"),
    ("turbo", "Fast", "No pointer travel"),
)


class Switch(QAbstractButton):
    def __init__(self, on: bool, colors: theme.Palette, name: str) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._c = colors

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 24)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, on = self._c, self.isChecked()
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        if self.hasFocus():
            p.setPen(QColor(c.accent))
            p.drawRoundedRect(QRectF(0.5, 0.5, 39, 23), 11.5, 11.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.accent if on else c.muted))
        p.drawRoundedRect(QRectF(2, 2, 36, 20), 10, 10)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(20 if on else 4, 4, 16, 16))


def model_title(name: str) -> str:
    """'gemma-4-E4B-it-Q4_0' reads as 'Gemma 4 E4B'."""
    words = []
    for w in name.replace("_", "-").split("-"):
        if w.lower() in ("it", "instruct", "gguf", "ud") or (w[:1] in "Qq" and w[1:2].isdigit() and len(w) <= 3):
            break
        words.append(w if any(ch.isdigit() for ch in w) or w.isupper() else w.capitalize())
    return " ".join(words) or name


class SettingsWindow(QWidget):
    def __init__(
        self,
        *,
        speed: str,
        spoken_replies: bool,
        sounds: bool,
        always_listen: bool,
        voice_available: bool,
        plan_ahead: bool,
        instructions: str,
        web_lookup: bool,
        opens_at_sign_in: bool = False,
        on_speed: Callable[[str], None],
        on_spoken_replies: Callable[[bool], None],
        on_sounds: Callable[[bool], None],
        on_always_listen: Callable[[bool], None],
        on_plan_ahead: Callable[[bool], None],
        on_instructions: Callable[[str], None],
        on_model: Callable[[str], None],
        on_web_lookup: Callable[[bool], None],
        on_sign_in: Callable[[bool], bool] = lambda on: on,
        on_show_keys: Callable[[], None] = lambda: None,
    ) -> None:
        super().__init__()
        self._c = theme.palette()
        self._on_model = on_model
        self._models: list[dict] = []
        self._active = ""
        self.setWindowTitle("Freefall settings")
        self.setObjectName("settings")
        self.setFont(theme.font(14))
        self.resize(480, 720)
        self.setMinimumWidth(420)

        body = QWidget(objectName="body")
        col = QVBoxLayout(body)
        col.setContentsMargins(24, 20, 24, 24)
        col.setSpacing(8)

        # Speed
        col.addWidget(self._heading("Action speed"))
        seg = QFrame(objectName="segment")
        row = QHBoxLayout(seg)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(4)
        self.speed_group = QButtonGroup(self)
        self._speed_note = self._note("")
        for key, label, note in SPEEDS:
            b = QPushButton(label, objectName="segmentItem")
            b.setFont(theme.font(14))
            b.setCheckable(True)
            b.setChecked(key == speed)
            b.setProperty("speed", key)
            b.toggled.connect(lambda on, k=key, n=note: (self._speed_note.setText(n), on_speed(k)) if on else None)
            if key == speed:
                self._speed_note.setText(note)
            self.speed_group.addButton(b)
            row.addWidget(b, 1)
        col.addWidget(seg)
        col.addWidget(self._speed_note)

        # Voice
        col.addSpacing(16)
        col.addWidget(self._heading("Voice"))
        self.listen_switch = self._switch_row(
            col, "Keep listening", "Off: hold Ctrl+Space to talk", always_listen, on_always_listen
        )
        if not voice_available:
            self.listen_switch.setEnabled(False)
        self.speak_switch = self._switch_row(col, "Spoken replies", "", spoken_replies, on_spoken_replies)
        self.sound_switch = self._switch_row(col, "Sounds", "", sounds, on_sounds)

        # Web
        col.addSpacing(16)
        col.addWidget(self._heading("Web"))
        self.web_switch = self._switch_row(
            col, "Look things up", "Sends only the search words, never your screen", web_lookup, on_web_lookup
        )

        # Instructions
        col.addSpacing(16)
        col.addWidget(self._heading("Your instructions"))
        self.instructions = QPlainTextEdit(instructions)
        self.instructions.setPlaceholderText("Use Chrome for links. Save files to Downloads.")
        self.instructions.setAccessibleName("Your instructions")
        self.instructions.setFixedHeight(84)
        self.instructions.setTabChangesFocus(True)
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(500)
        self._save.timeout.connect(lambda: on_instructions(self.instructions.toPlainText().strip()))
        self.instructions.textChanged.connect(self._save.start)
        col.addWidget(self.instructions)
        col.addWidget(self._note("Freefall reads these with every request. Saved as you type."))

        # Model
        col.addSpacing(16)
        col.addWidget(self._heading("Model"))
        self._model_box = QVBoxLayout()
        self._model_box.setSpacing(4)
        col.addLayout(self._model_box)
        col.addWidget(self._note("Models run on this PC. Switching takes a few seconds."))
        self.plan_switch = self._switch_row(
            col, "Plan long tasks first", "Slower to start, steadier on long requests", plan_ahead, on_plan_ahead
        )

        # Opening
        col.addSpacing(16)
        col.addWidget(self._heading("Opening Freefall"))
        self._on_sign_in = on_sign_in
        self.sign_switch = self._switch_row(
            col, "Open when I sign in", "Waits out of sight until you press Alt+Space", opens_at_sign_in, self._sign_in
        )
        self.keys_button = QPushButton("Show me the keys", objectName="plain")
        self.keys_button.setFont(theme.font(14))
        self.keys_button.clicked.connect(on_show_keys)
        col.addWidget(self.keys_button, 0, Qt.AlignmentFlag.AlignLeft)

        # Safety, stated plainly
        col.addSpacing(16)
        col.addWidget(self._heading("Always asks first"))
        ask = self._note(
            "Paying, sending messages, deleting, typing passwords and running commands. "
            "Press Esc twice to stop at any time."
        )
        col.addWidget(ask)
        col.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scroll)
        self._restyle()

    def _sign_in(self, on: bool) -> None:
        now = self._on_sign_in(on)
        if now != on:  # Windows refused: show what is true
            self.sign_switch.blockSignals(True)
            self.sign_switch.setChecked(now)
            self.sign_switch.blockSignals(False)

    def _heading(self, text: str) -> QLabel:
        lab = QLabel(text, objectName="heading")
        lab.setFont(theme.font(14, medium=True))
        return lab

    def _note(self, text: str) -> QLabel:
        lab = QLabel(text, objectName="note")
        lab.setFont(theme.font(13))
        lab.setWordWrap(True)
        return lab

    def _switch_row(self, col: QVBoxLayout, title: str, note: str, on: bool, changed) -> Switch:
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 4)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(QLabel(title))
        if note:
            text.addWidget(self._note(note))
        sw = Switch(on, self._c, title)
        sw.toggled.connect(changed)
        row.addLayout(text, 1)
        row.addWidget(sw, 0, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(row)
        return sw

    def _restyle(self) -> None:
        c = self._c
        self.setStyleSheet(f"""
            #settings, #body, QScrollArea {{ background: {c.surface}; }}
            QLabel {{ color: {c.text}; background: transparent; }}
            QLabel#note {{ color: {c.secondary}; }}
            #segment {{ background: {c.raised}; border-radius: 10px; }}
            #segmentItem {{ color: {c.secondary}; background: transparent; border: 1px solid transparent;
                border-radius: 6px; min-height: 30px; }}
            #segmentItem:hover {{ color: {c.text}; }}
            #segmentItem:focus {{ border-color: {c.accent}; }}
            #segmentItem:checked {{ color: {c.text}; background: {c.surface if not c.dark else '#3a3b40'}; }}
            QPlainTextEdit {{ color: {c.text}; background: {c.raised}; border: 1px solid {c.line};
                border-radius: 8px; padding: 6px; selection-background-color: {c.accent}; }}
            QPlainTextEdit:focus {{ border-color: {c.accent}; }}
            #model {{ text-align: left; color: {c.text}; background: transparent; border: 1px solid transparent;
                border-radius: 8px; padding: 0 12px; min-height: 38px; }}
            #model:hover {{ background: {c.raised}; }}
            #model:focus {{ border-color: {c.accent}; }}
            #model:checked {{ background: {c.raised}; }}
            #model:disabled {{ color: {c.muted}; }}
            #plain {{ color: {c.text}; background: {c.raised}; border: 1px solid {c.line}; border-radius: 8px;
                padding: 0 14px; min-height: 30px; }}
            #plain:hover {{ background: {c.hover}; }}
            #plain:focus {{ border-color: {c.accent}; }}
            QScrollBar:vertical {{ background: transparent; width: 10px; }}
            QScrollBar::handle:vertical {{ background: {c.hover}; border-radius: 4px; min-height: 32px; margin: 1px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)

    def set_models(self, models: list[dict], active_id: str = "") -> None:
        self._models = models or self._models
        self._active = active_id or self._active
        while self._model_box.count():
            w = self._model_box.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        active = self._active.replace("\\", "/").split("/")[-1].lower().removesuffix(".gguf")
        titles = [model_title(m["name"]) for m in self._models]
        for m, title in zip(self._models, titles):
            if titles.count(title) > 1:
                title = m["name"]  # two builds of one model: show the full file name
            sees = "sees the screen" if m.get("has_vision") else "text only"
            b = QPushButton(f"{title}   ·   {m['size_gb']:.1f} GB, {sees}", objectName="model")
            b.setFont(theme.font(14))
            b.setCheckable(True)
            is_active = bool(active) and m["name"].lower() == active
            b.setChecked(is_active)
            # Every row has an icon, so the names line up whether or not one is ticked.
            b.setIcon(theme.icon("check" if is_active else "none", self._c.accent))
            b.clicked.connect(lambda _on, mid=m["id"], cur=is_active, btn=b: self._pick(mid, cur, btn))
            self._model_box.addWidget(b)
        if not self._models:
            name = self._active.replace("\\", "/").split("/")[-1]
            self._model_box.addWidget(self._note(name or "No models found on this PC yet"))

    def _pick(self, model_id: str, is_active: bool, button: QPushButton) -> None:
        button.setChecked(is_active)  # the tick moves when the model has really loaded
        if is_active:
            return
        button.setText(f"{button.text().split('   ·   ')[0]}   ·   Starting")
        for n in range(self._model_box.count()):
            w = self._model_box.itemAt(n).widget()
            if w is not None:
                w.setEnabled(False)  # one switch at a time
        self._on_model(model_id)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        theme.use_native_title_bar(int(self.winId()), self._c.dark)
        set_window_capture_excluded(int(self.winId()), True)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._save.isActive():
            self._save.stop()
            self._save.timeout.emit()
        super().closeEvent(event)
