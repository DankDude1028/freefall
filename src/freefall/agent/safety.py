"""Pre-execution safety classifier enforcing Confirm-Before-Fire guardrails on high-risk actions."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from freefall.capture.uia import UIElement, UISnapshot
from freefall.config import SafetyConfig

FINANCIAL_RE = re.compile(
    r"\b(pay|pay now|buy|buy now|purchase|checkout|place order|confirm order|complete order|"
    r"transfer|send money|wire|donate|subscribe|authorize payment|charge card|submit payment)\b",
    re.IGNORECASE,
)

OUTGOING_RE = re.compile(
    r"\b(send|post|publish|tweet|reply|send email|send message|broadcast|share publicly|submit form)\b",
    re.IGNORECASE,
)

DESTRUCTIVE_RE = re.compile(
    r"\b(delete|remove permanently|empty recycle|format drive|erase|wipe|uninstall|"
    r"reset pc|factory reset|destroy|terminate|shut down|shutdown|restart pc|drop table|drop database)\b",
    re.IGNORECASE,
)

DANGEROUS_SHELL_RE = re.compile(
    r"(\brm\s+-rf\b|\bdel\s+/[fsq]|\bremove-item\b.*-recurse|\bformat\s+[a-z]:|\bdiskpart\b|"
    r"\breg\s+delete\b|\bshutdown\b|\bbcdedit\b|\bstop-computer\b|\bclear-disk\b)",
    re.IGNORECASE,
)

OUTGOING_APP_HINTS = (
    "mail",
    "outlook",
    "gmail",
    "slack",
    "discord",
    "teams",
    "messages",
    "whatsapp",
    "telegram",
    "twitter",
    "x.com",
    "linkedin",
    "facebook",
    "instagram",
    "reddit",
)

TERMINAL_PROCESS_HINTS = (
    "powershell",
    "pwsh",
    "cmd.exe",
    "windowsterminal",
    "wt.exe",
    "bash",
    "mintty",
)


@dataclass(slots=True)
class RiskAssessment:
    requires_confirm: bool
    category: str = ""
    reason: str = ""
    target_rect: tuple[int, int, int, int] | None = None
    action_summary: str = ""


def _hit_test_element(snapshot: UISnapshot | None, x: int, y: int) -> UIElement | None:
    if snapshot is None:
        return None
    best: UIElement | None = None
    best_area = 10**12
    for el in snapshot.elements:
        l, t, r, b = el.rect
        if l <= x <= r and t <= y <= b:
            area = max(1, (r - l) * (b - t))
            if area < best_area:
                best = el
                best_area = area
    return best


def summarize_action(action: dict[str, Any], target: UIElement | None = None) -> str:
    op = action.get("op", "")
    if op in ("click_id", "type_id") and target is not None:
        label = target.name or target.automation_id or f"#{target.id}"
        if op == "type_id":
            txt = str(action.get("text", ""))
            preview = "[masked]" if target.is_password else txt[:96].replace("\n", "\\n") + ("…" if len(txt) > 96 else "")
            note = f'Type "{preview}" into [{target.role}] "{label}"'
            return note + (" + Enter" if action.get("enter") else "")
        kind = "Right-click" if action.get("button") == "right" else "Double-click" if action.get("clicks") == 2 else "Click"
        return f'{kind} #{target.id} [{target.role}] "{label}"'
    if op == "click":
        if target and target.name:
            return f'Click "{target.name}" at ({action.get("x")},{action.get("y")})'
        return f'Click ({action.get("x")},{action.get("y")})'
    if op == "type":
        txt = str(action.get("text", ""))
        preview = txt[:96].replace("\n", "\\n") + ("…" if len(txt) > 96 else "")
        return f'Type "{preview}"' + (" + Enter" if action.get("enter") else "")
    if op == "hotkey":
        return f'Hotkey {action.get("keys", "")}'
    if op == "key":
        return f'Key {action.get("key", "")}'
    if op == "open_app":
        return f'Launch {action.get("name", "")}'
    if op == "open_url":
        return f'Open {action.get("url", "")}'
    if op == "focus_window":
        return f'Focus "{action.get("query", "")}"'
    return f"{op} {action}"


def assess_action_risk(
    action: dict[str, Any],
    snapshot: UISnapshot | None,
    cfg: SafetyConfig,
    resolved_xy: tuple[int, int] | None = None,
) -> RiskAssessment:
    """Inspect action + UIA target + active window and decide whether user confirmation is required."""
    op = str(action.get("op", "")).lower()
    if not cfg.confirm_high_risk or op in ("say", "done", "ask", "annotate", "look", "wait", "focus_window"):
        return RiskAssessment(requires_confirm=False, action_summary=summarize_action(action))

    categories = {c.lower() for c in cfg.confirm_categories}

    target: UIElement | None = None
    if snapshot is not None:
        if op in ("click_id", "type_id") and "id" in action:
            try:
                target = snapshot.get_by_id(int(action["id"]))
            except Exception:
                target = None
        elif op == "click" and resolved_xy is not None:
            target = _hit_test_element(snapshot, resolved_xy[0], resolved_xy[1])
        elif op in ("type", "key", "hotkey"):
            for el in snapshot.elements:
                if el.is_focused:
                    target = el
                    break

    win_title = snapshot.window.title if (snapshot and snapshot.window) else ""
    proc_name = snapshot.window.process_name.lower() if (snapshot and snapshot.window) else ""
    target_label = f"{target.name} {target.automation_id}".strip() if target else ""
    target_rect = target.rect if target else None
    summary = summarize_action(action, target)

    # 1. Credentials / Password field guard
    if "credentials" in categories and target is not None:
        if target.is_password or "password" in target_label.lower() or "passcode" in target_label.lower():
            if op in ("type", "type_id", "hotkey"):
                return RiskAssessment(
                    requires_confirm=True,
                    category="credentials",
                    reason="Interacting with a password / credential field",
                    target_rect=target_rect,
                    action_summary=summary,
                )

    # 2. Financial / Checkout guard
    if "financial" in categories and op in ("click", "click_id", "type_id", "key", "hotkey"):
        if target_label and FINANCIAL_RE.search(target_label):
            return RiskAssessment(
                requires_confirm=True,
                category="financial",
                reason=f'High-risk financial action on "{target.name or target_label}"',
                target_rect=target_rect,
                action_summary=summary,
            )

    # 3. Destructive UI / Key guard
    if "destructive" in categories:
        is_canvas_tool_only = (
            target is not None
            and target.role == "region"
            and target.name.strip().lower() in ("delete", "erase", "eraser")
        )
        if target_label and DESTRUCTIVE_RE.search(target_label) and op in ("click", "click_id") and not is_canvas_tool_only:
            return RiskAssessment(
                requires_confirm=True,
                category="destructive",
                reason=f'Destructive action on "{target.name or target_label}"',
                target_rect=target_rect,
                action_summary=summary,
            )
        if op == "hotkey" and str(action.get("keys", "")).lower().replace(" ", "") in ("shift+delete", "shift+del"):
            return RiskAssessment(
                requires_confirm=True,
                category="destructive",
                reason="Permanent file deletion hotkey (Shift+Delete)",
                target_rect=target_rect,
                action_summary=summary,
            )

    # 4. Outgoing communications guard (Send / Post / Publish / Ctrl+Enter in messaging apps)
    if "outgoing" in categories:
        in_comm_app = any(h in win_title.lower() or h in proc_name for h in OUTGOING_APP_HINTS)
        if target_label and OUTGOING_RE.search(target_label) and op in ("click", "click_id"):
            return RiskAssessment(
                requires_confirm=True,
                category="outgoing",
                reason=f'Outgoing message/post action: "{target.name or target_label}"',
                target_rect=target_rect,
                action_summary=summary,
            )
        if in_comm_app and op == "hotkey" and str(action.get("keys", "")).lower() in ("ctrl+enter", "ctrl+return"):
            return RiskAssessment(
                requires_confirm=True,
                category="outgoing",
                reason=f'Sending message via Ctrl+Enter in "{win_title}"',
                target_rect=target_rect,
                action_summary=summary,
            )

    # 5. Terminal / Shell destructive command guard
    if "shell" in categories:
        in_terminal = any(h in proc_name for h in TERMINAL_PROCESS_HINTS)
        typed = str(action.get("text", ""))
        if typed and DANGEROUS_SHELL_RE.search(typed):
            return RiskAssessment(
                requires_confirm=True,
                category="shell",
                reason="Potentially destructive shell/system command detected",
                target_rect=target_rect,
                action_summary=summary,
            )
        if in_terminal and op in ("type", "type_id") and action.get("enter") and len(typed.strip()) > 0:
            if any(kw in typed.lower() for kw in ("rm ", "del ", "rmdir", "remove-item", "reg ", "netsh", "sc ")):
                return RiskAssessment(
                    requires_confirm=True,
                    category="shell",
                    reason=f'Running system-modifying command in {proc_name}',
                    target_rect=target_rect,
                    action_summary=summary,
                )

    return RiskAssessment(requires_confirm=False, action_summary=summary)
