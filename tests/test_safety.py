"""Unit tests for pre-execution Confirm-Before-Fire safety guardrails."""

from freefall.agent.safety import assess_action_risk
from freefall.capture.uia import UIElement, UISnapshot
from freefall.config import SafetyConfig
from freefall.win32_utils import WindowInfo


def _make_snapshot(title: str, proc: str, elements: list[UIElement]) -> UISnapshot:
    return UISnapshot(
        window=WindowInfo(hwnd=1, title=title, process_name=proc, pid=100, rect=(0, 0, 1920, 1080)),
        elements=elements,
    )


def test_blocks_financial_button_via_id_and_spatial_hit():
    cfg = SafetyConfig()
    pay_btn = UIElement(
        id=1, role="btn", name="Pay Now $49.00", value="", rect=(800, 600, 960, 650), cx=880, cy=625
    )
    snap = _make_snapshot("Checkout - Stripe", "chrome.exe", [pay_btn])

    r1 = assess_action_risk({"op": "click_id", "id": 1}, snap, cfg)
    assert r1.requires_confirm is True
    assert r1.category == "financial"

    # Even raw pixel coordinate clicks inside that button get caught via spatial UIA hit-testing!
    r2 = assess_action_risk({"op": "click", "x": 850, "y": 620}, snap, cfg, resolved_xy=(850, 620))
    assert r2.requires_confirm is True
    assert r2.category == "financial"


def test_blocks_outgoing_send_and_ctrl_enter():
    cfg = SafetyConfig()
    send_btn = UIElement(id=2, role="btn", name="Send", value="", rect=(100, 100, 180, 130), cx=140, cy=115)
    snap = _make_snapshot("Compose - Gmail", "chrome.exe", [send_btn])

    r1 = assess_action_risk({"op": "click_id", "id": 2}, snap, cfg)
    assert r1.requires_confirm is True
    assert r1.category == "outgoing"

    r2 = assess_action_risk({"op": "hotkey", "keys": "ctrl+enter"}, snap, cfg)
    assert r2.requires_confirm is True
    assert r2.category == "outgoing"


def test_blocks_password_and_destructive_shell():
    cfg = SafetyConfig()
    pw = UIElement(
        id=1,
        role="input",
        name="Account Password",
        value="",
        rect=(200, 200, 500, 240),
        cx=350,
        cy=220,
        is_password=True,
        is_focused=True,
    )
    snap_pw = _make_snapshot("Login", "chrome.exe", [pw])
    r_pw = assess_action_risk({"op": "type_id", "id": 1, "text": "secret"}, snap_pw, cfg)
    assert r_pw.requires_confirm is True
    assert r_pw.category == "credentials"

    snap_sh = _make_snapshot("Windows PowerShell", "powershell.exe", [])
    r_sh = assess_action_risk({"op": "type", "text": "Remove-Item C:\\foo -Recurse", "enter": True}, snap_sh, cfg)
    assert r_sh.requires_confirm is True
    assert r_sh.category == "shell"


def test_allows_safe_actions():
    cfg = SafetyConfig()
    search = UIElement(id=1, role="input", name="Search", value="", rect=(100, 50, 500, 90), cx=300, cy=70)
    snap = _make_snapshot("Google Chrome", "chrome.exe", [search])

    r1 = assess_action_risk({"op": "type_id", "id": 1, "text": "weather today", "enter": True}, snap, cfg)
    assert r1.requires_confirm is False

    r2 = assess_action_risk({"op": "open_app", "name": "notepad"}, snap, cfg)
    assert r2.requires_confirm is False
