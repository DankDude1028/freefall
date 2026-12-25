"""Speculative 'Act-As-You-Speak' voice clause dispatcher (strictly safe, reversible Tier-0 ops only).

While the user is still speaking (partial Whisper transcripts every ~280ms), this module
detects completed safe navigation clauses such as:
  - "open Google Chrome and..."  -> {"op": "open_app", "name": "chrome"}
  - "go to YouTube and..."       -> {"op": "open_url", "url": "https://www.youtube.com"}
  - "switch to Spotify and..."   -> {"op": "focus_window", "query": "spotify"}

Safety invariant: NEVER speculatively emits clicks, typing, hotkeys, closes, deletes,
sends, or purchases while speech is still in progress.
"""

from __future__ import annotations

import re
import threading
from typing import Any

# Hard safety blocker: if the partial utterance mentions any mutating/risky verb, negation,
# hypothetical, or mid-speech self-correction, pause speculation until final transcript.
_UNSAFE_SPEC_RE = re.compile(
    r"\b(delete|remove|wipe|erase|pay|buy|purchase|checkout|send|post|publish|tweet|"
    r"close|quit|exit|shut\s*down|restart|kill|cancel|never\s*mind|stop|abort|forget it|"
    r"don'?t|do\s+not|never|actually|wait\s+no|instead|if\s+i|if\s+we|should\s+i|would\s+you)\b",
    re.IGNORECASE,
)

# "How do I open Chrome?" and "I tried to open Chrome" mention an app without asking for it.
_NOT_A_COMMAND_RE = re.compile(
    r"^\W*(?:(?:hey|so|ok|okay|um|uh|and|well)\W+)*(?:how|what|why|where|when|which|who|did|do|does|is|are|was|were|has|have|had)\b|"
    r"\b(?:i|we|he|she|they|it)(?:'?(?:ve|d|m|s|re))?\s+(?:\w+\s+)?(?:tried|try|can'?t|couldn'?t|could not|cannot|was|were|had|have|used|keeps?|always|"
    r"already|might|may)\b|\b(?:show|tell|teach)\s+me\s+(?:how|where)\b",
    re.IGNORECASE,
)

# Immediate clause boundary right after the matched app/site name
_IMMEDIATE_BOUNDARY_RE = re.compile(
    r"^\s*(?:,|\band\b|\bthen\b|\bgo\s+to\b|\bplay\b|\bsearch\b|\bfind\b|\bcheck\b|\bshow\b|\bwatch\b|\blook\b|\btype\b)",
    re.IGNORECASE,
)

KNOWN_APPS: dict[str, str] = {
    "google chrome": "chrome",
    "chrome": "chrome",
    "microsoft edge": "edge",
    "edge": "edge",
    "firefox": "firefox",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "spotify": "spotify",
    "discord": "discord",
    "slack": "slack",
    "claude": "claude",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "file explorer": "explorer",
    "explorer": "explorer",
    "settings": "settings",
    "terminal": "terminal",
    "powershell": "powershell",
    "paint": "paint",
    "downloads": "downloads",
    "documents": "documents",
}

KNOWN_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "you tube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "twitch": "https://www.twitch.tv",
    "amazon": "https://www.amazon.com",
    "wikipedia": "https://www.wikipedia.org",
    "chatgpt": "https://chatgpt.com",
    "google maps": "https://maps.google.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com",
    "x.com": "https://x.com",
}

_APP_KEYS_SORTED = sorted(KNOWN_APPS.keys(), key=len, reverse=True)
_SITE_KEYS_SORTED = sorted(KNOWN_SITES.keys(), key=len, reverse=True)

_OPEN_APP_RE = re.compile(
    r"\b(?:open|launch|start|pull\s+up)\s+(?:up\s+)?("
    + "|".join(re.escape(k) for k in _APP_KEYS_SORTED)
    + r")\b",
    re.IGNORECASE,
)

_OPEN_SITE_RE = re.compile(
    r"\b(?:go\s+to|open|pull\s+up|visit|head\s+to|navigate\s+to)\s+(?:the\s+)?("
    + "|".join(re.escape(k) for k in _SITE_KEYS_SORTED)
    + r")\b",
    re.IGNORECASE,
)

_FOCUS_APP_RE = re.compile(
    r"\b(?:switch\s+to|focus|bring\s+up)\s+("
    + "|".join(re.escape(k) for k in _APP_KEYS_SORTED)
    + r")\b",
    re.IGNORECASE,
)


class SpeculativeClauseDispatcher:
    """Tracks live partial voice transcripts and emits safe Tier-0 actions mid-utterance."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fired_keys: set[str] = set()
        self._seen_counts: dict[str, int] = {}
        self._executed_notes: list[str] = []

    def reset(self) -> list[str]:
        """Reset state at utterance start/end and return the notes of pre-executed actions."""
        with self._lock:
            notes = list(self._executed_notes)
            self._fired_keys.clear()
            self._seen_counts.clear()
            self._executed_notes.clear()
            return notes

    def consume_notes(self) -> list[str]:
        with self._lock:
            notes = list(self._executed_notes)
            self._executed_notes.clear()
            return notes

    def record_executed(self, note: str) -> None:
        with self._lock:
            if note and note not in self._executed_notes:
                self._executed_notes.append(note)

    def feed_partial(self, partial_text: str) -> list[dict[str, Any]]:
        """Inspect a partial live transcript and return newly ready safe Tier-0 actions in spoken order."""
        text = (partial_text or "").strip()
        if len(text) < 8 or _UNSAFE_SPEC_RE.search(text) or _NOT_A_COMMAND_RE.search(text):
            return []

        # Collect candidates in spoken order: (char_pos, key, action, has_immediate_boundary)
        raw_candidates: list[tuple[int, str, dict[str, Any], bool]] = []

        # 1. Safe open_url (check before generic open_app when a site like "open YouTube" is named)
        for m in _OPEN_SITE_RE.finditer(text):
            site_key = m.group(1).lower()
            tail = text[m.end():]
            # Never hijack "open Google Chrome" as "open google.com"
            if site_key == "google" and re.match(r"^\s*(?:chrome|maps|docs|sheets|slides|drive|calendar|meet)\b", tail, re.I):
                continue
            has_boundary = bool(_IMMEDIATE_BOUNDARY_RE.search(tail))
            url = KNOWN_SITES[site_key]
            act: dict[str, Any] = {"op": "open_url", "url": url}
            # Associate preferred browser only from text spoken BEFORE this site mention
            prefix_low = text[:m.start()].lower()
            for b_key in ("chrome", "edge", "firefox"):
                if b_key in prefix_low:
                    act["prefer_browser"] = b_key
                    break
            raw_candidates.append((m.start(), f"open_url:{url}", act, has_boundary))

        # 2. Safe open_app (e.g. "open Google Chrome and go to YouTube...")
        for m in _OPEN_APP_RE.finditer(text):
            app_key = m.group(1).lower()
            tail = text[m.end():]
            has_boundary = bool(_IMMEDIATE_BOUNDARY_RE.search(tail))
            canonical = KNOWN_APPS[app_key]
            # If a web URL is already ready in the SAME partial frame after naming Chrome/Edge/Firefox,
            # open_url(prefer_browser=...) launches the browser directly on the target URL without a blank tab!
            if canonical in ("chrome", "edge", "firefox") and any(c[1].startswith("open_url:") for c in raw_candidates):
                continue
            # Browsers ("open Google Chrome, ...") are almost always followed within 400ms by "go to <site>".
            # Require 2 stable partial frames before launching a bare browser window so "open Chrome, go to YouTube"
            # fires ONE direct open_url(..., prefer_browser="chrome") without a blank startup window stealing focus!
            if canonical in ("chrome", "edge", "firefox"):
                has_boundary = False
            raw_candidates.append((m.start(), f"open_app:{canonical}", {"op": "open_app", "name": canonical}, has_boundary))

        # 3. Safe focus_window
        for m in _FOCUS_APP_RE.finditer(text):
            app_key = m.group(1).lower()
            tail = text[m.end():]
            has_boundary = bool(_IMMEDIATE_BOUNDARY_RE.search(tail))
            canonical = KNOWN_APPS[app_key]
            raw_candidates.append((m.start(), f"focus_window:{canonical}", {"op": "focus_window", "query": canonical}, has_boundary))

        raw_candidates.sort(key=lambda item: item[0])
        present_keys = {key for _, key, _, _ in raw_candidates}

        ready: list[dict[str, Any]] = []
        with self._lock:
            # Consecutive stability: reset streak for any key that disappeared from the latest partial
            for k in list(self._seen_counts.keys()):
                if k not in present_keys:
                    self._seen_counts.pop(k, None)
            for _, key, action, has_boundary in raw_candidates:
                if key in self._fired_keys:
                    continue
                self._seen_counts[key] = self._seen_counts.get(key, 0) + 1
                # Fire immediately if a clear immediate clause boundary followed ("open Chrome,"),
                # or after 2 consecutive stable preview frames (~560ms)
                if has_boundary or self._seen_counts[key] >= 2:
                    self._fired_keys.add(key)
                    ready.append(action)
        return ready
