"""Render every UI state to PNG files without opening a window or touching the desktop.

    python scripts/render_ui.py [output folder]
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import QPoint, QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from freefall.agent.safety import RiskAssessment  # noqa: E402
from freefall.config import FreefallConfig  # noqa: E402
from freefall.ui import theme  # noqa: E402
from freefall.ui.hud import CommandHUD  # noqa: E402
from freefall.ui.overlay import VisualOverlay  # noqa: E402
from freefall.ui.settings import SettingsWindow  # noqa: E402
from freefall.ui.setup_window import SetupWindow  # noqa: E402
from freefall import setup  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/ui_previews")
out.mkdir(parents=True, exist_ok=True)
app = QApplication([])
app.setFont(theme.font(14))

STEPS = [
    {"title": "Opened Settings", "state": "done", "elapsed": "0.4s"},
    {"title": 'Click "Personalization"', "state": "done", "elapsed": "0.9s"},
    {"title": 'Click "Colors"', "state": "done", "elapsed": "1.3s"},
]


def bar() -> CommandHUD:
    noop = lambda *a: None  # noqa: E731
    h = CommandHUD(FreefallConfig(), noop, noop, noop, noop, noop, noop)
    h._history = ["Open Settings"]
    h.model_ready()
    return h


def idle(h): pass
def first_use(h): h._history = []; h._sync()
def typing(h): h._input.setText("Turn on dark mode")
def acting(h):
    h.set_state("acting", "Turn on dark mode")
    h.update_mission({"status": "running", "detail": 'Click "Colors"', "items": STEPS})
def steps(h): acting(h); h._toggle_steps()
def listening(h):
    h.set_listening(True)
    h.push_levels([.2, .5, .9, .7, .4, .8, 1, .6, .3, .5, .4, .2, .3, .2], True)
    h.show_transcript("Open YouTube and find the newest")
def paused(h): acting(h); h.set_state("paused", "Paused while you use the mouse")
def confirm(h):
    acting(h)
    h.show_confirm(RiskAssessment(True, "outgoing", 'This sends a message in "Slack"', None, 'Type "Running 10 minutes late" + Enter'))
    h._approve.setEnabled(True)
def done(h):
    acting(h); h.set_state("idle", "Dark mode is on")
    h.update_mission({"status": "done", "outcome": "verified", "detail": "Dark mode is on", "evidence": ['"Dark mode" is on'], "items": STEPS})
def reply(h):
    h.set_state("acting", "are you there?"); h.set_state("idle", "")
    h.update_mission({"status": "done", "outcome": "answered", "detail": "Yes, I'm here. What do you need?", "items": []})
def question(h):
    h.set_state("acting", "delete it"); h.set_state("idle", "")
    h.update_mission({"status": "warn", "outcome": "needs_clarification", "detail": "Which one, the invoice from Dana or the lunch note from Sam?", "items": []})
def looked_up(h):
    h.set_state("acting", "do I need an umbrella"); h.set_state("idle", "")
    h.update_mission({"status": "done", "outcome": "answered", "detail": "Probably. It's 61° and cloudy now, with a 70% chance of rain this afternoon. (from open-meteo.com)", "items": []})
def starting(h): h._ready = False; h._say("Starting the model")
def problem(h): h.notice("The model couldn't start. Close games or other apps that use the graphics card, then try again.", "Fix", lambda: None)
def add_voice(h): h.notice("Voice needs a small download first.", "Add voice", lambda: None)
def unsure(h):
    acting(h); h.set_state("idle", "")
    h.update_mission({"status": "done", "outcome": "reported", "detail": "Finished, but nothing on screen confirms it", "items": STEPS})


STATES = [idle, first_use, typing, listening, acting, steps, paused, confirm, done, unsure, reply, question, looked_up, starting, problem, add_voice]


def grab(widget) -> QImage:
    img = QImage(widget.size() * 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(2)
    img.fill(Qt.GlobalColor.transparent)
    widget.render(img, QPoint(), renderFlags=widget.RenderFlag.DrawChildren | (widget.RenderFlag.DrawWindowBackground if isinstance(widget, SetupWindow) else widget.RenderFlag(0)))
    return img


for name, colors, back in (("dark", theme.DARK, "#5b6b7a"), ("light", theme.LIGHT, "#cfd8de")):
    theme.palette = lambda c=colors: c
    shots = []
    for fn in STATES:
        h = bar()
        fn(h)
        h.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        h.show()
        app.processEvents()
        shots.append(grab(h))
        h.hide()
    w, cols = shots[0].width() // 2, 2
    rows = [shots[i:i + cols] for i in range(0, len(shots), cols)]
    height = sum(max(s.height() // 2 for s in r) for r in rows)
    sheet = QImage(w * cols * 2, height * 2, QImage.Format.Format_RGB32)
    sheet.setDevicePixelRatio(2)
    sheet.fill(QColor(back))
    p = QPainter(sheet)
    y = 0
    for r in rows:
        for i, s in enumerate(r):
            p.drawImage(QPointF(i * w, y), s)
        y += max(s.height() // 2 for s in r)
    p.end()
    sheet.save(str(out / f"bar_{name}.png"))

    noop = lambda *a: None  # noqa: E731
    win = SettingsWindow(
        speed="fast", spoken_replies=True, sounds=True, always_listen=False, voice_available=True, plan_ahead=True,
        instructions="", on_speed=noop, on_spoken_replies=noop, on_sounds=noop, on_always_listen=noop,
        on_plan_ahead=noop, on_instructions=noop, on_model=noop,
        web_lookup=True, on_web_lookup=noop,
    )
    win.set_models([
        {"id": "a", "name": "gemma-4-E4B-it-Q4_0", "size_gb": 5.4, "has_vision": True},
        {"id": "b", "name": "Qwen3.5-4B-Q4_K_M", "size_gb": 3.2, "has_vision": True},
    ], "gemma-4-E4B-it-Q4_0.gguf")
    win.resize(480, 960)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.show()
    app.processEvents()
    grab(win).save(str(out / f"settings_{name}.png"))

    CARD = setup.Gpu("NVIDIA GeForce RTX 4070 Ti", 12 * setup.GB, True, 621.47)
    SMALL = setup.Gpu("NVIDIA GeForce RTX 2060", 6 * setup.GB, True, 460.0)
    everything = setup.engine_items(True) + setup.model_items() + setup.voice_items()
    setup.free_space = lambda folder: 212 * 10**9

    def fetching(w):
        w.phase = "fetch"
        w._show("fetch", "work", "Getting Freefall ready", "You can keep using your PC. If you close this, it carries on from here next time.")
        w._buttons("Pause", None)
        w._show_progress(setup.Progress("the model", int(2.1e9), int(6.1e9), 540))

    def tried(w):
        w.show_ready()
        w.tried("open"); w.tried("talk"); w.heard("Open Notepad and write a shopping list")

    PHASES = [
        lambda w: w.show_start(everything, CARD),
        lambda w: w.show_start(everything, SMALL),
        fetching,
        lambda w: w.show_loading(),
        lambda w: w.show_problem("The connection was lost. Check your internet, then try again. What arrived so far is kept.", None),
        lambda w: w.show_start(setup.voice_items(), CARD, only_voice=True),
        lambda w: w.show_ready(),
        tried,
    ]
    shots = []
    for fn in PHASES:
        w = SetupWindow(on_ready_to_load=noop, on_done=noop, on_quit=noop)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        fn(w)
        w.show()
        app.processEvents()
        shots.append(grab(w))
        w.phase = "closed"
        w.hide()
    rows = [shots[i:i + 3] for i in range(0, len(shots), 3)]
    sheet = QImage((480 + 24) * 3 * 2 + 48, sum(max(s.height() for s in r) + 48 for r in rows) + 48, QImage.Format.Format_RGB32)
    sheet.setDevicePixelRatio(2)
    sheet.fill(QColor(back))
    p = QPainter(sheet)
    y = 24
    for r in rows:
        for i, s in enumerate(r):
            p.drawImage(QPointF(24 + i * 504, y), s)
        y += max(s.height() // 2 for s in r) + 24
    p.end()
    sheet.save(str(out / f"setup_{name}.png"))

    ov = VisualOverlay(FreefallConfig().ui)
    d = ov.displays[0]
    d.setGeometry(QRect(0, 0, 900, 420))
    ov.add_highlight(90, 90, 250, 126, "", "target")
    d.cursor, d.cursor_label = QPointF(180, 112), "Colors"
    ov.add_annotation(420, 90, 130, 34, "Turn this on for dark mode", "circle")
    ov.add_annotation(700, 90, 120, 34, "Then save here", "arrow")
    d2 = d
    for m in d2.marks:
        m.born = time.perf_counter() - 1
    img = QImage(1800, 840, QImage.Format.Format_RGB32)
    img.setDevicePixelRatio(2)
    img.fill(QColor("#ffffff" if name == "light" else "#26282b"))
    d2.render(img, QPoint(), renderFlags=d2.RenderFlag(0))
    p = QPainter(img)
    d2.target = type(d2.target)(QRectF := d2.target.rect.translated(0, 170), "Waiting for you", "confirm")
    d2.marks.clear()
    d2.cursor = None
    d2.render(p, QPoint(), renderFlags=d2.RenderFlag(0))
    p.end()
    img.save(str(out / f"overlay_{name}.png"))
print(f"Saved to {out}")
