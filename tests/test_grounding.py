"""Regression tests for local pixel grounding, focus, and speech previews."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from freefall.agent import loop
from freefall.agent.safety import assess_action_risk, summarize_action
from freefall.capture import marks
from freefall.capture.screen import CapturedFrame
from freefall.capture.uia import UIElement, UISnapshot
from freefall.config import FreefallConfig, VoiceConfig
from freefall.voice.audio import VoicePipeline


def test_pixel_regions_use_crop_origin_and_safety(monkeypatch):
    rgb = np.zeros((200, 400, 3), np.uint8)
    rgb[30:120, 35:155] = (255, 0, 0)
    rgb[40:110, 220:340] = (0, 255, 0)
    frame = CapturedFrame(rgb, 81, 32, 400, 200, 0, "test", 0)
    monkeypatch.setattr(marks, "_words", lambda crop: [(80, 80, "Purchase"), (470, 50, "Back")])
    elements = marks.visual_marks(frame, [])
    assert [(e.name, e.cx, e.cy) for e in elements] == [("Purchase", 176, 107), ("Back", 361, 107)]
    snap = UISnapshot(None, elements)
    assert '#1 "Purchase"' in snap.format_for_prompt(True)
    risk = assess_action_risk(dict(op="click_id", id=1), snap, FreefallConfig().safety)
    assert risk.requires_confirm and risk.category == "financial"


def test_click_history_distinguishes_menu_gestures():
    target = UIElement(5, "btn", "File", "", (1, 2, 3, 4), 2, 3)
    assert "Right-click" in summarize_action(dict(op="click_id", button="right"), target)
    assert "Double-click" in summarize_action(dict(op="click_id", clicks=2), target)


def test_stale_window_does_not_receive_input(monkeypatch):
    executor = Mock()
    agent = loop.AgentController(FreefallConfig(), Mock(), Mock(), executor, Mock())
    monkeypatch.setattr(loop, "get_foreground_window_info", lambda: SimpleNamespace(hwnd=12))
    ok, _ = agent._dispatch_action(dict(op="type", text="abc"), UISnapshot(SimpleNamespace(hwnd=11)), None)
    assert not ok
    executor.type_text.assert_not_called()


def test_negative_confirmation_cannot_be_approved_by_substring():
    agent = loop.AgentController(FreefallConfig(), Mock(), Mock(), Mock(), Mock())
    agent._awaiting_confirm = True
    agent.submit_command("no, do not confirm")
    assert not agent._confirm_approved and not agent.awaiting_confirm


def test_released_speech_preview_never_submits(monkeypatch):
    final, preview = Mock(), Mock()
    voice = VoicePipeline(VoiceConfig(), final, on_preview=preview)
    voice._running = True
    session = voice._ptt_chunks = [np.ones(480)] * 16
    monkeypatch.setattr("freefall.voice.audio.time", SimpleNamespace(sleep=lambda _: None))

    def decode(audio):
        voice._ptt_chunks = []
        return "yes", 50

    voice._stt.transcribe = decode
    voice._preview_loop(session)
    final.assert_not_called()
    preview.assert_not_called()


def test_preview_is_display_only(monkeypatch):
    final, preview = Mock(), Mock()
    voice = VoicePipeline(VoiceConfig(), final, on_preview=preview)
    voice._running = True
    session = voice._ptt_chunks = [np.ones(480)] * 16

    def tick(_):
        if preview.called:
            voice._ptt_chunks = []

    monkeypatch.setattr("freefall.voice.audio.time", SimpleNamespace(sleep=tick))
    voice._stt.transcribe = Mock(return_value=("approve", 40))
    voice._preview_loop(session)
    preview.assert_called_once_with("approve")
    final.assert_not_called()


def test_popup_dismissal_rechecks_position(monkeypatch):
    window = SimpleNamespace(hwnd=10, rect=(0, 0, 500, 400), process_name="msedge.exe")
    monkeypatch.setattr(loop, "get_foreground_window_info", lambda: window)
    field = UIElement(1, "input", "Search", "", (10, 20, 120, 40), 65, 30)
    button = UIElement(2, "btn", "Find", "", (10, 60, 120, 80), 65, 70)
    popup = UIElement(3, "btn", "Don't show saved information", "", (10, 50, 120, 90), 65, 70)
    executor, uia = Mock(), Mock()
    agent = loop.AgentController(FreefallConfig(), Mock(), uia, executor, Mock())
    uia.snapshot.side_effect = [UISnapshot(window, [field, button, popup]), UISnapshot(window, [field])]
    ok, _ = agent._dispatch_action(dict(op="click_id", id=2), UISnapshot(window, [field, button]), None)
    assert not ok
    executor.press_key.assert_called_once_with("esc")
    executor.click.assert_not_called()


def test_ui_only_surface_preserves_source_labels():
    snap = UISnapshot(None, [UIElement(0, "text", "Reference 1248", "", (1, 2, 3, 4), 2, 3)])
    assert "Reference 1248" in snap.format_for_prompt(True)


def test_ptt_limit_cannot_auto_submit():
    final, status = Mock(), Mock()
    voice = VoicePipeline(VoiceConfig(), final, on_problem=status)
    voice._running = True
    voice._ptt_recording = True
    voice._ptt_chunks = [np.ones(480)] * 600
    voice._transcribe_and_emit = Mock()
    voice._audio_callback(np.ones((480, 1)), 480, None, None)
    voice.ptt_release()
    voice._transcribe_and_emit.assert_not_called()
    status.assert_called_once()


def test_unicode_packet_surrogate_pair(monkeypatch):
    from freefall.input import executor

    events = []

    def capture(items):
        events.extend(items)
        return len(items)

    monkeypatch.setattr(executor, "_send_inputs", capture)
    assert executor.InputExecutor().type_text(chr(0x1F600))
    assert [item.ki.wScan for item in events] == [0xD83D, 0xD83D, 0xDE00, 0xDE00]


def test_native_selection_is_one_undoable_edit(monkeypatch):
    from freefall.input import executor

    windows = Mock()
    windows.GetForegroundWindow.return_value = 123
    windows.SendMessageTimeoutW.return_value = 1
    monkeypatch.setattr(executor, "user32", windows)
    monkeypatch.setattr(executor, "_focused_edit", lambda hwnd: 456)
    driver = executor.InputExecutor()
    assert driver.type_document("First\nSecond")
    args = windows.SendMessageTimeoutW.call_args.args
    assert args[0].value == 456
    assert args[1:3] == (0xC2, 1)
    assert args[3].value == "First\r\nSecond"
    windows.SendInput.assert_not_called()


def test_native_edit_rejects_focus_change(monkeypatch):
    from freefall.input import executor

    windows = Mock()
    windows.GetForegroundWindow.return_value = 123
    monkeypatch.setattr(executor, "user32", windows)
    monkeypatch.setattr(executor, "_focused_edit", Mock(side_effect=[456, 789]))
    assert not executor.InputExecutor().type_document("First")
    windows.SendMessageTimeoutW.assert_not_called()
    windows.SendInput.assert_not_called()
