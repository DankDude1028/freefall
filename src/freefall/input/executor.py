"""Direct Win32 SendInput high-speed input driver + Tier 0 OS fast-path commands."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Callable
import webbrowser

from freefall.win32_utils import (
    focus_window_by_hwnd,
    get_clipboard_text,
    get_virtual_screen_rect,
    list_visible_windows,
    set_clipboard_text,
)

user32 = ctypes.windll.user32

class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def _focused_edit(hwnd: int) -> int | None:
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)) or info.hwndActive != hwnd or not info.hwndFocus:
        return None
    name = ctypes.create_unicode_buffer(100)
    user32.GetClassNameW(wintypes.HWND(info.hwndFocus), name, len(name))
    if name.value.lower() == "edit" or name.value.lower().startswith("richedit"):
        return info.hwndFocus
    return None

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

# Comprehensive Virtual-Key table
VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "bs": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "menu": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "super": 0x5B,
    "meta": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
    "medianext": 0xB0,
    "mediaprev": 0xB1,
    "mediastop": 0xB2,
    "mediaplay": 0xB3,
    ";": 0xBA,
    "semicolon": 0xBA,
    "=": 0xBB,
    "plus": 0xBB,
    ",": 0xBC,
    "comma": 0xBC,
    "-": 0xBD,
    "minus": 0xBD,
    ".": 0xBE,
    "period": 0xBE,
    "/": 0xBF,
    "slash": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}
for _i in range(1, 13):
    VK_MAP[f"f{_i}"] = 0x6F + _i
for _c in "0123456789":
    VK_MAP[_c] = ord(_c)
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_c] = ord(_c.upper())

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C,
}

# Fast-path aliases for common Windows apps
APP_ALIASES: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "powershell": ["powershell.exe"],
    "cmd": ["cmd.exe"],
    "task manager": ["taskmgr.exe"],
    "settings": ["ms-settings:"],
    "google chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "chrome": ["chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "edge": ["msedge.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
    "firefox": ["firefox.exe", r"C:\Program Files\Mozilla Firefox\firefox.exe"],
    "vscode": ["code.cmd", "code"],
    "code": ["code.cmd", "code"],
    "spotify": ["spotify:"],
    "discord": ["discord:"],
    "slack": ["slack:"],
    "snipping tool": ["ms-screenclip:"],
}


def window_match_score(query: str, title: str, process: str) -> int:
    """Rank how well a window answers `query`; 0 means no match.

    An app's own name beats a page that merely mentions it, so "slack" picks Slack rather than
    a browser tab about Slack.
    """
    q = query.strip().lower()
    t = title.strip().lower()
    p = process.strip().lower().removesuffix(".exe")
    if not q:
        return 0
    if t == q:
        return 6
    if p == q.removesuffix(".exe") or p.replace(" ", "") == q.replace(" ", ""):
        return 5
    if t.endswith((f"- {q}", f"| {q}")):
        return 4
    if t.startswith(q):
        return 3
    if re.search(rf"\b{re.escape(q)}\b", t):
        return 2
    return 1 if q in f"{t} {p}" else 0


def screen_to_absolute(x: int, y: int) -> tuple[int, int]:
    """Map desktop pixel coordinates into Win32 0..65535 virtual-desktop space."""
    vx, vy, vw, vh = get_virtual_screen_rect()
    nx = int(round(((x - vx) * 65535.0) / max(1, vw - 1)))
    ny = int(round(((y - vy) * 65535.0) / max(1, vh - 1)))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def _send_inputs(items: list[INPUT]) -> int:
    if not items:
        return 0
    arr = (INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))


class InputExecutor:
    """High-speed, abort-aware Win32 input & Tier 0 OS executor."""

    def __init__(self, abort_event: threading.Event | None = None) -> None:
        self._abort = abort_event or threading.Event()
        self._before_pointer: Callable[[list[tuple[int, int]]], None] = lambda points: None

    def set_pointer_guard(self, guard: Callable[[list[tuple[int, int]]], None]) -> None:
        """Call `guard` with the screen points about to be hit, so our own windows can get out of the way."""
        self._before_pointer = guard

    def set_abort_event(self, event: threading.Event) -> None:
        self._abort = event

    def _aborted(self) -> bool:
        return self._abort.is_set()

    def move_to(self, x: int, y: int, glide_ms: int = 35) -> bool:
        if self._aborted():
            return False

        if glide_ms <= 0:
            ax, ay = screen_to_absolute(x, y)
            inp = INPUT(
                type=INPUT_MOUSE,
                mi=MOUSEINPUT(
                    dx=ax,
                    dy=ay,
                    mouseData=0,
                    dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                    time=0,
                    dwExtraInfo=0,
                ),
            )
            _send_inputs([inp])
            return True

        sx, sy = get_cursor_pos()
        dist = math.hypot(x - sx, y - sy)
        if dist < 4:
            return self.move_to(x, y, glide_ms=0)

        steps = max(3, min(18, glide_ms // 6))
        step_sleep = (glide_ms / 1000.0) / steps
        for i in range(1, steps + 1):
            if self._aborted():
                return False
            t = i / steps
            # Cubic ease-out for silky Skydive-like pointer motion
            eased = 1.0 - (1.0 - t) ** 3
            cx = int(round(sx + (x - sx) * eased))
            cy = int(round(sy + (y - sy) * eased))
            ax, ay = screen_to_absolute(cx, cy)
            _send_inputs(
                [
                    INPUT(
                        type=INPUT_MOUSE,
                        mi=MOUSEINPUT(
                            dx=ax,
                            dy=ay,
                            mouseData=0,
                            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                            time=0,
                            dwExtraInfo=0,
                        ),
                    )
                ]
            )
            if i < steps:
                time.sleep(step_sleep)
        return not self._aborted()

    def click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
        glide_ms: int = 35,
    ) -> bool:
        self._before_pointer([(x, y)])
        if not self.move_to(x, y, glide_ms=glide_ms):
            return False

        btn = button.lower()
        if btn == "right":
            down_f, up_f = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        elif btn == "middle":
            down_f, up_f = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
        else:
            down_f, up_f = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

        for i in range(max(1, clicks)):
            if self._aborted():
                return False
            _send_inputs(
                [
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, down_f, 0, 0)),
                    INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, up_f, 0, 0)),
                ]
            )
            if i + 1 < clicks:
                time.sleep(0.035)
        return True

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 160) -> bool:
        self._before_pointer([(x1, y1), (x2, y2)])
        if not self.move_to(x1, y1, glide_ms=30):
            return False
        _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0))])
        try:
            time.sleep(0.02)
            # Cross the drag threshold near the source before the long glide.
            scale = min(1.0, 10 / max(1, math.hypot(x2-x1, y2-y1)))
            if not self.move_to(round(x1+(x2-x1)*scale), round(y1+(y2-y1)*scale), glide_ms=18):
                return False
            ok = self.move_to(x2, y2, glide_ms=max(40, duration_ms))
            if ok:
                ok = self.interruptible_wait(24)
        finally:
            _send_inputs([INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0))])
        return ok

    def scroll(self, delta: int, x: int | None = None, y: int | None = None, horizontal: bool = False) -> bool:
        if self._aborted():
            return False
        if x is not None and y is not None:
            self._before_pointer([(x, y)])
            if not self.move_to(x, y, glide_ms=20):
                return False
        # Standard Windows wheel notch = 120
        wheel_val = int(delta) * 120 if abs(delta) <= 20 else int(delta)
        flag = MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL
        _send_inputs(
            [
                INPUT(
                    type=INPUT_MOUSE,
                    mi=MOUSEINPUT(0, 0, ctypes.c_uint32(wheel_val).value, flag, 0, 0),
                )
            ]
        )
        return True

    def press_key(self, key: str) -> bool:
        return self.hotkey(key)

    def hotkey(self, combo: str) -> bool:
        """Press a single key or chord like 'ctrl+l', 'ctrl+shift+t', 'alt+f4', 'enter'."""
        if self._aborted():
            return False
        tokens = [t.strip().lower() for t in combo.replace("-", "+").split("+") if t.strip()]
        vks: list[int] = []
        for tok in tokens:
            vk = VK_MAP.get(tok)
            if vk is None and len(tok) == 1:
                vk = ord(tok.upper())
            if vk is not None:
                vks.append(vk)
        if not vks:
            return False

        events: list[INPUT] = []
        for vk in vks:
            flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, 0, flags, 0, 0)))
        for vk in reversed(vks):
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
            events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, 0, flags, 0, 0)))
        return _send_inputs(events) == len(events)

    def type_document(self, text: str, press_enter: bool = False) -> bool:
        """Replace the selection in a focused native editor as one undoable edit."""
        hwnd = user32.GetForegroundWindow()
        if not hwnd or self._aborted():
            return False
        child = _focused_edit(hwnd)
        if child is None:
            return self.type_text(text, press_enter)
        if text:
            # EM_REPLACESEL is a system message. Windows marshals the wide
            # string across processes. Never retry a timed-out mutation.
            value = text.replace("\r\n", "\n").replace("\n", "\r\n")
            if self._aborted() or _focused_edit(hwnd) != child:
                return False
            result = ULONG_PTR()
            ok = user32.SendMessageTimeoutW(
                wintypes.HWND(child), 0x00C2, 1, ctypes.c_wchar_p(value),
                0x0002, 500, ctypes.byref(result),
            )
            if not ok or not self.interruptible_wait(45):
                return False
        return _focused_edit(hwnd) == child and (not press_enter or self.press_key("enter"))

    def type_text(self, text: str, press_enter: bool = False) -> bool:
        """Ultra-fast Unicode burst typing (or clipboard paste for long payloads)."""
        if self._aborted():
            return False
        if not text:
            if press_enter:
                return self.press_key("enter")
            return True

        # Use clipboard paste for long strings (>45 chars) for instant speed
        if len(text) > 45 and "\n" not in text:
            prev_clip = get_clipboard_text()
            if set_clipboard_text(text):
                time.sleep(0.015)
                self.hotkey("ctrl+v")
                time.sleep(0.025)
                if prev_clip is not None:
                    set_clipboard_text(prev_clip)
                if press_enter:
                    time.sleep(0.015)
                    self.press_key("enter")
                return not self._aborted()

        # Burst SendInput KEYEVENTF_UNICODE in small chunks for high speed + abort responsiveness
        events: list[INPUT] = []
        for ch in text:
            if ch == "\n":
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0x0D, 0, 0, 0, 0)))
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0x0D, 0, KEYEVENTF_KEYUP, 0, 0)))
            elif ch == "\t":
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0x09, 0, 0, 0, 0)))
                events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0x09, 0, KEYEVENTF_KEYUP, 0, 0)))
            else:
                raw = ch.encode("utf-16-le")
                for offset in range(0, len(raw), 2):
                    code = int.from_bytes(raw[offset:offset+2], "little")
                    for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                        events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, code, flags, 0, 0)))

        chunk_size = 40  # 20 chars per burst
        for i in range(0, len(events), chunk_size):
            if self._aborted():
                return False
            chunk = events[i : i + chunk_size]
            if _send_inputs(chunk) != len(chunk):
                return False
            if i + chunk_size < len(events):
                time.sleep(0.004)

        if press_enter and not self._aborted():
            time.sleep(0.012)
            self.press_key("enter")
        return not self._aborted()

    # ---------- Tier 0 OS Fast-Path ----------

    _start_menu_cache: dict[str, Path] | None = None
    _start_apps_cache: dict[str, str] | None = None

    @classmethod
    def discover_start_apps(cls, force_refresh: bool = False) -> dict[str, str]:
        """Lazily index ALL Windows 11 Start / MSIX / Store apps via Get-StartApps (Claude, WhatsApp, etc.)."""
        if cls._start_apps_cache is not None and not force_refresh:
            return cls._start_apps_cache
        found: dict[str, str] = {}
        try:
            import json as _json
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = _json.loads(proc.stdout)
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw:
                    nm = str(item.get("Name") or "").strip().lower()
                    aid = str(item.get("AppID") or "").strip()
                    if nm and aid and nm not in found:
                        found[nm] = aid
        except Exception:
            pass
        cls._start_apps_cache = found
        return found

    @classmethod
    def discover_start_menu_apps(cls, force_refresh: bool = False) -> dict[str, Path]:
        """Lazily index installed Windows Start Menu & Desktop .lnk shortcuts (~15ms once)."""
        if cls._start_menu_cache is not None and not force_refresh:
            return cls._start_menu_cache
        found: dict[str, Path] = {}
        roots = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path.home() / "Desktop",
        ]
        for root in roots:
            if not root or not root.exists():
                continue
            try:
                for lnk in root.rglob("*.lnk"):
                    stem = lnk.stem.strip().lower()
                    if stem and "uninstall" not in stem and stem not in found:
                        found[stem] = lnk
            except OSError:
                continue
        cls._start_menu_cache = found
        return found

    def open_app(self, app_name: str) -> tuple[bool, str]:
        """Launch any installed Windows app, Start Menu shortcut, or user folder instantly."""
        if self._aborted():
            return False, "Aborted"
        key = app_name.strip().lower()
        if not key:
            return False, "Missing app name"

        # 1. Common user folders (e.g. "downloads", "documents", "desktop", "pictures")
        folder_map = {
            "downloads": Path.home() / "Downloads",
            "download": Path.home() / "Downloads",
            "documents": Path.home() / "Documents",
            "desktop": Path.home() / "Desktop",
            "pictures": Path.home() / "Pictures",
            "videos": Path.home() / "Videos",
            "music": Path.home() / "Music",
        }
        if key in folder_map and folder_map[key].exists():
            try:
                os.startfile(str(folder_map[key]))  # type: ignore[attr-defined]
                return True, f"Opened folder {folder_map[key]}"
            except Exception as exc:
                return False, f"Could not open folder '{key}': {exc}"

        # 2. Fast-path built-in GUI aliases (explicitly mapped apps like chrome, notepad, calc, vscode)
        if key in APP_ALIASES:
            for cand in APP_ALIASES[key]:
                if cand.endswith(":"):
                    try:
                        os.startfile(cand)  # type: ignore[attr-defined]
                        return True, f"Opened URI {cand}"
                    except Exception:
                        continue
                resolved = cand if os.path.exists(cand) else shutil.which(cand)
                if resolved:
                    try:
                        subprocess.Popen([resolved], close_fds=True)
                        return True, f"Launched {resolved}"
                    except Exception:
                        continue

        # 3. Universal Start Menu .lnk GUI discovery (OBS, Steam, Discord, Photoshop, Word, etc.)
        shortcuts = self.discover_start_menu_apps()
        shortcut = shortcuts.get(key)
        if shortcut is None:
            # Prefer shortest name containing the requested app token
            matches = [p for name, p in shortcuts.items() if key in name]
            if matches:
                matches.sort(key=lambda p: len(p.stem))
                shortcut = matches[0]
        if shortcut is not None and shortcut.exists():
            try:
                os.startfile(str(shortcut))  # type: ignore[attr-defined]
                return True, f"Launched {shortcut.stem}"
            except Exception:
                pass

        # 4. Universal Windows 11 MSIX / Store / Start Apps GUI discovery (Claude, ChatGPT, WhatsApp, Photos, etc.)
        # Checked BEFORE generic PATH executables so npm CLI wrappers like Claude.CMD never hijack desktop apps!
        start_apps = self.discover_start_apps()
        app_id = start_apps.get(key)
        if app_id is None:
            app_matches = [(name, aid) for name, aid in start_apps.items() if key in name]
            if app_matches:
                app_matches.sort(key=lambda pair: len(pair[0]))
                app_id = app_matches[0][1]
        if app_id:
            # If this MSIX/Store desktop app already has a visible window open, bring it to foreground instantly
            for win in list_visible_windows():
                if key in win.title.lower() or key in win.process_name.lower():
                    if focus_window_by_hwnd(win.hwnd):
                        return True, f'Focused "{win.title}"'
            try:
                subprocess.Popen(
                    ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
                    close_fds=True,
                )
                return True, f"Launched {app_name} ({app_id})"
            except Exception:
                pass

        # 5. Generic PATH executable fallback (skip .cmd/.bat if already handled above)
        resolved = app_name.strip() if os.path.exists(app_name.strip()) else shutil.which(app_name.strip())
        if resolved:
            try:
                subprocess.Popen([resolved], close_fds=True)
                return True, f"Launched {resolved}"
            except Exception:
                pass

        # 6. Final fallback: Windows shell App Paths / Start lookup
        try:
            os.startfile(app_name.strip())  # type: ignore[attr-defined]
            return True, f"Started {app_name}"
        except Exception as exc:
            return False, f"Could not launch '{app_name}': {exc}"

    def open_url(self, url: str, prefer_browser: str = "") -> tuple[bool, str]:
        if self._aborted():
            return False, "Aborted"
        u = url.strip()
        if not (u.startswith("http://") or u.startswith("https://")):
            u = "https://" + u
        if prefer_browser:
            for cand in APP_ALIASES.get(prefer_browser.lower(), []):
                resolved = cand if os.path.exists(cand) else shutil.which(cand)
                if resolved:
                    try:
                        subprocess.Popen([resolved, u], close_fds=True)
                        return True, f"Opened {u} in {prefer_browser}"
                    except Exception:
                        break
        try:
            webbrowser.open(u)
            return True, f"Opened {u}"
        except Exception as exc:
            return False, f"Failed to open URL: {exc}"

    def focus_window(self, query: str) -> tuple[bool, str]:
        if self._aborted():
            return False, "Aborted"
        q = query.strip().lower()
        if not q:
            return False, "Missing window query"
        best = None
        best_score = 0
        for win in list_visible_windows():
            score = window_match_score(q, win.title, win.process_name)
            if score > best_score:  # ties keep the most recently used window
                best, best_score = win, score
        if best is None:
            return False, f"No open window matching '{query}'"
        ok = focus_window_by_hwnd(best.hwnd)
        return ok, f'Focused "{best.title}"' if ok else f'Could not focus "{best.title}"'

    def interruptible_wait(self, ms: int) -> bool:
        capped = min(2000, max(0, int(ms)))
        deadline = time.perf_counter() + capped / 1000.0
        while time.perf_counter() < deadline:
            if self._aborted():
                return False
            time.sleep(min(0.02, max(0.002, deadline - time.perf_counter())))
        return not self._aborted()
