"""First run: one window that gets Freefall ready, then shows the three keys worth knowing."""

from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from freefall import setup
from freefall.ui import theme
from freefall.ui.hud import LevelBars
from freefall.ui.settings import Switch

WIDTH = 480


class Icon(QWidget):
    def __init__(self, name: str, color: str, size: int = 16, line: int = 0, inset: float = 0.0) -> None:
        """`line` centres it on a line of text that tall. `inset` pulls it left past its own blank edge."""
        super().__init__()
        self.setFixedSize(size, line or size)
        self._size, self._inset = size, inset
        self._name, self._color = name, color

    def set(self, name: str, color: str) -> None:
        self._name, self._color = name, color
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        theme.paint_icon(p, self._name, QRectF(-self._inset, (self.height() - self._size) / 2, self._size, self._size), self._color)


class Bar(QWidget):
    """A plain progress bar. With no value it shows that work is under way."""

    def __init__(self, colors: theme.Palette) -> None:
        super().__init__()
        self.setFixedHeight(6)
        self._c = colors
        self.value: float | None = 0.0
        self._at = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

    def set(self, value: float | None) -> None:
        self.value = value
        if value is None and self.isVisible():
            self._timer.start()
        elif value is not None:
            self._timer.stop()
        self.setAccessibleName("Working" if value is None else f"{round(value * 100)} percent")
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.value is None:
            self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def _step(self) -> None:
        self._at = (self._at + 0.011) % 1.3
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w = self.width()
        track = QRectF(0, 0, w, 6)
        p.setBrush(QColor(self._c.hover))
        p.drawRoundedRect(track, 3, 3)
        p.setBrush(QColor(self._c.accent))
        if self.value is None:
            p.drawRoundedRect(QRectF((self._at - 0.3) * w, 0, w * 0.3, 6).intersected(track), 3, 3)
        elif self.value > 0:
            p.drawRoundedRect(QRectF(0, 0, max(6.0, w * min(1.0, self.value)), 6), 3, 3)


class SetupWindow(QWidget):
    """Phases: start, fetch, load, problem, ready."""

    _progress = Signal(object)
    _finished = Signal(bool)
    _failed = Signal(str)

    def __init__(
        self,
        *,
        on_ready_to_load: Callable[[], None],
        on_done: Callable[[], None],
        on_quit: Callable[[], None],
        on_skip: Callable[[], None] = lambda: None,
        leave_label: str = "Quit",
        on_sign_in: Callable[[bool], bool] = setup.set_open_at_sign_in,
        voice_wanted: bool = True,
    ) -> None:
        super().__init__()
        self._c = c = theme.palette()
        self._load = on_ready_to_load
        self._done = on_done
        self._on_quit = on_quit
        self._on_skip = on_skip
        self._leave_label = leave_label
        self._set_sign_in = on_sign_in
        self._items: list[setup.Item] = []
        self._fetcher: setup.Fetcher | None = None
        self._thread: threading.Thread | None = None
        self._retry: Callable[[], None] = lambda: None
        self._can_skip = False
        self._voice_wanted = voice_wanted
        self.phase = ""

        self.setWindowTitle("Freefall")
        self.setObjectName("setup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFont(theme.font(14))
        self.setWindowFlags(
            Qt.WindowType.Window | Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowCloseButtonHint
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(0)
        root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        root.addWidget(Icon("mark", c.accent, 32, inset=4.8))
        root.addSpacing(16)
        self._title = self._label("", 22, "text", medium=True)
        self._body = self._label("", 14, "secondary")
        root.addWidget(self._title)
        root.addSpacing(8)
        root.addWidget(self._body)
        root.addSpacing(20)

        self._pages = {"start": self._start_page(), "work": self._work_page(), "ready": self._ready_page()}
        for page in self._pages.values():
            page.setFixedWidth(WIDTH - 64)
            root.addWidget(page)
        root.addSpacing(24)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self._second = QPushButton(objectName="quiet")
        self._first = QPushButton(objectName="primary")
        for b in (self._second, self._first):
            b.setFont(theme.font(14))
            buttons.addWidget(b)
        self._first.setDefault(True)
        self._first.clicked.connect(lambda: self._first_do())
        self._second.clicked.connect(lambda: self._second_do())
        self._first_do: Callable[[], None] = lambda: None
        self._second_do: Callable[[], None] = lambda: None
        root.addLayout(buttons)

        self._progress.connect(self._show_progress)
        self._finished.connect(self._fetched)
        self._failed.connect(lambda text: self.show_problem(text, self._begin_fetch))
        self.setStyleSheet(f"""
            #setup {{ background: {c.surface}; }}
            QLabel {{ background: transparent; }}
            #line {{ background: {c.line}; }}
            #key {{ color: {c.text}; background: {c.raised}; border: 1px solid {c.line}; border-radius: 6px;
                padding: 0 8px; }}
            #primary, #quiet {{ border-radius: 8px; padding: 0 16px; min-height: 32px; }}
            #primary {{ background: {c.strong}; color: {c.strong_ink}; border: 2px solid {c.strong}; min-height: 30px; }}
            #quiet {{ background: {c.raised}; color: {c.text}; border: 1px solid {c.line}; }}
            #quiet:hover {{ background: {c.hover}; }}
            #primary:focus, #quiet:focus {{ border-color: {c.accent}; }}
        """)

    # ---------- pieces

    def _label(self, text: str, px: int, tone: str, medium: bool = False) -> QLabel:
        lab = QLabel(text)
        lab.setFont(theme.font(px, medium=medium))
        lab.setStyleSheet(f"color: {getattr(self._c, tone)};")
        lab.setWordWrap(True)
        lab.setFixedWidth(WIDTH - 64)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        return lab

    def _fact(self, col: QVBoxLayout, title: str) -> tuple[Icon, QLabel]:
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 8)
        row.setSpacing(12)
        icon = Icon("check", self._c.accent, line=20)
        head = self._label(title, 14, "text")
        head.setFixedWidth(108)
        detail = self._label("", 14, "secondary")
        detail.setFixedWidth(WIDTH - 64 - 16 - 108 - 24)
        for w in (icon, head, detail):
            row.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(row)
        return icon, detail

    def _start_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._card = self._fact(col, "Graphics card")
        self._space = self._fact(col, "Free space")
        self._size = self._fact(col, "Download")
        col.addSpacing(12)
        self._source = self._label("", 13, "muted")
        col.addWidget(self._source)
        return page

    def _work_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.bar = Bar(self._c)
        self._amount = self._label("", 13, "secondary")
        col.addWidget(self.bar)
        col.addWidget(self._amount)
        col.addStretch(1)
        return page

    def _ready_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._ticks: dict[str, Icon] = {}
        self._notes: dict[str, QLabel] = {}
        rows = (
            ("talk", ("Ctrl", "Space"), "Hold and say what you want", "Let go, and it starts"),
            ("open", ("Alt", "Space"), "Open the bar to type instead", "Press it again to hide it"),
            ("stop", ("Esc", "Esc"), "Stop whatever it is doing", "Moving the mouse pauses it"),
        )
        for i, (name, keys, title, note) in enumerate(rows):
            if i:
                rule = QFrame(objectName="line")
                rule.setFixedHeight(1)
                col.addWidget(rule)
            row = QHBoxLayout()
            row.setContentsMargins(0, 10, 0, 10)
            row.setSpacing(4)
            caps = QHBoxLayout()
            caps.setSpacing(4)
            for k in keys:
                cap = QLabel(k, objectName="key")
                cap.setFont(theme.font(13))
                cap.setFixedHeight(28)
                caps.addWidget(cap)
            caps.addStretch(1)
            holder = QWidget()
            holder.setLayout(caps)
            caps.setContentsMargins(0, 0, 0, 0)
            holder.setFixedWidth(124)
            row.addWidget(holder)
            text = QVBoxLayout()
            text.setSpacing(0)
            head, sub = self._label(title, 14, "text"), self._label(note, 13, "secondary")
            for lab in (head, sub):
                lab.setFixedWidth(WIDTH - 64 - 124 - 60)
                text.addWidget(lab)
            row.addLayout(text)
            row.addStretch(1)
            if name == "talk":
                self.levels = LevelBars()
                self.levels.color = self._c.accent
                self.levels.hide()
                row.addWidget(self.levels)
            tick = Icon("none", self._c.accent)
            row.addWidget(tick, 0, Qt.AlignmentFlag.AlignVCenter)
            self._ticks[name], self._notes[name] = tick, sub
            col.addLayout(row)
        rule = QFrame(objectName="line")
        rule.setFixedHeight(1)
        col.addWidget(rule)
        col.addSpacing(12)
        row = QHBoxLayout()
        self._sign_label = self._label("Open Freefall when I sign in", 14, "text")
        self._sign_label.setFixedWidth(WIDTH - 64 - 64)
        self.sign_in = Switch(False, self._c, "Open Freefall when I sign in")
        row.addWidget(self._sign_label)
        row.addStretch(1)
        self.sign_in.toggled.connect(self._sign_in)
        row.addWidget(self.sign_in)
        col.addLayout(row)
        return page

    def _show(self, phase: str, page: str, title: str, body: str) -> None:
        self.phase = phase
        self._title.setText(title)
        self._body.setText(body)
        for name, w in self._pages.items():
            w.setVisible(name == page)
        self.adjustSize()

    def _buttons(self, first: str, do_first=None, second: str = "", do_second=None) -> None:
        self._first.setVisible(bool(first))
        self._first.setText(first)
        self._first_do = do_first or (lambda: None)
        self._second.setVisible(bool(second))
        self._second.setText(second)
        self._second_do = do_second or (lambda: None)

    # ---------- phases

    def show_start(self, items: list[setup.Item], gpu: setup.Gpu | None, only_voice: bool = False) -> None:
        """Nothing is downloaded until the person says so here."""
        self._items = items
        self._can_skip = only_voice
        total = sum(i.size for i in items)
        need, room = setup.space_needed(items), setup.free_space(setup.data_dir())
        good, card = setup.card_verdict(gpu)
        c = self._c
        self._card[0].set("check" if good else "alert", c.accent if good else c.warn)
        self._card[1].setText(card)
        enough = room > need
        self._space[0].set("check" if enough else "alert", c.accent if enough else c.warn)
        self._space[1].setText(
            f"{setup.size_text(room)}" if enough
            else f"{setup.size_text(room)}, and Freefall needs {setup.size_text(need)}"
        )
        self._size[0].set("download", c.secondary)
        parts = list(dict.fromkeys(i.what for i in items))
        names = {"the engine": "the engine that runs it", "the model": "the Gemma 4 model", "voice": "the speech model"}
        named = [names[p] for p in parts]
        listed = " and ".join([", ".join(named[:-1]), named[-1]] if len(named) > 1 else named)
        hosts = [h for h, key in (("GitHub", "github.com"), ("Hugging Face", "huggingface.co")) if any(key in i.url for i in items)]
        self._size[1].setText(f"{setup.size_text(total)}, one time")
        self._source.setText(
            f"{listed[:1].upper()}{listed[1:]}, from {' and '.join(hosts)}. "
            "After that Freefall only goes online to look something up for you."
        )
        started = any(i.part.exists() for i in items)
        label = "Continue the download" if started else f"Download {setup.size_text(total)}"
        if only_voice:
            self._show("start", "start", "Add voice", "To talk to Freefall it needs a small speech model. It runs on this PC, so nothing you say leaves it.")
            self._buttons(label, self._begin_fetch, "Not now", self._skip)
        else:
            self._show(
                "start", "start", "Set up Freefall",
                "Tell it what you want and it does it on your PC. The model runs on your own graphics card, so it needs one download first.",
            )
            self._buttons(label, self._begin_fetch, self._leave_label, self._quit)
        self._first.setEnabled(enough)
        self._first.setFocus()

    def _begin_fetch(self) -> None:
        self._show("fetch", "work", "Getting Freefall ready", "You can keep using your PC. If you close this, it carries on from here next time.")
        self._buttons("Pause", self._pause)
        self._first.setEnabled(True)
        self.bar.set(None)
        self._amount.setText("Connecting")
        fetcher = self._fetcher = setup.Fetcher(self._items, on_progress=self._progress.emit)

        def work() -> None:
            try:
                finished = fetcher.run()
            except setup.SetupError as exc:
                self._failed.emit(str(exc))
            except Exception as exc:  # never leave the window stuck on a half-full bar
                print(f"[error] Setup: {exc!r}", flush=True)
                self._failed.emit("Something went wrong during the download. Try again.")
            else:
                if finished:
                    self._finished.emit(True)

        before = self._thread
        if before is not None:
            before.join(timeout=5.0)  # a paused run lets go of its file first
        self._thread = threading.Thread(target=work, name="freefall-setup", daemon=True)
        self._thread.start()

    def _pause(self) -> None:
        if self._fetcher:
            self._fetcher.stop()
        self._amount.setText(self._amount.text().split(", ")[0].split(". ")[0])
        self._show("paused", "work", "Paused", "What has arrived so far is kept.")
        self._buttons("Resume", self._begin_fetch, *(("Not now", self._skip) if self._can_skip else (self._leave_label, self._quit)))

    def _show_progress(self, p: setup.Progress) -> None:
        if self.phase != "fetch":
            return
        self.bar.set(p.done / max(1, p.total))
        amount = f"{setup.size_text(p.done)} of {setup.size_text(p.total)}"
        if p.waiting:
            self._amount.setText(f"{amount}. No connection, trying again")
            return
        left = setup.time_text(p.seconds_left)
        self._amount.setText(f"{amount}, {left}" if left else amount)

    def _fetched(self, _ok: bool) -> None:
        if self.phase != "fetch":
            return
        self.show_loading()
        self._load()

    def show_loading(self) -> None:
        self._show("load", "work", "Starting the model", "The first start can take a minute. Later ones take a few seconds.")
        self._buttons("")
        self._amount.setText("")
        self.bar.set(None)

    def show_problem(self, text: str, retry: Callable[[], None], other: str = "", do_other=None) -> None:
        self._show("problem", "", "That didn't work", text)
        self._buttons("Try again", retry, other or self._leave_label, do_other or self._quit)
        self._first.setFocus()

    def show_ready(self, has_mic: bool = True, first_time: bool = True, opens_at_sign_in: bool = False) -> None:
        self._show(
            "ready", "ready", "Freefall is ready" if first_time else "Three keys to know",
            "Try it now: hold Ctrl and Space and talk. It always asks before it pays, sends, deletes or runs a command.",
        )
        for name, tick in self._ticks.items():
            tick.set("none", self._c.accent)
        if not self._voice_wanted:
            self._notes["talk"].setText("Voice is turned off")
        elif not has_mic:
            self._notes["talk"].setText("No microphone found, so type for now")
        self.sign_in.blockSignals(True)
        self.sign_in.setChecked(opens_at_sign_in)
        self.sign_in.blockSignals(False)
        self._buttons("Done", self._finish)
        self._first.setFocus()

    # ---------- trying the keys

    def tried(self, key: str) -> None:
        if self.phase == "ready":
            self._ticks[key].set("check", self._c.accent)

    def push_levels(self, bands: list[float], talking: bool) -> None:
        if self.phase == "ready":
            self.levels.setVisible(talking)
            self.levels.push(bands, talking)

    def heard(self, text: str) -> None:
        """The words so far, while the person is still talking."""
        if self.phase == "ready":
            self._notes["talk"].setText(f'I heard "{text}"' if len(text) < 60 else f'I heard "{text[:58]}…"')
            self.adjustSize()

    def voice_problem(self, text: str) -> None:
        if self.phase == "ready" and text:
            self._notes["talk"].setText(text)
            self.adjustSize()

    def _sign_in(self, on: bool) -> None:
        now = self._set_sign_in(on)
        if now != on:  # blocked by policy or security software: show what is true
            self.sign_in.blockSignals(True)
            self.sign_in.setChecked(now)
            self.sign_in.blockSignals(False)

    # ---------- leaving

    def _leave(self, then: Callable[[], None]) -> None:
        if self._fetcher:
            self._fetcher.stop()
        self.phase = "closed"
        self.hide()
        then()

    def _skip(self) -> None:
        self._leave(self._on_skip)

    def step_aside(self) -> None:
        """The person has started using Freefall, so the introduction has done its job."""
        if self.phase == "ready":
            self._leave(lambda: None)

    def _finish(self) -> None:
        self._leave(self._done)

    def _quit(self) -> None:
        self._leave(self._on_quit)

    def closeEvent(self, event) -> None:  # noqa: N802
        """The close button means 'done' once Freefall works, and 'not now' before that."""
        event.accept()
        if self.phase == "ready":
            self._finish()
        elif self.phase != "closed":
            self._skip() if self._can_skip else self._quit()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        theme.use_native_title_bar(int(self.winId()), self._c.dark)
