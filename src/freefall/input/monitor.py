"""Sub-millisecond Win32 low-level mouse & keyboard monitor for instant physical override, double-Esc kill switch, and global hotkeys."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import threading
import time
from typing import Callable

from freefall.input.executor import ULONG_PTR

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_QUIT = 0x0012

LLMHF_INJECTED = 0x00000001
LLMHF_LOWER_IL_INJECTED = 0x00000002
LLKHF_INJECTED = 0x00000010
LLKHF_LOWER_IL_INJECTED = 0x00000002

VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_SHIFT = 0x10
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_S = 0x53

_MODIFIER_KEYS = frozenset(
    (VK_CONTROL, VK_LCONTROL, VK_RCONTROL, VK_SHIFT, VK_LSHIFT, VK_RSHIFT, VK_MENU, VK_LMENU, VK_RMENU)
)

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HardwareSafetyMonitor:
    """Native Win32 hook thread delivering <1ms human mouse override, Double-Esc abort, PTT & HUD hotkeys."""

    def __init__(
        self,
        mouse_override_px: int = 22,
        keyboard_override: bool = True,
        double_esc_window_ms: int = 450,
        on_human_override: Callable[[str], None] | None = None,
        on_kill_switch: Callable[[str], None] | None = None,
        on_ptt_down: Callable[[], None] | None = None,
        on_ptt_up: Callable[[], None] | None = None,
        on_toggle_hud: Callable[[], None] | None = None,
    ) -> None:
        self._mouse_override_px = max(8, mouse_override_px)
        self._keyboard_override = keyboard_override
        self._double_esc_s = max(0.15, double_esc_window_ms / 1000.0)
        self._on_human_override = on_human_override
        self._on_kill_switch = on_kill_switch
        self._on_ptt_down = on_ptt_down
        self._on_ptt_up = on_ptt_up
        self._on_toggle_hud = on_toggle_hud

        self.abort_event = threading.Event()
        # When the person last touched the mouse or keyboard, and last clicked or typed.
        self.last_human_input: float = 0.0
        self.last_human_commit: float = 0.0
        self._agent_acting = False
        self._mouse_anchor: tuple[int, int] | None = None
        self._last_esc_t: float = 0.0

        # Track physical modifier states inside the hook (fast, zero GetAsyncKeyState syscalls)
        self._ctrl_down = False
        self._alt_down = False
        self._shift_down = False
        self._ptt_active = False

        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._mouse_hook = None
        self._kbd_hook = None
        self._mouse_proc = None
        self._kbd_proc = None

    def set_agent_acting(self, active: bool) -> None:
        """Arm or disarm physical mouse override monitoring."""
        # Only a new goal may clear a physical stop. Re-arming between
        # perception steps must preserve both the stop and the mouse anchor.
        if active != self._agent_acting:
            self._mouse_anchor = None
        self._agent_acting = active

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="freefall-win32-hooks", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def _fire_async(self, cb: Callable | None, *args) -> None:
        """Never run arbitrary callbacks synchronously inside a Windows LL hook."""
        if cb is None:
            return
        threading.Thread(target=cb, args=args, daemon=True).start()

    def _run_loop(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())

        def _mouse_cb(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                injected = bool(info.flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED))
                if not injected:
                    self.last_human_input = time.perf_counter()
                    if w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
                        self.last_human_commit = self.last_human_input
                if not injected and self._agent_acting and not self.abort_event.is_set():
                    if w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
                        self.abort_event.set()
                        self._agent_acting = False
                        self._fire_async(self._on_human_override, "Physical mouse click")
                    elif w_param == WM_MOUSEMOVE:
                        px, py = int(info.pt.x), int(info.pt.y)
                        if self._mouse_anchor is None:
                            self._mouse_anchor = (px, py)
                        else:
                            dist = math.hypot(px - self._mouse_anchor[0], py - self._mouse_anchor[1])
                            if dist >= self._mouse_override_px:
                                self.abort_event.set()
                                self._agent_acting = False
                                self._fire_async(self._on_human_override, "Physical mouse movement")
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        def _kbd_cb(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(info.flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                if not injected:
                    vk = int(info.vkCode)
                    is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

                    if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
                        self._ctrl_down = is_down
                        if is_up and self._ptt_active:
                            self._ptt_active = False
                            self._fire_async(self._on_ptt_up)
                    elif vk in (VK_MENU, VK_LMENU, VK_RMENU):
                        self._alt_down = is_down
                    elif vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
                        self._shift_down = is_down

                    if is_down:
                        self.last_human_input = time.perf_counter()
                        # Double-Esc kill switch
                        if vk == VK_ESCAPE:
                            now = time.perf_counter()
                            if (now - self._last_esc_t) <= self._double_esc_s:
                                self._last_esc_t = 0.0
                                self.abort_event.set()
                                self._agent_acting = False
                                self._fire_async(self._on_kill_switch, "Double-Esc kill switch")
                            else:
                                self._last_esc_t = now

                        # Ctrl+Alt+Shift+S hard kill chord
                        elif vk == VK_S and self._ctrl_down and self._alt_down and self._shift_down:
                            self.abort_event.set()
                            self._agent_acting = False
                            self._fire_async(self._on_kill_switch, "Ctrl+Alt+Shift+S emergency stop")

                        # Ctrl+Space Push-to-Talk hold
                        elif vk == VK_SPACE and self._ctrl_down and not self._alt_down:
                            if not self._ptt_active:
                                self._ptt_active = True
                                self._fire_async(self._on_ptt_down)
                            return 1  # swallow Ctrl+Space so target app doesn't insert stray spaces

                        # Alt+Space Toggle / Focus HUD
                        elif vk == VK_SPACE and self._alt_down and not self._ctrl_down:
                            self._fire_async(self._on_toggle_hud)
                            return 1  # swallow Alt+Space so Windows system menu doesn't pop up

                        elif vk not in _MODIFIER_KEYS and not self._agent_acting:
                            self.last_human_commit = self.last_human_input

                        # Physical typing override (matches Skydive): any non-modifier physical keypress yields control
                        elif (
                            self._keyboard_override
                            and self._agent_acting
                            and not self.abort_event.is_set()
                            and vk not in _MODIFIER_KEYS
                        ):
                            self.last_human_commit = self.last_human_input
                            self.abort_event.set()
                            self._agent_acting = False
                            self._fire_async(self._on_human_override, "Physical keyboard typing")

                    elif is_up:
                        if vk == VK_SPACE and self._ptt_active:
                            self._ptt_active = False
                            self._fire_async(self._on_ptt_up)
                            return 1

            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        self._mouse_proc = HOOKPROC(_mouse_cb)
        self._kbd_proc = HOOKPROC(_kbd_cb)
        self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)
        self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, None, 0)
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if self._mouse_hook:
                user32.UnhookWindowsHookEx(self._mouse_hook)
                self._mouse_hook = None
            if self._kbd_hook:
                user32.UnhookWindowsHookEx(self._kbd_hook)
                self._kbd_hook = None
            self._thread_id = 0
