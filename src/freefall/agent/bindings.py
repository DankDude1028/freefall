"""Structured Entity Reference Registry binding conversational references ("it", "that tab") to real desktop objects."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import time


@dataclass(slots=True)
class EntityRef:
    entity_id: str
    kind: str  # "browser_tab" | "window" | "app"
    hwnd: int
    process_name: str
    title: str
    url: str = ""
    created_by_agent: bool = False
    updated_at: float = field(default_factory=time.perf_counter)

    def short_label(self) -> str:
        proc = self.process_name.replace(".exe", "")
        t = self.title[:44] + ("…" if len(self.title) > 44 else "")
        return f"{proc} › {t}" if t else proc


class EntityRegistry:
    """Tracks windows & browser tabs touched across a session so follow-ups resolve reliably."""

    def __init__(self, maxlen: int = 8) -> None:
        self._items: deque[EntityRef] = deque(maxlen=maxlen)
        self._seq = 0

    def clear(self) -> None:
        self._items.clear()

    def bind(
        self,
        hwnd: int,
        process_name: str,
        title: str,
        url: str = "",
        created_by_agent: bool = False,
    ) -> EntityRef:
        proc_low = (process_name or "").lower()
        kind = "browser_tab" if proc_low in ("chrome.exe", "msedge.exe", "firefox.exe") else "window"
        # Update existing matching hwnd+title entry in place if most recent
        for item in reversed(self._items):
            if item.hwnd == hwnd and item.title == title:
                item.url = url or item.url
                item.updated_at = time.perf_counter()
                if created_by_agent:
                    item.created_by_agent = True
                return item
        self._seq += 1
        ref = EntityRef(
            entity_id=f"ent_{self._seq}",
            kind=kind,
            hwnd=hwnd,
            process_name=process_name,
            title=title,
            url=url,
            created_by_agent=created_by_agent,
        )
        self._items.append(ref)
        return ref

    def latest(self) -> EntityRef | None:
        return self._items[-1] if self._items else None

    def latest_closable(self) -> EntityRef | None:
        for item in reversed(self._items):
            if item.hwnd and "freefall" not in item.title.lower():
                return item
        return None

    def format_for_prompt(self, limit: int = 3) -> list[str]:
        lines: list[str] = []
        for item in list(self._items)[-limit:]:
            url_part = f" url={item.url[:56]}" if item.url else ""
            origin = "opened_by_agent" if item.created_by_agent else "active"
            lines.append(
                f'{item.entity_id} [{item.kind}, {origin}] "{item.title[:56]}" ({item.process_name}){url_part}'
            )
        return lines
