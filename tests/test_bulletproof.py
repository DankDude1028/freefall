"""General real-world robustness tests (monochrome canvas, WinUI3 chrome, table text, routing, hotkey guard)."""

from __future__ import annotations

from unittest.mock import Mock

import numpy as np

from freefall.agent.router import PerceptionRouter
from freefall.capture import marks
from freefall.capture.screen import CapturedFrame
from freefall.capture.uia import UIElement, UISnapshot, filter_and_rank_elements
from freefall.config import FreefallConfig
from freefall.win32_utils import WindowInfo


def test_monochrome_light_mode_boxes_detected_with_subtle_borders(monkeypatch):
    # White canvas (#f8fafc) with two subtle Tailwind-style grey bordered boxes (#cbd5e1 / #94a3b8)
    rgb = np.full((360, 600, 3), (248, 250, 252), dtype=np.uint8)
    # Toolbar button 1
    rgb[80:134, 28:130] = (241, 245, 249)
    rgb[80:82, 28:130] = rgb[132:134, 28:130] = rgb[80:134, 28:30] = rgb[80:134, 128:130] = (148, 163, 184)
    # Diagram node 1
    rgb[140:220, 260:430] = (255, 255, 255)
    rgb[140:143, 260:430] = rgb[217:220, 260:430] = rgb[140:220, 260:263] = rgb[140:220, 427:430] = (51, 65, 85)

    frame = CapturedFrame(rgb, 10, 20, 600, 360, 0.0, "test", 0)
    monkeypatch.setattr(
        marks,
        "_words",
        lambda crop: [(100.0, 50.0, "Eraser"), (620.0, 200.0, "Billing")],
    )
    found = marks.visual_marks(frame, [])
    names = [e.name for e in found]
    assert "Eraser" in names and "Billing" in names


def test_winui3_titlebar_buttons_marked_as_chrome_and_prose_not_truncated():
    long_sentence = (
        "Section 4 confirms the target end-to-end audio capture and transcription latency "
        "budget is 320 ms for natural conversational turn-taking."
    )
    raw = [
        {"role": "btn", "name": "Minimize Calculator", "rect": (10, 10, 50, 40), "automation_id": "Minimize"},
        {"role": "btn", "name": "Close Calculator", "rect": (60, 10, 100, 40), "automation_id": "Close"},
        {"role": "btn", "name": "Four", "rect": (10, 120, 80, 180), "automation_id": "num4Button"},
        {"role": "text", "name": long_sentence, "rect": (20, 220, 900, 260), "automation_id": ""},
    ]
    elements = filter_and_rank_elements(raw, max_elements=50, screen_bounds=(0, 0, 1920, 1080))
    by_name = {e.name: e for e in elements}
    assert by_name["Minimize Calculator"].is_chrome is True
    assert by_name["Close Calculator"].is_chrome is True
    assert by_name["Four"].is_chrome is False
    assert by_name["Four"].id == 1  # Content button gets #1, never Minimize!
    texts = [e for e in elements if e.role == "text"]
    assert texts and "320 ms" in texts[0].name


def test_router_distinguishes_scrollable_wiki_from_opaque_canvas():
    cfg = FreefallConfig()
    win = WindowInfo(hwnd=1, title="Engineering Wiki", process_name="msedge.exe", pid=1, rect=(0, 0, 1200, 800))

    # Case 1: Rich accessible prose with 0 visible buttons (top of long scrollable doc) -> NOT pure visual surface
    doc_texts = [
        UIElement(
            0,
            "text",
            f"Paragraph {i}: detailed architecture notes explaining audio capture budgets and end-to-end latency targets.",
            "",
            (20, 80 + i * 40, 800, 110 + i * 40),
            400,
            95 + i * 40,
        )
        for i in range(5)
    ]
    uia_doc = Mock()
    uia_doc.snapshot.return_value = UISnapshot(window=win, elements=doc_texts)
    capturer = Mock()
    router = PerceptionRouter(cfg, capturer, uia_doc)
    bundle = router.capture_step("Read section 4 and scroll down to submit", vision_available=True)
    assert bundle.vision_only_surface is False
    assert bundle.tier == "Tier 1 UIA"
    assert "scroll down/up" in bundle.uia.format_for_prompt(vision_only_surface=False)

    # Case 2: Zero controls AND zero text (pure <canvas> whiteboard) -> pure visual surface triggers Vision!
    uia_canvas = Mock()
    uia_canvas.snapshot.return_value = UISnapshot(window=win, elements=[])
    rgb = np.full((600, 800, 3), 255, dtype=np.uint8)
    capturer.grab.return_value = CapturedFrame(rgb, 0, 0, 800, 600, 0.0, "test", 0)
    router2 = PerceptionRouter(cfg, capturer, uia_canvas)
    bundle2 = router2.capture_step("Switch to Eraser and remove Billing", vision_available=True)
    assert bundle2.vision_only_surface is True
    assert bundle2.tier == "Tier 2 Vision"


def test_table_text_rows_grouped_cleanly_in_prompt():
    win = WindowInfo(hwnd=1, title="Incident Desk", process_name="msedge.exe", pid=1, rect=(0, 0, 1200, 800))
    elements = [
        UIElement(1, "input", "SLA Target", "", (700, 200, 1000, 232), 850, 216),
        UIElement(0, "text", "Plan", "", (40, 100, 120, 120), 80, 110),
        UIElement(0, "text", "Severity", "", (150, 100, 230, 120), 190, 110),
        UIElement(0, "text", "First Response", "", (260, 100, 380, 120), 320, 110),
        UIElement(0, "text", "Starter", "", (40, 140, 120, 160), 80, 150),
        UIElement(0, "text", "P1", "", (150, 140, 230, 160), 190, 150),
        UIElement(0, "text", "4 hours", "", (260, 140, 380, 160), 320, 150),
        UIElement(0, "text", "Enterprise", "", (40, 180, 120, 200), 80, 190),
        UIElement(0, "text", "P1", "", (150, 180, 230, 200), 190, 190),
        UIElement(0, "text", "15 min", "", (260, 180, 380, 200), 320, 190),
        UIElement(0, "text", "Footer note", "", (40, 260, 300, 280), 170, 270),
    ]
    prompt_text = UISnapshot(window=win, elements=elements).format_for_prompt(compact=True)
    assert "Enterprise | P1 | 15 min" in prompt_text
    assert "Starter | P1 | 4 hours" in prompt_text


def test_unfocused_browser_type_blocked_on_button():
    from freefall.agent import loop

    win = WindowInfo(hwnd=77, title="Docs", process_name="msedge.exe", pid=1, rect=(0, 0, 1200, 800))
    snap = UISnapshot(
        window=win,
        elements=[UIElement(1, "btn", "Submit Answer", "", (100, 500, 240, 540), 170, 520, is_focused=True)],
    )
    executor = Mock()
    agent = loop.AgentController(FreefallConfig(), Mock(), Mock(), executor, Mock())
    orig_fg = loop.get_foreground_window_info
    loop.get_foreground_window_info = lambda: win
    try:
        ok, msg = agent._dispatch_action({"op": "type", "text": "320"}, snap, None)
        assert not ok
        assert "No [input] is focused" in msg
        executor.type_text.assert_not_called()
    finally:
        loop.get_foreground_window_info = orig_fg


def test_native_winui3_uses_uia_focus_and_refocuses_doc_for_ctrl_s():
    from freefall.agent import loop

    win = WindowInfo(hwnd=88, title="notes.txt - Notepad", process_name="Notepad.exe", pid=1, rect=(0, 0, 1200, 800))
    find_el = UIElement(1, "input", "Replace", "", (700, 290, 1100, 322), 900, 306, is_focused=False)
    doc_el = UIElement(2, "doc", "Text editor", "", (20, 100, 1180, 780), 600, 440, is_focused=False)
    snap = UISnapshot(window=win, elements=[find_el, doc_el])

    uia = Mock()
    uia.focus_element.return_value = True
    executor = Mock()
    executor.type_text.return_value = True
    executor.hotkey.return_value = True

    agent = loop.AgentController(FreefallConfig(), Mock(), uia, executor, Mock())
    orig_fg = loop.get_foreground_window_info
    loop.get_foreground_window_info = lambda: win
    try:
        ok, _ = agent._dispatch_action({"op": "type_id", "id": 1, "text": "production"}, snap, None)
        assert ok
        uia.focus_element.assert_called_once()
        executor.click.assert_not_called()
        executor.type_text.assert_called_once_with("production", press_enter=False)

        uia.focus_element.reset_mock()
        ok2, _ = agent._dispatch_action({"op": "hotkey", "keys": "ctrl+s"}, snap, None)
        assert ok2
        # Refocused [doc] before sending Ctrl+S so Find/Replace flyout doesn't swallow Save
        assert uia.focus_element.call_args[0][1].role == "doc"
        executor.hotkey.assert_called_with("ctrl+s")
    finally:
        loop.get_foreground_window_info = orig_fg


def test_multimonitor_secondary_capture_uses_virtual_coords_not_primary_clamp(monkeypatch):
    from types import SimpleNamespace
    from freefall.capture import screen

    cap = screen.ScreenCapturer(prefer_dxgi=False)
    cap._primary_w, cap._primary_h = 2560, 1440
    cap._dxgi_streaming = True
    cap._latest_rgb = np.zeros((1440, 2560, 3), dtype=np.uint8)

    captured_mon = {}

    class FakeSct:
        monitors = [{"left": 0, "top": 0, "width": 6400, "height": 2160}]

        def grab(self, mon):
            captured_mon.update(mon)
            h, w = mon["height"], mon["width"]
            return SimpleNamespace(bgra=np.zeros((h, w, 4), dtype=np.uint8).tobytes(), width=w, height=h)

    monkeypatch.setattr(cap, "_get_mss", lambda: FakeSct())
    monkeypatch.setattr(screen, "get_virtual_screen_rect", lambda: (0, 0, 6400, 2160))

    # Window on 4K secondary monitor (x=2700..3700) must NOT clamp to 2560 or use primary DXGI
    frame = cap.grab(region=(2700, 120, 3700, 920))
    assert frame.backend == "mss"
    assert (frame.origin_x, frame.origin_y, frame.width, frame.height) == (2700, 120, 1000, 800)
    assert captured_mon == {"left": 2700, "top": 120, "width": 1000, "height": 800}

    # Window inside primary monitor still uses zero-wait DXGI crop!
    frame_pri = cap.grab(region=(100, 100, 900, 700))
    assert frame_pri.backend == "dxgi"
    assert (frame_pri.origin_x, frame_pri.origin_y, frame_pri.width, frame_pri.height) == (100, 100, 800, 600)


def test_planner_heuristic_zero_overhead_on_short_and_plans_complex():
    from freefall.agent.planner import _parse_milestones, should_plan
    from freefall.config import PlannerConfig

    cfg = PlannerConfig(mode="auto", auto_min_chars=240)
    assert should_plan("Book a meeting called Sprint Retro on Thursday at 2 PM.", cfg) is False
    complex_goal = (
        "Open Chrome, switch to Gmail to find the Q4 invoice from Mike, copy the total amount, "
        "then open the Hardware Budget sheet in Excel, update the Q4 cloud infrastructure row, "
        "verify the grand total matches, save the workbook, and finally draft an email update without sending."
    )
    assert should_plan(complex_goal, cfg) is True
    assert should_plan("Click Save", PlannerConfig(mode="always")) is True
    assert should_plan(complex_goal, PlannerConfig(mode="off")) is False

    parsed = _parse_milestones("1. Switch to Gmail\n2. Copy total\n3. Update sheet\n4. Save file", max_items=3)
    assert parsed == ["Switch to Gmail", "Copy total", "Update sheet"]


def test_user_memory_roundtrip_and_relevant_matching(tmp_path):
    from freefall.agent.memory import UserMemory

    mem_file = tmp_path / "memory.json"
    m1 = UserMemory(mem_file, enabled=True)
    m1.remember("standup doc", "https://docs.internal/standup")
    m1.remember("preferred browser", "Chrome")
    m1.push_command("Open standup doc")
    m1.save_hud_pos(420, 980)

    m2 = UserMemory(mem_file, enabled=True)
    assert m2.get_hud_pos() == (420, 980)
    assert m2.get_command_history() == ["Open standup doc"]
    notes = m2.relevant_notes("Open my standup doc and append notes")
    assert any("https://docs.internal/standup" in n for n in notes)
    assert m2.forget("standup doc") is True
    assert m2.relevant_notes("standup doc") == []


def test_router_zoom_capture_and_prompt_open_windows():
    from freefall.llm.prompts import build_step_message

    cfg = FreefallConfig()
    win = WindowInfo(hwnd=1, title="Figma", process_name="msedge.exe", pid=1, rect=(0, 0, 1200, 800))
    uia = Mock()
    uia.snapshot.return_value = UISnapshot(window=win, elements=[])
    capturer = Mock()
    rgb = np.full((360, 560, 3), 240, dtype=np.uint8)
    capturer.grab_zoom.return_value = CapturedFrame(rgb, 320, 220, 560, 360, 1.0, "dxgi", 0.0)

    router = PerceptionRouter(cfg, capturer, uia)
    bundle = router.capture_step("Click tiny icon", vision_available=True, zoom_center=(600, 400))
    assert bundle.tier == "Tier 2 Vision (Zoom)"
    assert bundle.image_data_uri is not None
    capturer.grab_zoom.assert_called_once_with(600, 400)

    msg = build_step_message(
        goal="Switch to Slack",
        step_num=1,
        uia_text="ELEMENTS: none",
        recent_history=[],
        open_windows=["Chrome - Inbox", "Slack - #eng"],
        plan_steps=["Focus Slack", "Reply to thread"],
    )
    assert 'OPEN_WINDOWS: "Chrome - Inbox" | "Slack - #eng"' in msg
    assert "PLAN_CHECKLIST:" in msg and "1. Focus Slack" in msg


def test_uia_preserves_single_digit_numbers_and_drops_stray_punctuation():
    from freefall.capture.uia import filter_and_rank_elements

    raw = [
        {"role": "text", "name": "Thermal Paste", "rect": (40, 120, 180, 145)},
        {"role": "text", "name": "2", "rect": (200, 120, 220, 145)},
        {"role": "text", "name": "|", "rect": (185, 120, 195, 145)},
        {"role": "text", "name": "A", "rect": (250, 120, 270, 145)},
    ]
    els = filter_and_rank_elements(raw, screen_bounds=(0, 0, 1920, 1080))
    names = [e.name for e in els]
    assert "Thermal Paste" in names
    assert "2" in names
    assert "A" in names
    assert "|" not in names


def test_hybrid_sticky_navbar_with_embedded_canvas_preserves_both():
    import cv2

    cfg = FreefallConfig()
    win = WindowInfo(hwnd=2, title="Canvas Studio", process_name="msedge.exe", pid=2, rect=(0, 0, 1000, 680))
    # Simulate a sticky top navbar with 1 button + header pills above an embedded light canvas
    rgb = np.full((680, 1000, 3), 248, dtype=np.uint8)
    cv2.rectangle(rgb, (0, 0), (1000, 96), (15, 23, 42), -1)  # dark navbar
    cv2.rectangle(rgb, (810, 44), (960, 82), (51, 65, 85), -1)
    cv2.rectangle(rgb, (810, 44), (960, 82), (148, 163, 184), 2)  # navbar button
    # Embedded canvas boxes below navbar
    cv2.rectangle(rgb, (60, 200), (190, 260), (241, 245, 249), -1)
    cv2.rectangle(rgb, (60, 200), (190, 260), (15, 23, 42), 2)
    cv2.rectangle(rgb, (360, 280), (540, 370), (255, 255, 255), -1)
    cv2.rectangle(rgb, (360, 280), (540, 370), (51, 65, 85), 2)

    nav_btn = UIElement(1, "btn", "Skip", "", (810, 44, 960, 82), 885, 63)
    nav_txt = UIElement(0, "text", "STAGE 5 / 10", "", (20, 12, 180, 36), 100, 24)
    # Include a single long instruction banner (>65 chars) + status pills (>260 chars total)
    # to ensure an embedded canvas with a top banner still triggers visual_marks.
    banner_txt = UIElement(
        0,
        "text",
        "Select the Eraser tool on the left canvas toolbar and click the Ledger box to remove it.",
        "",
        (20, 48, 780, 76),
        400,
        62,
    )
    pill_txts = [
        UIElement(0, "text", f"METRIC_{i}: {'value_' * 4}", "", (200 + i * 110, 12, 300 + i * 110, 36), 250 + i * 110, 24)
        for i in range(6)
    ]
    uia = Mock()
    uia.snapshot.return_value = UISnapshot(window=win, elements=[nav_btn, nav_txt, banner_txt, *pill_txts])
    capturer = Mock()
    capturer.grab.return_value = CapturedFrame(rgb, 0, 0, 1000, 680, 1.0, "dxgi", 0.0)

    router = PerceptionRouter(cfg, capturer, uia)
    bundle = router.capture_step("Select Eraser and click Ledger", vision_available=True)
    assert bundle.tier == "Tier 2 Vision"
    # Existing navbar button stays #1, canvas regions appended cleanly as #2+
    assert bundle.uia.get_by_id(1) == nav_btn
    regions = [e for e in bundle.uia.elements if e.role == "region"]
    assert len(regions) >= 2
    assert all(r.id >= 2 for r in regions)
    assert all(r.cy > 100 for r in regions)


def test_prompt_scroll_tip_fires_on_text_rich_page_with_sticky_navbar_button():
    from freefall.llm.prompts import build_step_message

    uia_text = (
        'WINDOW: Handbook\n'
        'ELEMENTS (1 interactive):\n'
        '#1 [btn] "Skip / Mark Fail"\n'
        'VISIBLE_TEXT:\n  ' + ('Section text explaining architecture and release tokens in detail. ' * 8)
    )
    msg = build_step_message(
        goal="Scroll down and enter token into Verification Token",
        step_num=1,
        uia_text=uia_text,
        recent_history=[],
        has_image=False,
        vision_available=True,
    )
    assert "No [input] fields are visible in this viewport yet" in msg
    assert '"scroll"' in msg


def test_multi_stage_goal_detection_and_planner_recovery_config():
    from freefall.agent.loop import _is_multi_stage_goal
    from freefall.agent.planner import TaskPlanner
    from freefall.config import PlannerConfig
    import asyncio

    assert _is_multi_stage_goal("Complete all 10 stages strictly in order and copy the report.") is True
    assert _is_multi_stage_goal("Review each item in the list until Finished appears.") is True
    assert _is_multi_stage_goal("Change Server Name to atlas-prod and click Apply Config.") is False

    # Without cloud API credentials, recover_stuck returns None instantaneously (0 network calls)
    planner = TaskPlanner(PlannerConfig())
    assert asyncio.run(planner.recover_stuck("goal", "win", "uia", [])) is None


def test_speculative_voice_dispatcher_safe_clauses_and_blocks_unsafe():
    from freefall.voice.speculative import SpeculativeClauseDispatcher

    disp = SpeculativeClauseDispatcher()
    # Frame 1: bare browser holds 1 frame in case a URL immediately follows ("open Chrome, go to YouTube")
    acts1 = disp.feed_partial("Open Google Chrome,")
    assert acts1 == []
    # Frame 2: YouTube clause arrives -> fires ONE direct open_url preferring Chrome (no blank tab race!)
    acts2 = disp.feed_partial("Open Google Chrome, go to YouTube, and play")
    assert acts2 == [{"op": "open_url", "url": "https://www.youtube.com", "prefer_browser": "chrome"}]
    # Further speech emits nothing duplicate
    acts3 = disp.feed_partial("Open Google Chrome, go to YouTube, and play the newest Cleetus McFarland video")
    assert acts3 == []

    # Standalone browser command with no URL still fires on 2nd stable partial frame
    disp.reset()
    assert disp.feed_partial("Open Google Chrome") == []
    assert disp.feed_partial("Open Google Chrome") == [{"op": "open_app", "name": "chrome"}]

    # Non-browser apps with a clause boundary still fire immediately on frame 1
    disp.reset()
    assert disp.feed_partial("Open Calculator, and") == [{"op": "open_app", "name": "calc"}]

    # Unsafe / destructive partial pauses speculation completely
    disp.reset()
    assert disp.feed_partial("Open Chrome and delete all my bookmarks") == []
    assert disp.feed_partial("Alright close it out") == []
    assert disp.feed_partial("Open Chrome and buy the cheapest SSD") == []


def test_uia_checkbox_state_and_session_turns_prompt():
    from freefall.capture.uia import UIElement, UISnapshot
    from freefall.llm.prompts import build_step_message

    win = WindowInfo(hwnd=9, title="Settings", process_name="msedge.exe", pid=9, rect=(0, 0, 1000, 700))
    c_on = UIElement(1, "check", "Mute mic on join", "", (20, 40, 200, 70), 110, 55, checked=True)
    c_off = UIElement(2, "check", "Hide alerts while presenting", "", (20, 80, 220, 110), 120, 95, checked=False)
    snap = UISnapshot(window=win, elements=[c_on, c_off])
    txt = snap.format_for_prompt()
    assert '#1 [check] "Mute mic on join" [checked]' in txt
    assert '#2 [check] "Hide alerts while presenting" [unchecked]' in txt

    msg = build_step_message(
        goal="Alright close it out",
        step_num=1,
        uia_text=txt,
        recent_history=[],
        session_turns=['Turn: "Open YouTube and play Cleetus" -> window "Cleetus - YouTube (chrome.exe)" (done)'],
    )
    assert "CONVERSATION" in msg
    assert "Cleetus - YouTube" in msg
    assert "ctrl+w" in SYSTEM_PROMPT_IMPORT_CHECK()


def SYSTEM_PROMPT_IMPORT_CHECK() -> str:
    from freefall.llm.prompts import SYSTEM_PROMPT
    return SYSTEM_PROMPT


def test_controller_execute_speculative_guards_and_handoff():
    from freefall.agent.loop import AgentController
    from freefall.input.monitor import HardwareSafetyMonitor

    cfg = FreefallConfig()
    executor = Mock()
    executor.open_app.return_value = (True, "Launched chrome.exe")
    executor.open_url.return_value = (True, "Opened https://www.youtube.com in chrome")
    ctrl = AgentController(cfg, Mock(), Mock(), executor, HardwareSafetyMonitor())

    # Allowed Tier-0 op executes and queues handoff note
    ok, note = ctrl.execute_speculative({"op": "open_url", "url": "https://www.youtube.com", "prefer_browser": "chrome"})
    assert ok is True
    assert "youtube.com" in note
    executor.open_url.assert_called_once_with("https://www.youtube.com", prefer_browser="chrome")
    notes = ctrl._consume_speculative_notes()
    assert len(notes) == 1 and "youtube.com" in notes[0]

    # Non-Tier-0 op is strictly rejected
    ok2, _ = ctrl.execute_speculative({"op": "click_id", "id": 1})
    assert ok2 is False
    ok3, _ = ctrl.execute_speculative({"op": "hotkey", "keys": "alt+f4"})
    assert ok3 is False


def test_astra_audit_regressions_negation_invoke_timeout_and_word_confirm():
    from unittest.mock import patch
    from freefall.agent.loop import AgentController, Outcome
    from freefall.input.monitor import HardwareSafetyMonitor
    from freefall.voice.speculative import SpeculativeClauseDispatcher

    # 1. Negation, hypotheticals, and mid-speech corrections block speculation
    disp = SpeculativeClauseDispatcher()
    assert disp.feed_partial("Don't open Chrome, just check if it's running") == []
    assert disp.feed_partial("If I open Chrome and go to YouTube") == []
    assert disp.feed_partial("Open Chrome, actually make that Firefox") == []
    # Spoken order preserved ("Switch to Slack, then open YouTube, and...")
    disp.reset()
    ordered = disp.feed_partial("Switch to Slack, then open YouTube, and check")
    assert [a["op"] for a in ordered] == ["focus_window", "open_url"]

    # 2. Word-boundary confirmation rejection ("notepad" must NOT match "no")
    cfg = FreefallConfig()
    executor = Mock()
    uia = Mock()
    uia.invoke_button.return_value = None  # Uncertain timeout after dispatch!
    ctrl = AgentController(cfg, Mock(), uia, executor, HardwareSafetyMonitor())
    ctrl._awaiting_confirm = True
    ctrl._confirm_approved = True
    ctrl.submit_command("open notepad")  # a new instruction never approves, and is kept as the next step
    assert ctrl._confirm_approved is False and ctrl._pending_steering == "open notepad"
    ctrl._pending_steering = None
    ctrl._awaiting_confirm = ctrl._confirm_approved = True
    ctrl.submit_command("no cancel")
    assert ctrl._pending_steering is None
    assert ctrl._awaiting_confirm is False and ctrl._confirm_approved is False

    # 3. UIA invoke_button returning None (uncertain timeout) NEVER falls through to duplicate physical click
    win = WindowInfo(hwnd=77, title="Notepad", process_name="Notepad.exe", pid=77, rect=(0, 0, 900, 600))
    btn = UIElement(1, "btn", "Replace all", "", (100, 100, 200, 130), 150, 115)
    snap = UISnapshot(window=win, elements=[btn])
    with patch("freefall.agent.loop.get_foreground_window_info", return_value=win):
        ok, note = ctrl._dispatch_action({"op": "click_id", "id": 1}, snap, None)
    assert ok is True and "uncertain" in note.lower()
    executor.click.assert_not_called()
    assert Outcome.BLOCKED.value == "blocked"


def test_sprint1_semantic_cards_gbnf_adaptive_scroll_bindings_and_cues():
    from freefall.agent.bindings import EntityRegistry
    from freefall.agent.loop import _adaptive_scroll_notches
    from freefall.capture.semantic import annotate_semantic_context
    from freefall.llm.constraints import FREEFALL_ACTION_GBNF, should_use_grammar
    from freefall.voice.cues import SpatialSoundCues

    # 1. Semantic UIA Row Grouping pairs shopping/SaaS row metadata onto the row button
    win = WindowInfo(hwnd=11, title="ByteMart", process_name="msedge.exe", pid=11, rect=(0, 0, 1200, 860))
    btn1 = UIElement(1, "btn", "Add EcoDrive 2TB", "", (700, 200, 860, 232), 780, 216)
    btn2 = UIElement(2, "btn", "Add SwiftSSD 2TB", "", (700, 250, 860, 282), 780, 266)
    t1a = UIElement(0, "text", "$109", "", (320, 204, 380, 228), 350, 216)
    t1b = UIElement(0, "text", "Arrives next Tuesday", "", (440, 204, 620, 228), 530, 216)
    t2a = UIElement(0, "text", "$129", "", (320, 254, 380, 278), 350, 266)
    t2b = UIElement(0, "text", "Arrives Thursday", "", (440, 254, 620, 278), 530, 266)
    ctx = annotate_semantic_context([btn1, btn2], [t1a, t1b, t2a, t2b])
    assert ctx[1] == "$109 · Arrives next Tuesday"
    assert ctx[2] == "$129 · Arrives Thursday"
    snap = UISnapshot(window=win, elements=[btn1, btn2, t1a, t1b, t2a, t2b])
    prompt_txt = snap.format_for_prompt(compact=True)
    assert '{$129 · Arrives Thursday}' in prompt_txt

    # 2. GBNF grammar selection (auto-enabled on Qwen3-VL, off by default on Gemma 4 E4B MTP)
    assert 'root   ::= action' in FREEFALL_ACTION_GBNF
    assert should_use_grammar("Qwen3VL-8B-Instruct-Q4_K_M.gguf", None) is True
    assert should_use_grammar("gemma-4-E4B-it-Q4_0.gguf", None) is False
    assert should_use_grammar("gemma-4-E4B-it-Q4_0.gguf", True) is True

    # 3. DPI/viewport adaptive scroll sizing
    assert 4 <= _adaptive_scroll_notches(win) <= 6

    # 4. Entity Registry binds browser tabs & formats compactly
    reg = EntityRegistry()
    reg.bind(hwnd=55, process_name="chrome.exe", title="Cleetus - YouTube", url="https://youtube.com/watch?v=1", created_by_agent=True)
    latest = reg.latest_closable()
    assert latest is not None and latest.kind == "browser_tab" and latest.created_by_agent is True
    assert "browser_tab" in reg.format_for_prompt()[0]

    # 5. Spatial sound cues synthesize valid WAV headers and respect mic suppression
    cues = SpatialSoundCues(enabled=True)
    assert cues._clips["done"][:4] == b"RIFF"
    cues.set_mic_active(True)
    assert cues.play("done") is False








