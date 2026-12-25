"""Blazing-fast single-IPC Windows UI Automation extractor via native IUIAutomation CacheRequest."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
import time

from freefall.capture.semantic import annotate_semantic_context
from freefall.win32_utils import WindowInfo, get_foreground_window_info, get_virtual_screen_rect

# Standard UIAutomation property & control-type constants
UIA_BoundingRectanglePropertyId = 30001
UIA_ControlTypePropertyId = 30003
UIA_NamePropertyId = 30005
UIA_HasKeyboardFocusPropertyId = 30008
UIA_IsEnabledPropertyId = 30010
UIA_AutomationIdPropertyId = 30011
UIA_IsControlElementPropertyId = 30016
UIA_IsPasswordPropertyId = 30019
UIA_IsOffscreenPropertyId = 30022
UIA_ValueValuePropertyId = 30045
UIA_SelectionItemIsSelectedPropertyId = 30079
UIA_ToggleToggleStatePropertyId = 30086
UIA_TextPatternId = 10014

TreeScope_Element = 0x1
TreeScope_Subtree = 0x4

CONTROL_TYPE_ROLES: dict[int, str] = {
    50000: "btn",       # Button
    50002: "check",     # CheckBox
    50003: "combo",     # ComboBox
    50004: "input",     # Edit
    50005: "link",      # Hyperlink
    50007: "item",      # ListItem
    50011: "menu",      # MenuItem
    50013: "radio",     # RadioButton
    50015: "slider",    # Slider
    50019: "tab",       # TabItem
    50020: "text",      # Text (read-only labels / confirmations / headings)
    50024: "tree",      # TreeItem
    50029: "cell",      # DataItem
    50030: "doc",       # Document
    50031: "split",     # SplitButton
    50034: "text",      # HeaderItem (table column headers <th>)
}

CHROME_BUTTON_NAMES = {
    "minimize",
    "maximize",
    "restore",
    "close",
    "system",
    "application",
    "customize and control",
    "customize and control google chrome",
    "address and search bar",
    "search tabs",
}


@dataclass(slots=True)
class UIElement:
    id: int
    role: str
    name: str
    value: str
    rect: tuple[int, int, int, int]  # (left, top, right, bottom)
    cx: int
    cy: int
    automation_id: str = ""
    is_password: bool = False
    is_focused: bool = False
    is_chrome: bool = False
    checked: bool | None = None

    def format_line(self) -> str:
        if self.role == "text":
            return f'[text] "{self.name}"'
        parts = [f"#{self.id}", f"[{self.role}]"]
        if self.name:
            parts.append(f'"{self.name}"')
        elif self.automation_id:
            parts.append(f'({self.automation_id})')
        if self.is_password:
            parts.append("val=[PASSWORD]")
        elif self.value:
            parts.append(f'val="{self.value}"')
        if self.role == "check" and self.checked is not None:
            parts.append("[checked]" if self.checked else "[unchecked]")
        elif self.role in ("radio", "tab") and self.checked is not None:
            parts.append("[selected]" if self.checked else "[unselected]")
        if self.is_focused:
            parts.append("*focused*")
        parts.append(f"@({self.cx},{self.cy})")
        return " ".join(parts)


@dataclass(slots=True)
class UISnapshot:
    window: WindowInfo | None
    elements: list[UIElement] = field(default_factory=list)
    extract_ms: float = 0.0
    error: str | None = None

    @property
    def non_chrome_interactive_count(self) -> int:
        return sum(
            1
            for el in self.elements
            if not el.is_chrome and el.role not in ("text", "doc")
        )

    def get_by_id(self, elem_id: int) -> UIElement | None:
        if 1 <= elem_id <= len(self.elements):
            elem = self.elements[elem_id - 1]
            if elem.id == elem_id:
                return elem
        for elem in self.elements:
            if elem.id == elem_id:
                return elem
        return None

    def format_for_prompt(
        self,
        vision_only_surface: bool = False,
        compact: bool = False,
        avoid_keys: dict[tuple[str, str], str] | None = None,
    ) -> str:
        lines: list[str] = []
        if self.window:
            l, t, r, b = self.window.rect
            lines.append(
                f'ACTIVE_WINDOW: "{self.window.title}" ({self.window.process_name}) rect=[{l},{t},{r},{b}]'
            )
        else:
            lines.append("ACTIVE_WINDOW: <none>")

        if compact and self.window:
            lines[0] = f"WINDOW: {self.window.title}"
        if vision_only_surface:
            regions = [e for e in self.elements if e.role == "region"]
            if regions:
                lines.append("ELEMENTS: numbered pixel targets (prefer click_id or drag_id):")
                for e in regions:
                    l, t, r, b = e.rect
                    tag = f" *{avoid_keys[(e.role, e.name)]}*" if avoid_keys and (e.role, e.name) in avoid_keys else ""
                    lines.append(f'#{e.id} "{e.name}" width={r-l} height={b-t}{tag}')
            else:
                lines.append("ELEMENTS: <pixel surface; use normalized screenshot coordinates>")
            lines.extend(f'VISIBLE_TEXT: "{e.name}"' for e in self.elements if e.role == "text")
            return "\n".join(lines)

        interactive = [el for el in self.elements if el.role != "text"]
        if compact and self.window and self.window.process_name.lower() in ("msedge.exe", "chrome.exe"):
            interactive = [el for el in interactive if el.role != "doc" and not el.is_chrome]
        texts = [el for el in self.elements if el.role == "text"]

        if not interactive:
            if texts:
                lines.append("ELEMENTS: <none visible in current viewport — scroll down/up to reveal offscreen controls>")
            else:
                lines.append("ELEMENTS: <none exposed via UIA — use vision coordinates or hotkeys>")
        else:
            sem_ctx = annotate_semantic_context(interactive, texts)
            lines.append(f"ELEMENTS ({len(interactive)} interactive):")
            for el in interactive:
                if compact and el.is_chrome:
                    continue
                line = el.format_line().rsplit(" @(", 1)[0] if compact else el.format_line()
                if el.id in sem_ctx:
                    line += f"  {{{sem_ctx[el.id]}}}"
                if avoid_keys and (el.role, el.name) in avoid_keys:
                    line += f" *{avoid_keys[(el.role, el.name)]}*"
                lines.append(line)

        if texts:
            # Group read-only text by visual row so tables & side-by-side panels stay structured and scannable
            rows: list[list[UIElement]] = []
            for t in texts[:48]:
                if rows and abs(t.cy - rows[-1][0].cy) <= 12:
                    rows[-1].append(t)
                else:
                    rows.append([t])
            row_lines: list[str] = []
            for r in rows[:24]:
                sr = sorted(r, key=lambda e: e.cx)
                chunks: list[str] = [sr[0].name]
                for prev_el, cur_el in zip(sr, sr[1:]):
                    gap = cur_el.rect[0] - prev_el.rect[2]
                    chunks.append(("  //  " if gap > 110 else " | ") + cur_el.name)
                row_lines.append("".join(chunks))
            if len(row_lines) <= 3:
                lines.append("VISIBLE_TEXT: " + " | ".join(row_lines))
            else:
                lines.append("VISIBLE_TEXT:\n  " + "\n  ".join(row_lines))
        return "\n".join(lines)

    def som_boxes(self) -> list[tuple[int, tuple[int, int, int, int]]]:
        return [
            (el.id, el.rect)
            for el in self.elements
            if not el.is_chrome and el.role not in ("text", "doc")
        ]


def _clean_text(text: str | None, max_len: int) -> str:
    if not text:
        return ""
    cleaned = " ".join(str(text).replace("\r", " ").replace("\n", " ").split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1] + "…"
    return cleaned


def filter_and_rank_elements(
    raw_items: list[dict],
    max_elements: int = 75,
    screen_bounds: tuple[int, int, int, int] | None = None,
) -> list[UIElement]:
    """Deduplicate, clip to visible bounds, prioritize focused/named controls, and assign IDs."""
    if screen_bounds is None:
        vx, vy, vw, vh = get_virtual_screen_rect()
        screen_bounds = (vx, vy, vx + vw, vy + vh)
    s_left, s_top, s_right, s_bottom = screen_bounds

    seen_keys: set[tuple[str, str, int, int]] = set()
    kept: list[tuple[int, dict]] = []

    for item in raw_items:
        l, t, r, b = item["rect"]
        w = r - l
        h = b - t
        if w < 4 or h < 4 or w > 4000 or h > 3000:
            continue
        # Must intersect screen
        if r <= s_left or l >= s_right or b <= s_top or t >= s_bottom:
            continue

        cx = max(s_left, min(s_right - 1, (l + r) // 2))
        cy = max(s_top, min(s_bottom - 1, (t + b) // 2))
        role = item["role"]
        name = _clean_text(item.get("name"), 220 if role == "text" else 64)
        auto_id = _clean_text(item.get("automation_id"), 32)
        is_focused = bool(item.get("is_focused"))
        is_password = bool(item.get("is_password"))
        val = "" if is_password else _clean_text(item.get("value"), 48)

        # Skip unlabeled non-input clutter unless focused
        if not name and not auto_id and role not in ("input", "doc", "combo", "slider") and not is_focused:
            continue
        if role == "text" and (not name or (len(name) < 2 and not name.isalnum())):
            continue

        low_name = name.lower().strip()
        is_chrome = (
            role in ("btn", "menu")
            and (
                low_name in CHROME_BUTTON_NAMES
                or any(low_name.startswith(p + " ") for p in ("minimize", "maximize", "restore", "close"))
            )
        ) or (role == "input" and low_name in ("address and search bar", "search tabs"))

        # Coarse spatial dedup (quantize center to 8px grid)
        dedup_key = (role, name.lower(), cx // 8, cy // 8)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        # Priority score: focused > content inputs/buttons/tabs/links > text labels > doc/chrome
        priority = 50
        if is_focused:
            priority += 100
        if is_chrome:
            priority -= 45
        elif role in ("input", "combo"):
            priority += 45
        elif role in ("btn", "tab", "menu", "link", "check", "radio", "split"):
            priority += 35
            if role in ("tab", "radio"):
                priority += 10
            if name.lower().startswith(("more options", "more actions")):
                priority -= 30
        elif role == "text":
            priority += 5
        elif role == "doc":
            priority += 15
        if name and not is_chrome:
            priority += 10

        kept.append(
            (
                priority,
                {
                    "role": role,
                    "name": name,
                    "value": val,
                    "rect": (l, t, r, b),
                    "cx": cx,
                    "cy": cy,
                    "automation_id": auto_id,
                    "is_password": is_password,
                    "is_focused": is_focused,
                    "is_chrome": is_chrome,
                    "checked": item.get("checked"),
                },
            )
        )

    # Split content controls, chrome controls, and read-only text labels so chrome never hogs #1..#3
    interactive_kept = [pair for pair in kept if pair[1]["role"] != "text"]
    text_kept = [pair for pair in kept if pair[1]["role"] == "text"]

    interactive_kept.sort(key=lambda pair: (-pair[0], pair[1]["cy"] // 24, pair[1]["cx"]))
    top_interactive = [pair[1] for pair in interactive_kept[:max_elements]]
    # Put non-chrome content first (top-to-bottom), chrome/doc last
    top_interactive.sort(
        key=lambda d: (1 if (d["is_chrome"] or d["role"] == "doc") else 0, d["cy"] // 20, d["cx"])
    )

    text_kept.sort(key=lambda pair: (pair[1]["cy"] // 20, pair[1]["cx"]))
    top_texts = [pair[1] for pair in text_kept[:48]]

    result = [
        UIElement(
            id=idx,
            role=d["role"],
            name=d["name"],
            value=d["value"],
            rect=d["rect"],
            cx=d["cx"],
            cy=d["cy"],
            automation_id=d["automation_id"],
            is_password=d["is_password"],
            is_focused=d["is_focused"],
            is_chrome=d["is_chrome"],
            checked=d["checked"],
        )
        for idx, d in enumerate(top_interactive, start=1)
    ]
    # Append read-only text nodes with id=0 (displayed in VISIBLE_TEXT, never clicked by ID)
    for d in top_texts:
        result.append(
            UIElement(
                id=0,
                role="text",
                name=d["name"],
                value="",
                rect=d["rect"],
                cx=d["cx"],
                cy=d["cy"],
                is_chrome=False,
            )
        )
    return result


class UIAExtractor:
    """Persistent STA COM worker executing single-IPC UIAutomation CacheRequest queries."""

    def __init__(self, max_elements: int = 75, include_offscreen: bool = False) -> None:
        self._max_elements = max_elements
        self._include_offscreen = include_offscreen
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="freefall-uia")
        self._initialized = False
        self._uia = None
        self._condition = None
        self._cache_request = None

    def _ensure_com(self) -> None:
        if self._initialized:
            return
        import comtypes  # type: ignore
        import comtypes.client  # type: ignore

        comtypes.CoInitialize()
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia_mod.IUIAutomation,
        )

        # Build native C++ filter condition so Windows filters elements before crossing IPC
        type_conditions = [
            uia.CreatePropertyCondition(UIA_ControlTypePropertyId, ct_id)
            for ct_id in CONTROL_TYPE_ROLES
        ]
        or_types = uia.CreateOrConditionFromArray(type_conditions)

        and_parts = [
            uia.CreatePropertyCondition(UIA_IsControlElementPropertyId, True),
            uia.CreatePropertyCondition(UIA_IsEnabledPropertyId, True),
            or_types,
        ]
        if not self._include_offscreen:
            and_parts.append(uia.CreatePropertyCondition(UIA_IsOffscreenPropertyId, False))

        condition = uia.CreateAndConditionFromArray(and_parts)

        cache_req = uia.CreateCacheRequest()
        cache_req.TreeScope = TreeScope_Element
        for prop_id in (
            UIA_ControlTypePropertyId,
            UIA_BoundingRectanglePropertyId,
            UIA_NamePropertyId,
            UIA_HasKeyboardFocusPropertyId,
            UIA_AutomationIdPropertyId,
            UIA_IsPasswordPropertyId,
            UIA_ValueValuePropertyId,
            UIA_SelectionItemIsSelectedPropertyId,
            UIA_ToggleToggleStatePropertyId,
        ):
            cache_req.AddProperty(prop_id)

        self._invoke_interface = uia_mod.IUIAutomationInvokePattern
        self._text_interface = uia_mod.IUIAutomationTextPattern
        self._uia = uia
        self._condition = condition
        self._cache_request = cache_req
        self._initialized = True

    def _extract_sync(self, hwnd: int | None = None) -> UISnapshot:
        t0 = time.perf_counter()
        win_info = get_foreground_window_info() if hwnd is None else None
        target_hwnd = hwnd or (win_info.hwnd if win_info else 0)
        if not target_hwnd:
            return UISnapshot(window=win_info, elements=[], extract_ms=(time.perf_counter() - t0) * 1000.0)

        try:
            self._ensure_com()
            root = self._uia.ElementFromHandle(target_hwnd)
            if not root:
                return UISnapshot(window=win_info, elements=[], extract_ms=(time.perf_counter() - t0) * 1000.0)

            found = root.FindAllBuildCache(TreeScope_Subtree, self._condition, self._cache_request)
            count = found.Length if found else 0
            # Cover huge real-world DOMs (Gmail/Slack/Discord/VS Code) where composers live past node #400:
            # inspect all nodes up to 480; above that inspect head (220) + tail (220) + strided middle (~520 total).
            if count <= 480:
                indices = range(count)
            else:
                head = list(range(220))
                tail_start = max(220, count - 220)
                tail = list(range(tail_start, count))
                mid_span = tail_start - 220
                step = max(1, mid_span // 80)
                mid = list(range(220, tail_start, step))
                indices = head + mid + tail

            raw_items: list[dict] = []
            for i in indices:
                try:
                    el = found.GetElement(i)
                    ct = int(el.CachedControlType)
                    role = CONTROL_TYPE_ROLES.get(ct)
                    if not role:
                        continue
                    rect_obj = el.CachedBoundingRectangle
                    rect = (
                        int(rect_obj.left),
                        int(rect_obj.top),
                        int(rect_obj.right),
                        int(rect_obj.bottom),
                    )
                    is_pw = bool(el.CachedIsPassword)
                    val = ""
                    if not is_pw and role in ("input", "combo", "doc", "slider", "cell"):
                        try:
                            raw_val = el.GetCachedPropertyValue(UIA_ValueValuePropertyId)
                            if isinstance(raw_val, str):
                                val = raw_val
                        except Exception:
                            pass
                    is_focused = bool(el.CachedHasKeyboardFocus)
                    # Static HTML <td> cells in browsers are read-only text unless focused or carrying a ValuePattern
                    if (
                        role == "cell"
                        and win_info
                        and win_info.process_name.lower() in ("msedge.exe", "chrome.exe")
                        and not is_focused
                        and not val
                    ):
                        role = "text"
                    checked = None
                    if role == "check":
                        try:
                            state = el.GetCachedPropertyValue(UIA_ToggleToggleStatePropertyId)
                            if type(state) is int and state in (0, 1):
                                checked = bool(state)
                        except Exception:
                            checked = None
                    elif role in ("radio", "tab"):
                        try:
                            sel_state = el.GetCachedPropertyValue(UIA_SelectionItemIsSelectedPropertyId)
                            if isinstance(sel_state, bool):
                                checked = sel_state
                            elif type(sel_state) is int and sel_state in (0, 1):
                                checked = bool(sel_state)
                        except Exception:
                            checked = None
                    raw_items.append(
                        {
                            "role": role,
                            "checked": checked,
                            "name": el.CachedName or "",
                            "value": val,
                            "rect": rect,
                            "automation_id": el.CachedAutomationId or "",
                            "is_password": is_pw,
                            "is_focused": is_focused,
                        }
                    )
                except Exception:
                    continue

            elements = filter_and_rank_elements(raw_items, max_elements=self._max_elements)
            return UISnapshot(
                window=win_info,
                elements=elements,
                extract_ms=(time.perf_counter() - t0) * 1000.0,
            )
        except Exception as exc:
            return UISnapshot(
                window=win_info,
                elements=[],
                extract_ms=(time.perf_counter() - t0) * 1000.0,
                error=str(exc),
            )

    def snapshot(self, hwnd: int | None = None, timeout_s: float = 0.45) -> UISnapshot:
        """Capture interactive UIA controls of the foreground window with a strict latency cap."""
        fut = self._executor.submit(self._extract_sync, hwnd)
        try:
            return fut.result(timeout=timeout_s)
        except FutureTimeout:
            return UISnapshot(
                window=get_foreground_window_info(),
                elements=[],
                extract_ms=timeout_s * 1000.0,
                error="UIA snapshot timed out",
            )

    def invoke_button(self, window: WindowInfo, button: UIElement, aborted) -> bool | None:
        """Use UIA Invoke after a popup where a closing overlay can swallow pointer input.

        Returns:
          - True: invocation definitely completed.
          - False: invocation definitely was NOT dispatched (safe to fall back to click).
          - None: invocation timed out AFTER dispatch may have reached the provider (uncertain — NEVER double-click!).
        """
        def invoke() -> bool:
            fg = get_foreground_window_info()
            if aborted() or not fg or fg.hwnd != window.hwnd or fg.rect != window.rect:
                return False
            self._ensure_com()
            root = self._uia.ElementFromHandle(window.hwnd)
            cond = self._uia.CreateAndConditionFromArray([
                self._condition,
                self._uia.CreatePropertyCondition(UIA_ControlTypePropertyId, 50000),
                self._uia.CreatePropertyCondition(UIA_NamePropertyId, button.name),
            ])
            buttons = root.FindAllBuildCache(TreeScope_Subtree, cond, self._cache_request)
            if buttons.Length != 1:
                return False
            el = buttons.GetElement(0)
            rect = el.CachedBoundingRectangle
            if (rect.left, rect.top, rect.right, rect.bottom) != button.rect:
                return False
            pattern = el.GetCurrentPattern(10000).QueryInterface(self._invoke_interface)
            fg2 = get_foreground_window_info()
            if aborted() or not fg2 or fg2.hwnd != window.hwnd or fg2.rect != window.rect:
                return False
            pattern.Invoke()
            return True

        if button.is_chrome or button.role != "btn" or not button.name:
            return False
        try:
            return self._executor.submit(invoke).result(timeout=1.0)
        except FutureTimeout:
            return None
        except (OSError, AttributeError, ValueError):
            return False

    def focus_element(self, window: WindowInfo, target: UIElement, aborted) -> bool:
        """Move keyboard focus to a native UIA control via COM SetFocus (essential for WinUI3 XAML Island popups)."""
        role_to_ct = {"input": 50004, "doc": 50030, "combo": 50003}
        ct = role_to_ct.get(target.role)
        if ct is None or target.is_chrome or not target.name:
            return False

        def do_focus() -> bool:
            fg = get_foreground_window_info()
            if aborted() or not fg or fg.hwnd != window.hwnd or fg.rect != window.rect:
                return False
            self._ensure_com()
            root = self._uia.ElementFromHandle(window.hwnd)
            cond = self._uia.CreateAndConditionFromArray([
                self._condition,
                self._uia.CreatePropertyCondition(UIA_ControlTypePropertyId, ct),
                self._uia.CreatePropertyCondition(UIA_NamePropertyId, target.name),
            ])
            matches = root.FindAllBuildCache(TreeScope_Subtree, cond, self._cache_request)
            if not matches or matches.Length == 0:
                return False
            for i in range(matches.Length):
                el = matches.GetElement(i)
                rect = el.CachedBoundingRectangle
                if (rect.left, rect.top, rect.right, rect.bottom) == target.rect:
                    fg2 = get_foreground_window_info()
                    if aborted() or not fg2 or fg2.hwnd != window.hwnd or fg2.rect != window.rect:
                        return False
                    el.SetFocus()
                    return True
            return False

        try:
            return self._executor.submit(do_focus).result(timeout=1)
        except (OSError, AttributeError, ValueError, FutureTimeout):
            return False

    def _text_pattern(self, window: WindowInfo, target: UIElement):
        """Resolve the TextPattern of the document or field occupying target.rect, or None."""
        self._ensure_com()
        root = self._uia.ElementFromHandle(window.hwnd)
        matches = root.FindAllBuildCache(TreeScope_Subtree, self._condition, self._cache_request)
        want = {"doc": 50030, "input": 50004}.get(target.role)
        for i in range(matches.Length):
            el = matches.GetElement(i)
            r = el.CachedBoundingRectangle
            if int(el.CachedControlType) == want and (r.left, r.top, r.right, r.bottom) == target.rect:
                if el.CachedIsPassword:
                    return None
                pattern = el.GetCurrentPattern(UIA_TextPatternId)
                return pattern.QueryInterface(self._text_interface) if pattern else None
        return None

    def read_document(self, window: WindowInfo, target: UIElement, max_chars: int = 200_000) -> str | None:
        """Full text of a native document (newlines normalized), or None when it cannot be read whole."""

        def do_read() -> str | None:
            pattern = self._text_pattern(window, target)
            if pattern is None:
                return None
            text = str(pattern.DocumentRange.GetText(max_chars + 1) or "")
            if len(text) > max_chars:
                return None
            return text.replace("\r\n", "\n").replace("\r", "\n")

        try:
            return self._executor.submit(do_read).result(timeout=1.0)
        except (OSError, AttributeError, ValueError, FutureTimeout):
            return None

    def select_text(self, window: WindowInfo, target: UIElement, find: str) -> bool:
        """Select the first exact, case-sensitive occurrence of `find` inside a native document."""

        def do_select() -> bool:
            pattern = self._text_pattern(window, target)
            if pattern is None:
                return False
            found = pattern.DocumentRange.FindText(find, False, False)
            if not found:
                return False
            found.Select()
            picked = pattern.GetSelection()
            return picked.Length == 1 and str(picked.GetElement(0).GetText(-1) or "") == find

        try:
            return self._executor.submit(do_select).result(timeout=1.0) is True
        except (OSError, AttributeError, ValueError, FutureTimeout):
            return False

    def close(self) -> None:
        self._executor.shutdown(wait=False)
