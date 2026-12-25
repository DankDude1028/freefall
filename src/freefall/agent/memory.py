"""Persistent local user memory (~/.freefall/memory.json): preferences, shortcuts, command history, and HUD geometry."""

from __future__ import annotations

import json
from pathlib import Path
import re
import threading
from typing import Any


def default_memory_path() -> Path:
    return Path.home() / ".freefall" / "memory.json"


class UserMemory:
    """Thread-safe local JSON memory so Freefall remembers user preferences, custom shortcuts, and UI state."""

    def __init__(self, path: str | Path | None = None, enabled: bool = True) -> None:
        self._enabled = enabled
        self._path = Path(path) if path else default_memory_path()
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "notes": {},
            "command_history": [],
            "hud_pos": None,
            "settings": {},
        }
        if enabled:
            self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            loaded = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._data["notes"] = dict(loaded.get("notes") or {})
                self._data["command_history"] = list(loaded.get("command_history") or [])[-50:]
                self._data["settings"] = dict(loaded.get("settings") or {})
                pos = loaded.get("hud_pos")
                if isinstance(pos, list) and len(pos) == 2:
                    self._data["hud_pos"] = [int(pos[0]), int(pos[1])]
        except Exception:
            pass

    def _save(self) -> None:
        if not self._enabled:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def remember(self, key: str, value: str) -> None:
        k = key.strip()[:64]
        v = value.strip()[:240]
        if not k or not v:
            return
        with self._lock:
            self._data["notes"][k] = v
            self._save()

    def forget(self, key: str) -> bool:
        k = key.strip().casefold()
        with self._lock:
            for existing in list(self._data["notes"].keys()):
                if existing.casefold() == k:
                    del self._data["notes"][existing]
                    self._save()
                    return True
        return False

    def relevant_notes(self, goal: str, limit: int = 4) -> list[str]:
        if not self._enabled:
            return []
        tokens = {w for w in re.findall(r"[a-z0-9]{3,}", goal.casefold())}
        if not tokens:
            return []
        with self._lock:
            notes = dict(self._data["notes"])
        scored: list[tuple[int, str]] = []
        for k, v in notes.items():
            hay = f"{k} {v}".casefold()
            overlap = sum(1 for tok in tokens if tok in hay)
            if overlap > 0:
                scored.append((overlap, f"{k}: {v}"))
        scored.sort(key=lambda item: -item[0])
        return [item[1] for item in scored[:limit]]

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data["settings"].get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._data["settings"][key] = value
            self._save()

    def push_command(self, cmd: str) -> None:
        c = cmd.strip()
        if not c:
            return
        with self._lock:
            hist: list[str] = self._data["command_history"]
            if not hist or hist[-1] != c:
                hist.append(c)
                if len(hist) > 50:
                    del hist[:-50]
                self._save()

    def get_command_history(self) -> list[str]:
        with self._lock:
            return list(self._data["command_history"])

    def save_hud_pos(self, x: int, y: int) -> None:
        with self._lock:
            self._data["hud_pos"] = [int(x), int(y)]
            self._save()

    def get_hud_pos(self) -> tuple[int, int] | None:
        with self._lock:
            pos = self._data.get("hud_pos")
            if isinstance(pos, list) and len(pos) == 2:
                return int(pos[0]), int(pos[1])
            return None
