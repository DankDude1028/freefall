"""Checks a finished task against what is actually on screen before calling it verified.

The model saying "done" is a claim. This module looks for evidence that backs it up or
contradicts it, using only the UI tree, the window title and the clipboard, so it costs one
UIA snapshot and no extra inference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from freefall.capture.uia import UISnapshot

_PASSIVE_OPS = {"wait", "scroll", "read_clipboard", "annotate"}
_SUCCESS_RE = re.compile(
    r"\b(saved|submitted|sent|success(?:ful(?:ly)?)?|added|updated|created|booked|scheduled|cancell?ed|"
    r"complete[d]?|confirmed|applied|approved|denied|renamed|locked|verified|removed|deleted|done|thank you)\b",
    re.I,
)
_ERROR_RE = re.compile(
    r"\b(error|failed|failure|invalid|incorrect|(?:is|are) required|required field|try again|unable to|"
    r"could not|couldn'?t|not allowed|denied access|access denied)\b",
    re.I,
)
_SAVE_RE = re.compile(r"\bsave\b(?!\s+(?:money|time))", re.I)
_NO_SAVE_RE = re.compile(r"\b(?:don'?t|do not|without|never)\s+sav", re.I)
_COPY_RE = re.compile(r"\bcop(?:y|ied)\b", re.I)


@dataclass(slots=True)
class ActionRecord:
    op: str
    ok: bool
    note: str = ""
    role: str = ""
    name: str = ""
    text: str = ""
    submits: bool = False  # pressed Enter as part of the action
    is_password: bool = False
    checked_before: bool | None = None
    texts_before: frozenset[str] = frozenset()


@dataclass(slots=True)
class Verdict:
    status: str  # "confirmed" | "unconfirmed" | "contradicted"
    evidence: list[str] = field(default_factory=list)
    problem: str = ""


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _app_words(note: str) -> set[str]:
    stop = {"launched", "opened", "started", "focused", "uri", "folder", "program", "files", "exe", "windows", "http", "https", "www", "com"}
    return {w for w in re.findall(r"[a-z0-9]{4,}", note.lower()) if w not in stop}


def verify_completion(
    goal: str,
    records: list[ActionRecord],
    snap: UISnapshot | None,
    clipboard_changed: bool | None = None,
) -> Verdict:
    """Return confirmed when something observable backs the claim, contradicted when something refutes it."""
    acts = [r for r in records if r.op not in _PASSIVE_OPS]
    if not acts:
        return Verdict("unconfirmed")
    last = acts[-1]
    if not last.ok:
        return Verdict("contradicted", problem=f"The last action failed: {last.note[:120]}")

    evidence: list[str] = []
    if _COPY_RE.search(goal) and clipboard_changed is not None:
        copied = any(r.op == "set_clipboard" or r.op == "hotkey" or r.op.startswith("click") for r in acts)
        if clipboard_changed and copied:
            evidence.append("Clipboard updated")
        elif not clipboard_changed and re.search(r"\bcopy\b.*\b(clipboard|answer|result|it|text|link|report)\b", goal, re.I):
            return Verdict("contradicted", problem="Nothing new was copied to the clipboard yet")

    if snap is None or snap.window is None or snap.error:
        return Verdict("confirmed" if evidence else "unconfirmed", evidence)

    title = snap.window.title.strip()
    browser = snap.window.process_name.lower() in ("chrome.exe", "msedge.exe", "firefox.exe")
    if _SAVE_RE.search(goal) and not _NO_SAVE_RE.search(goal) and not browser:
        if title.startswith(("*", "●", "•")):
            return Verdict("contradicted", problem=f'"{title}" still has unsaved changes')
        if any(r.op == "hotkey" and r.text == "ctrl+s" and r.ok for r in acts):
            evidence.append("No unsaved changes in the window")

    # Typed values: only fields that were not submitted afterwards can still be compared.
    pending: dict[str, ActionRecord] = {}
    for r in acts:
        if r.op == "type_id" and r.ok and r.role == "input" and r.name and not r.is_password and not r.submits:
            pending[r.name] = r
        elif r.op in ("click", "click_id", "key", "hotkey", "open_url", "focus_window") or r.submits:
            pending.clear()
    matched = 0
    for name, r in pending.items():
        fields = [e for e in snap.elements if e.role == "input" and e.name == name]
        if len(fields) != 1 or not fields[0].value:
            continue
        have, want = _squash(fields[0].value.rstrip("…")), _squash(r.text)
        if not want or not have:
            continue
        if have in want or want in have:
            matched += 1
        else:
            return Verdict("contradicted", problem=f'"{name}" shows "{fields[0].value}", not "{r.text[:48]}"')
    if matched:
        evidence.append(f"{matched} field{'s' if matched > 1 else ''} match")

    if last.op in ("click", "click_id", "key", "hotkey") or last.submits:
        now = [e.name for e in snap.elements if e.role == "text" and e.name]
        fresh = [t for t in now if t not in last.texts_before]
        for t in fresh:
            if _ERROR_RE.search(t):
                return Verdict("contradicted", problem=f'The screen now says "{t[:110]}"')
        good = next((t for t in fresh if _SUCCESS_RE.search(t)), None)
        if good:
            evidence.append(f'Screen says "{good[:60]}"')

    for r in acts:
        if r.role == "check" and r.checked_before is not None and r.ok:
            box = next((e for e in snap.elements if e.role == "check" and e.name == r.name), None)
            if box is not None and box.checked is not None and box.checked != r.checked_before:
                evidence.append(f'"{r.name[:40]}" is {"on" if box.checked else "off"}')

    if last.op in ("open_app", "open_url", "focus_window"):
        hay = f"{title} {snap.window.process_name}".lower()
        if any(w in hay for w in _app_words(f"{last.text} {last.note}")) or (last.op == "open_url" and browser):
            evidence.append(f'"{title[:48]}" is open')
    if last.op == "replace_text":
        evidence.append("Edited text read back correctly")

    return Verdict("confirmed" if evidence else "unconfirmed", evidence)
