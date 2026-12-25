"""Pre-execution safety classifier: decides which actions must wait for the user's approval.

The rule is about consequences, not about which input device carries them. Pressing Enter in a
chat box sends exactly like clicking Send, so both go through the same checks.
"""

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

# Narrower set: wording that only appears on a control which commits money.
PAYMENT_COMMIT_RE = re.compile(
    r"\b(pay now|pay \W?\d|buy now|place (?:your )?order|confirm (?:order|payment|purchase)|complete (?:order|purchase)|"
    r"submit payment|authorize payment|send money|confirm transfer)",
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

# Commands that only read. Any chaining, redirection or substitution character disqualifies them.
READ_ONLY_SHELL_RE = re.compile(
    r"^\s*(?:dir|ls|cd|pwd|cls|clear|echo|type|cat|tree|whoami|hostname|ipconfig|systeminfo|ver|where|which|"
    r"get-(?:childitem|content|location|process|service|date|help|command|item)|"
    r"git\s+(?:status|log|diff|show|branch|remote\s+-v)|"
    r"(?:python|node|npm|git|uv|pip|dotnet|java)\s+(?:--version|-v|-V))"
    r"(?:\s[^;&|<>`$(){}\r\n]*)?$",
    re.IGNORECASE,
)

MAIL_HINTS = ("mail", "outlook", "thunderbird")
# Apps where Enter in the composer sends immediately.
CHAT_HINTS = (
    "slack", "discord", "teams", "messages", "messenger", "whatsapp", "telegram", "signal",
    "twitter", "x.com", "linkedin", "facebook", "instagram", "reddit",
)
OUTGOING_APP_HINTS = MAIL_HINTS + CHAT_HINTS

TERMINAL_PROCESS_HINTS = ("powershell", "pwsh", "cmd.exe", "windowsterminal", "wt.exe", "bash", "mintty")

SEARCH_FIELD_RE = re.compile(
    r"\b(search|find|filter|address|url|query|jump to|go to|look up|quick switcher)\b", re.IGNORECASE
)
TRASH_RE = re.compile(r"\b(recycle bin|trash|bin)\b", re.IGNORECASE)
SCRIPT_LAUNCH_RE = re.compile(r"[\\/]|\.(?:bat|cmd|ps1|vbs|vbe|js|jse|wsf|msi|reg|com|scr|hta|cpl)$", re.IGNORECASE)
SYSTEM_COMMANDS = {
    "logoff", "shutdown", "format", "diskpart", "bcdedit", "rundll32", "regsvr32", "mshta",
    "wscript", "cscript", "cipher", "vssadmin", "wmic", "schtasks", "takeown", "icacls",
}

_ENTER = {"enter", "return"}
_TEXT_ROLES = ("input", "doc", "combo")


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
    if op == "replace_text":
        return f'Replace "{str(action.get("find", ""))[:48]}" with "{str(action.get("replace", ""))[:48]}"'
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


def _chord(action: dict[str, Any]) -> str:
    """Normalized key chord ('ctrl+enter') for key/hotkey actions, else ''."""
    op = action.get("op")
    raw = action.get("keys", action.get("key", "")) if op in ("key", "hotkey") else ""
    parts = [p.strip().lower() for p in str(raw).replace("-", "+").split("+") if p.strip()]
    alias = {"return": "enter", "del": "delete", "control": "ctrl"}
    return "+".join(alias.get(p, p) for p in parts)


def _is_terminal(title: str, proc: str, target: UIElement | None) -> bool:
    if any(h in proc for h in TERMINAL_PROCESS_HINTS):
        return True
    if proc == "explorer.exe" and title.strip().lower() == "run":
        return True  # Win+R box
    return bool(target and target.role in _TEXT_ROLES and re.search(r"\bterminal\b", target.name, re.I))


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
            except (TypeError, ValueError):
                target = None
        elif op == "click" and resolved_xy is not None:
            target = _hit_test_element(snapshot, resolved_xy[0], resolved_xy[1])
        elif op in ("type", "key", "hotkey"):
            target = next((el for el in snapshot.elements if el.is_focused), None)

    window = snapshot.window if snapshot else None
    win_title = window.title if window else ""
    title_low = win_title.lower()
    proc_name = window.process_name.lower() if window else ""
    target_label = f"{target.name} {target.automation_id}".strip() if target else ""
    target_name = (target.name or target_label) if target else ""
    target_rect = target.rect if target else None
    summary = summarize_action(action, target)

    def confirm(category: str, reason: str) -> RiskAssessment:
        return RiskAssessment(True, category, reason, target_rect, summary)

    chord = _chord(action)
    typed = str(action.get("text", "")) if op in ("type", "type_id") else ""
    presses_enter = chord == "enter" or bool(typed or op in ("type", "type_id")) and bool(action.get("enter"))
    on_button = bool(target and target.role not in _TEXT_ROLES)
    clicks = op in ("click", "click_id")
    # A focused button fires on Enter or Space exactly as if it had been clicked.
    activates = clicks or (on_button and chord in ("enter", "space"))
    in_search = bool(target and SEARCH_FIELD_RE.search(target_label))
    in_chat = any(h in title_low or h in proc_name for h in CHAT_HINTS)
    in_mail = any(h in title_low or h in proc_name for h in MAIL_HINTS)

    # 1. Credentials
    if "credentials" in categories and target is not None and op in ("type", "type_id", "hotkey"):
        low = target_label.lower()
        if target.is_password or "password" in low or "passcode" in low:
            return confirm("credentials", "This is a password field")

    # 2. Money
    if "financial" in categories:
        if (activates or op == "type_id") and target_label and FINANCIAL_RE.search(target_label):
            return confirm("financial", f'"{target_name}" may spend or move money')
        if presses_enter and not on_button and not in_search and snapshot is not None:
            commit = next(
                (e for e in snapshot.elements if e.role in ("btn", "split") and PAYMENT_COMMIT_RE.search(e.name)), None
            )
            if commit is not None:
                return confirm("financial", f'Enter here may trigger "{commit.name}"')
        if op == "click" and (target is None or not target.name or target.role == "doc") and snapshot is not None:
            # The control has no readable name, so judge by what the screen says.
            seen = [win_title] + [e.name for e in snapshot.elements if e.role in ("text", "btn", "region")]
            if any(PAYMENT_COMMIT_RE.search(s) for s in seen):
                return confirm("financial", "Unlabelled click on a payment screen")

    # 3. Deleting
    if "destructive" in categories:
        is_canvas_tool_only = (
            target is not None
            and target.role == "region"
            and target.name.strip().lower() in ("delete", "erase", "eraser")
        )
        if activates and target_label and DESTRUCTIVE_RE.search(target_label) and not is_canvas_tool_only:
            return confirm("destructive", f'"{target_name}" may delete something')
        if chord == "shift+delete":
            return confirm("destructive", "Shift+Delete skips the Recycle Bin")
        if chord in ("delete", "ctrl+d") and not (target and target.role in _TEXT_ROLES):
            holds_items = target is not None and target.role in ("item", "tree", "cell")
            if (chord == "delete" and (holds_items or in_mail)) or proc_name == "explorer.exe":
                what = f'"{target_name}"' if target_name else "the current selection"
                return confirm("destructive", f"This deletes {what}")
        if op == "drag" and snapshot is not None and not action.get("normalized", True):
            drop = _hit_test_element(snapshot, int(action.get("x2", -1)), int(action.get("y2", -1)))
            if drop is not None and TRASH_RE.search(drop.name):
                return confirm("destructive", f'This drops the item into "{drop.name}"')

    # 4. Messages leaving the machine
    if "outgoing" in categories:
        if activates and target_label and OUTGOING_RE.search(target_label):
            return confirm("outgoing", f'"{target_name}" sends or publishes')
        if (in_chat or in_mail) and chord == "ctrl+enter":
            return confirm("outgoing", f'This sends a message in "{win_title}"')
        # In chat apps Enter sends, and so does every line break typed as a key press.
        if in_chat and not in_search and not on_button and (presses_enter or "\n" in typed):
            return confirm("outgoing", f'This sends a message in "{win_title}"')

    # 5. Commands
    if "shell" in categories:
        if typed and DANGEROUS_SHELL_RE.search(typed):
            return confirm("shell", "This looks like a destructive system command")
        if _is_terminal(win_title, proc_name, target):
            runs = presses_enter or "\n" in typed or "\r" in typed
            if typed and runs and not READ_ONLY_SHELL_RE.match(typed.strip("\r\n")):
                return confirm("shell", "This runs a command")
            if not typed and (presses_enter or chord in ("ctrl+v", "shift+insert", "ctrl+shift+v")):
                return confirm("shell", "This runs or pastes into a terminal")
        if op == "open_app":
            name = str(action.get("name", "")).strip()
            stem = re.sub(r"\.exe$", "", name.lower())
            if SCRIPT_LAUNCH_RE.search(name) or stem in SYSTEM_COMMANDS:
                return confirm("shell", f'"{name}" is a program or script path, not an installed app name')

    return RiskAssessment(requires_confirm=False, action_summary=summary)
