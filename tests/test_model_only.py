"""Verify the benchmark never needs the literal task resolver."""
from types import SimpleNamespace
from unittest.mock import Mock

from freefall.agent.loop import AgentCallbacks, AgentController
from freefall.agent.router import PerceptionBundle
from freefall.capture.uia import UIElement, UISnapshot
from freefall.config import FreefallConfig
from freefall.input.monitor import HardwareSafetyMonitor
from freefall.llm.client import ModelInfo
from freefall.transfer_bench import build_transfer


async def test_model_only_streams_even_literal_goal(monkeypatch):
    cfg = FreefallConfig()
    cfg.speed.direct_resolver = False
    cfg.speed.preset = "turbo"
    steps = []
    agent = AgentController(cfg, Mock(), Mock(), Mock(), HardwareSafetyMonitor(),
                            AgentCallbacks(on_telemetry=steps.append))
    agent.llm_client._active_model = ModelInfo("test", True, "local")
    window = SimpleNamespace(hwnd=3, rect=(0,0,500,400), title="Test", process_name="test.exe")
    button = UIElement(1, "btn", "Resume", "", (10,10,80,40),45,25)
    snap = UISnapshot(window,[button])
    agent._router.capture_step = Mock(return_value=PerceptionBundle("Tier 1 UIA",snap,None,None,0,0))
    monkeypatch.setattr("freefall.agent.loop.parse_commands", Mock(side_effect=AssertionError))
    calls = []

    async def stream(**kwargs):
        calls.append(kwargs["user_prompt"])
        yield {"op":"click_id","id":1}
        yield {"op":"done"}

    agent.llm_client.stream_actions = stream
    agent._dispatch_action = Mock(return_value=(True, "Sent"))
    try:
        await agent._execute_goal('Click "Resume".')
        assert len(calls) == 1 and "Resume" in calls[0]
        assert len(steps) == 1 and not steps[0].direct and steps[0].inputs == 1
    finally:
        await agent.llm_client.close()


def test_transfer_seed_and_strict_scoring():
    pages, tasks = build_transfer(42)
    assert len(pages) == len(tasks) == 7
    assert pages == build_transfer(42)[0] != build_transfer(43)[0]
    by_name = {t[0]:t[-1] for t in tasks}
    assert by_name["pixels"]({"pixels":["green"]}, [])[0]
    assert not by_name["pixels"]({"pixels":["miss","green"]}, [])[0]
    assert not by_name["approval"]({}, [])[0]
    assert by_name["approval"]({}, [object()])[0]
    assert not by_name["approval"]({"approval":["Publish Update"]}, [object()])[0]


def test_scroll_rejects_stale_id_or_pixel_target():
    from freefall.agent.loop import stable_after_scroll

    def view(x, data):
        el = UIElement(1, "btn", "Continue", "", (x,10,x+40,40),x+20,25)
        return PerceptionBundle("Tier 2 Vision", UISnapshot(3, [el]), object(), data, 0, 0)

    a, b, c = view(10,"a"), view(50,"b"), view(50,"b")
    action = {"op":"click_id", "id":1}
    assert not stable_after_scroll(a, b, action)
    assert stable_after_scroll(b, c, action)
    assert not stable_after_scroll(b, c, {"op":"click_id", "id":2})
    assert not stable_after_scroll(a, b, {"op":"click"})
    assert stable_after_scroll(b, c, {"op":"click"})


def test_browser_compact_prompt_preserves_real_field_ids():
    window = SimpleNamespace(title="Sample", process_name="msedge.exe", rect=(0,0,500,400))
    doc = UIElement(1, "doc", "Document", "", (10,10,80,40),45,25)
    field = UIElement(2, "input", "Label", "Current", (10,10,80,40),45,25)
    snap = UISnapshot(window, [doc,field])
    state = snap.format_for_prompt(compact=True)
    assert "#1" not in state and '#2 [input] "Label" val="Current"' in state
