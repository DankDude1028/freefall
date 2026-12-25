"""Incremental streaming JSON-action parser — dispatches actions before LLM generation finishes."""

from __future__ import annotations

import json
import re
from typing import Any

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)


class IncrementalActionParser:
    """Streams raw LLM text tokens and yields complete action dicts immediately upon closing '}'."""

    def __init__(self) -> None:
        self._buf: str = ""
        self._in_think: bool = False
        self._emitted_count: int = 0
        self._raw_all: list[str] = []

    @property
    def raw_text(self) -> str:
        return "".join(self._raw_all)

    def feed(self, delta: str) -> list[dict[str, Any]]:
        """Feed a streaming token delta and return any newly completed action dicts."""
        if not delta:
            return []
        self._raw_all.append(delta)
        self._buf += delta
        actions: list[dict[str, Any]] = []

        # Filter out <think>...</think> reasoning blocks cleanly if a model emits them
        while True:
            lower = self._buf.lower()
            if self._in_think:
                end_idx = lower.find("</think>")
                if end_idx == -1:
                    # Keep only tail in case closing tag splits across chunks
                    if len(self._buf) > 16:
                        self._buf = self._buf[-16:]
                    return actions
                self._buf = self._buf[end_idx + len("</think>") :]
                self._in_think = False
                continue

            start_idx = lower.find("<think>")
            if start_idx != -1:
                prefix = self._buf[:start_idx]
                actions.extend(self._extract_objects_from_buffer(prefix, partial_ok=False))
                self._buf = self._buf[start_idx + len("<think>") :]
                self._in_think = True
                continue
            break

        # Extract any complete JSON objects currently sitting in self._buf
        extracted, remaining = self._scan_json_objects(self._buf)
        self._buf = remaining
        for obj in extracted:
            actions.extend(self._normalize_obj(obj))
        return actions

    def finish(self) -> list[dict[str, Any]]:
        """Flush any remaining buffered JSON at end of stream."""
        if self._in_think:
            return []
        cleaned = _THINK_TAG_RE.sub("", self._buf).strip()
        self._buf = ""
        if not cleaned:
            return []
        extracted, _ = self._scan_json_objects(cleaned)
        actions: list[dict[str, Any]] = []
        for obj in extracted:
            actions.extend(self._normalize_obj(obj))
        return actions

    def rescue_reply(self) -> list[dict[str, Any]]:
        """Nothing parsed. If the model answered in plain prose, or was cut off mid-reply, keep its words."""
        if self._emitted_count:
            return []
        raw = _THINK_TAG_RE.sub("", self.raw_text).strip()
        cut = re.search(r'"op"\s*:\s*"(?:reply|say)"\s*,\s*"text"\s*:\s*"((?:[^"\\]|\\.)*)', raw, re.S)
        if cut:
            text = re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], cut[1]).strip()
            end = max(text.rfind(c) for c in ".!?")
            text = text[: end + 1] if end > 20 else text
        elif "{" in raw or "<think" in raw.lower():
            return []
        else:
            text = raw.strip("`* \n")
        return [{"op": "reply", "text": text}] if len(text) > 1 else []

    def _extract_objects_from_buffer(self, text: str, partial_ok: bool) -> list[dict[str, Any]]:
        extracted, _ = self._scan_json_objects(text)
        out: list[dict[str, Any]] = []
        for obj in extracted:
            out.extend(self._normalize_obj(obj))
        return out

    @staticmethod
    def _scan_json_objects(text: str) -> tuple[list[dict[str, Any]], str]:
        """Extract all complete top-level JSON objects from text; return (objects, unconsumed_tail)."""
        objects: list[dict[str, Any]] = []
        i = 0
        n = len(text)
        in_str = False
        escape = False
        depth = 0
        obj_start = -1
        last_consumed = 0

        while i < n:
            ch = text[i]
            if obj_start == -1:
                if ch == "{":
                    obj_start = i
                    depth = 1
                    in_str = False
                    escape = False
            else:
                if in_str:
                    if escape:
                        escape = False
                    elif ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            candidate = text[obj_start : i + 1]
                            try:
                                parsed = json.loads(candidate, strict=False)
                                if isinstance(parsed, dict):
                                    objects.append(parsed)
                            except json.JSONDecodeError:
                                pass
                            last_consumed = i + 1
                            obj_start = -1
            i += 1

        if obj_start != -1:
            return objects, text[obj_start:]
        # Retain tiny trailing slice only in case "<think" is mid-token
        tail = text[last_consumed:]
        if "<" in tail:
            return objects, tail[tail.rfind("<") :]
        return objects, ""

    def _normalize_obj(self, obj: dict[str, Any]) -> list[dict[str, Any]]:
        """Normalize single action objects or wrapper {'actions': [...]} dicts."""
        if "actions" in obj and isinstance(obj["actions"], list):
            out: list[dict[str, Any]] = []
            for item in obj["actions"]:
                if isinstance(item, dict) and ("op" in item or "action" in item):
                    out.append(self._coerce_action(item))
            return out
        if "op" in obj or "action" in obj:
            return [self._coerce_action(obj)]
        return []

    def _coerce_action(self, item: dict[str, Any]) -> dict[str, Any]:
        action = dict(item)
        if "op" not in action and "action" in action:
            action["op"] = action.pop("action")
        action["op"] = str(action.get("op", "")).strip().lower()
        self._emitted_count += 1
        return action
