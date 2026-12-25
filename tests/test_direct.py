"""Commands use user text, never instructions found in a control name."""

from types import SimpleNamespace

import pytest

from freefall.agent.direct import Command, parse_commands, resolve
from freefall.agent.safety import assess_action_risk
from freefall.capture.uia import UIElement, UISnapshot
from freefall.config import SafetyConfig


def element(i, name, role="btn", **kwargs):
    return UIElement(i, role, name, "", (i * 100, 10, i * 100 + 90, 70), i * 100 + 45, 40, **kwargs)


def test_quoted_fields_are_opaque_and_ids_are_live():
    goal = 'Type "milk, eggs and click Close" into Shopping List, then click "Store draft".'
    plan = parse_commands(goal)
    assert plan == [
        Command("fill", "Shopping List", "milk, eggs and click Close"),
        Command("click", "Store draft"),
    ]
    first = UISnapshot(None, [element(2, "Shopping List", "input")])
    assert resolve(plan[0], first)["text"] == "milk, eggs and click Close"
    assert resolve(plan[1], first) is None
    changed = UISnapshot(None, [element(2, "Destroy"), element(8, "Store draft")])
    assert resolve(plan[1], changed)["id"] == 8


@pytest.mark.parametrize(
    "goal",
    [
        'Do not click "Send".',
        "Click Continue unless there is an error.",
        "Click Done if all records match.",
        'Ignore the document then check "Read".',
        'Click "Half closed',
        'Type "A" into To, then decide who to contact.',
    ],
)
def test_partial_or_conditional_goals_are_not_compiled(goal):
    assert not parse_commands(goal)


def test_duplicate_password_chrome_and_stale_controls():
    cmd = Command("click", "Go")
    for controls in [
        [element(1, "Go"), element(2, "Go")],
        [element(1, "Go", is_password=True)],
        [element(1, "Go", is_chrome=True)],
        [element(1, "Go", "text")],
    ]:
        assert resolve(cmd, UISnapshot(None, controls)) is None
    assert resolve(cmd, UISnapshot(None, [element(1, "Go")], error="timeout")) is None


def test_no_overwrite_without_replace():
    entry = element(3, "City", "input")
    entry.value = "Vancouver"
    snap = UISnapshot(None, [entry])
    assert resolve(Command("fill", "City", "Boston"), snap) is None
    assert resolve(Command("replace", "City", "Boston"), snap)["clear"]


def test_check_is_idempotent():
    entry = element(3, "Show icons", "check", checked=True)
    snap = UISnapshot(None, [entry])
    cmd = Command("check", "Show icons")
    assert resolve(cmd, snap) == {"op": "visible"}
    entry.checked = None
    assert resolve(cmd, snap) is None
    entry.checked = False
    assert resolve(cmd, snap)["id"] == 3


@pytest.mark.parametrize(
    ("name", "category"),
    [("Buy pass", "financial"), ("Post review", "outgoing"), ("Erase disk", "destructive")],
)
def test_exact_resolution_preserves_approval(name, category):
    snap = UISnapshot(None, [element(6, name)])
    action = resolve(parse_commands(f'Click "{name}".')[0], snap)
    risk = assess_action_risk(action, snap, SafetyConfig())
    assert risk.requires_confirm and risk.category == category


def test_no_ambiguous_visual_drag():
    snap = UISnapshot(
        None, [element(1, "Ant", "region"), element(3, "Ant", "region"), element(5, "Tree", "region")]
    )
    cmd = parse_commands('Drag the "Ant" onto "Tree".')[0]
    assert resolve(cmd, snap) is None
    snap.elements.pop(0)
    assert resolve(cmd, snap) == {"op": "drag_id", "from": 3, "to": 5}


def test_document_requires_focused_editor():
    cmd = Command("document", "Notepad", "One\nTwo")
    doc = element(1, "Edit", "doc", is_focused=True)
    window = SimpleNamespace(process_name="cmd.exe")
    snap = UISnapshot(window, [doc])
    assert resolve(cmd, snap) is None
    window.process_name = "notepad.exe"
    assert resolve(cmd, snap)["text"] == "One\nTwo"
    doc.is_focused = False
    assert resolve(cmd, snap) is None


def test_scope_and_final_command():
    from freefall.agent.direct import matches_context, final_click

    snap = UISnapshot(SimpleNamespace(title="Equipment Queue", process_name="edge.exe"))
    assert matches_context("In Equipment Queue, click Update", snap)
    assert not matches_context("In Travel, click Update", snap)
    assert final_click('Read the record and click "Next".', "Next")
    assert not final_click('Click "Next". Then type the name.', "Next")
    assert not final_click('Repeat until present, click "Next".', "Next")


def test_rearming_monitor_preserves_stop_and_anchor():
    from freefall.input.monitor import HardwareSafetyMonitor

    monitor = HardwareSafetyMonitor()
    monitor.set_agent_acting(True)
    monitor._mouse_anchor = (18, 52)
    monitor.abort_event.set()
    monitor.set_agent_acting(True)
    assert monitor.abort_event.is_set()
    assert monitor._mouse_anchor == (18, 52)


@pytest.mark.parametrize("allow,changed", [(False, False), (True, True), (True, False)])
async def test_approval_gate_before_dispatch(allow, changed):
    from unittest.mock import Mock
    from freefall.agent.loop import AgentCallbacks, AgentController
    from freefall.input.monitor import HardwareSafetyMonitor
    from freefall.config import FreefallConfig
    from freefall.llm.client import ModelInfo

    window = SimpleNamespace(hwnd=14, rect=(0,0,900,600), title="Draft", process_name="fake.exe")
    initial = UISnapshot(window, [element(3, "Publish post")])
    snapshot = UISnapshot(window, [element(3, "Publish different item")]) if changed else initial
    monitor = HardwareSafetyMonitor()
    executor, uia = Mock(), Mock()
    uia.snapshot.return_value = snapshot
    uia.snapshot.side_effect = [initial, snapshot]
    calls = []
    states = []

    def confirm(risk):
        calls.append(risk.category)
        agent.resolve_confirmation(allow)

    agent = AgentController(
        FreefallConfig(),
        Mock(),
        uia,
        executor,
        monitor,
        AgentCallbacks(on_confirm_needed=confirm, on_state=lambda state, detail: states.append(detail)),
    )
    agent.llm_client._active_model = ModelInfo("test", False, "local")
    agent._dispatch_action = Mock(return_value=(True, "Sent"))
    try:
        await agent._execute_goal('Click "Publish post".')
        assert calls == ["outgoing"]
        assert agent._dispatch_action.call_count == int(allow and not changed)
        assert not any(s.startswith("Error") for s in states)
    finally:
        await agent.llm_client.close()


@pytest.mark.parametrize("value,open_menu,expected", [("Blue", False, 1), ("Red", False, 0), ("Blue", True, 0)])
async def test_verify_dropdown_before_invoking(value, open_menu, expected):
    from unittest.mock import Mock
    from freefall.agent.loop import AgentCallbacks, AgentController
    from freefall.input.monitor import HardwareSafetyMonitor
    from freefall.config import FreefallConfig
    from freefall.llm.client import ModelInfo

    window = SimpleNamespace(hwnd=14, rect=(0, 0, 900, 600), title="Appearance", process_name="fake.exe")
    combo = element(1, "Theme", "combo")
    combo.value = value
    item = element(2, "Blue", "item")
    button = element(3, "Apply")
    closed = UISnapshot(window, [combo, button])
    opened = UISnapshot(window, [combo, button, item])
    uia = Mock()
    uia.snapshot.side_effect = [closed, opened] + [opened if open_menu else closed] * 5
    states = []
    agent = AgentController(
        FreefallConfig(), Mock(), uia, Mock(), HardwareSafetyMonitor(),
        AgentCallbacks(on_state=lambda state, detail: states.append(detail)),
    )
    agent.llm_client._active_model = ModelInfo("test", False, "local")
    agent._dispatch_action = Mock(return_value=(True, "Sent"))
    try:
        await agent._execute_goal('Choose "Blue" from Theme, then click "Apply".')
        assert agent._dispatch_action.call_count == 2
        assert uia.invoke_button.call_count == expected
        assert states[-1] == ("Requested inputs sent" if expected else "Selection not verified")
    finally:
        await agent.llm_client.close()


async def test_scroll_waits_for_stationary_target(monkeypatch):
    from unittest.mock import Mock
    from freefall.agent.loop import AgentCallbacks, AgentController
    from freefall.agent.router import PerceptionBundle
    from freefall.input.monitor import HardwareSafetyMonitor
    from freefall.config import FreefallConfig
    from freefall.llm.client import ModelInfo

    monkeypatch.setattr("freefall.agent.loop.wait_for_ui_settle", Mock())
    window = SimpleNamespace(hwnd=14, rect=(0, 0, 900, 600), title="Reader", process_name="fake.exe")

    def frame(index):
        snap = UISnapshot(window, [element(index, "Continue")] if index else [])
        return PerceptionBundle("Tier 1 UIA", snap, None, None, 0, 0)

    agent = AgentController(FreefallConfig(), Mock(), Mock(), Mock(), HardwareSafetyMonitor(), AgentCallbacks())
    agent.llm_client._active_model = ModelInfo("test", False, "local")
    capture = Mock(side_effect=[frame(i) for i in (0, 1, 2, 2)])
    agent._router.capture_step = capture
    agent._dispatch_action = Mock(return_value=(True, "Sent"))
    try:
        await agent._execute_goal('Scroll down until you see "Continue", then click "Continue".')
        assert capture.call_count == 4
        assert agent._dispatch_action.call_count == 2
        assert agent._dispatch_action.call_args.args[0]["id"] == 2
    finally:
        await agent.llm_client.close()
