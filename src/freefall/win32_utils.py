"""Low-level Win32 utilities: DPI awareness, window inspection, clipboard, and capture exclusion."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import threading
import time
import psutil

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

# DPI awareness
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

# System metrics
SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# Window styles & display affinity
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

DWMWA_EXTENDED_FRAME_BOUNDS = 9
SW_RESTORE = 9

# Clipboard
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

# Configure argtypes/restypes for 64-bit safety
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD


@dataclass(slots=True)
class WindowInfo:
    hwnd: int
    title: str
    process_name: str
    pid: int
    rect: tuple[int, int, int, int]  # (left, top, right, bottom)


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor DPI Awareness v2 so all Win32/UIA/DXGI coordinates match 1:1."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def get_primary_screen_size() -> tuple[int, int]:
    return (
        int(user32.GetSystemMetrics(SM_CXSCREEN)),
        int(user32.GetSystemMetrics(SM_CYSCREEN)),
    )


def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the entire virtual desktop."""
    x = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    y = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    w = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    h = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    if w <= 0 or h <= 0:
        w, h = get_primary_screen_size()
        return (0, 0, w, h)
    return (x, y, w, h)


def set_window_capture_excluded(hwnd: int, exclude: bool = True) -> bool:
    """Exclude window from Windows screen capture (DXGI/GDI) so overlay never pollutes vision."""
    if not hwnd:
        return False
    flag = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
    try:
        return bool(user32.SetWindowDisplayAffinity(int(hwnd), flag))
    except Exception:
        return False


def make_window_clickthrough(hwnd: int) -> None:
    """Apply click-through, non-activating, layered toolwindow styles to a Qt/Win32 HWND."""
    if not hwnd:
        return
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_long.restype = ctypes.c_ssize_t

    style = get_long(int(hwnd), GWL_EXSTYLE)
    new_style = style | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    set_long(int(hwnd), GWL_EXSTYLE, new_style)


_blocked_pids: dict[int, bool] = {}


def window_blocks_input(window) -> str:
    """Why Windows will refuse our clicks and keys in this window, in plain words, or "" when it will not."""
    if window is None:
        return ""
    if window.process_name.lower() in ("lockapp.exe", "logonui.exe"):
        return "The PC is locked, so I can't use it. Sign in and ask again"
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(window.hwnd), ctypes.byref(pid))
    if not pid.value or pid.value == kernel32.GetCurrentProcessId():
        return ""
    if pid.value not in _blocked_pids:
        if len(_blocked_pids) > 256:
            _blocked_pids.clear()
        _blocked_pids[pid.value] = _is_elevated(pid.value) and not ctypes.windll.shell32.IsUserAnAdmin()
    if _blocked_pids[pid.value]:
        name = window.title.split(" - ")[-1].strip()[:40] or window.process_name
        return f"{name} is running as administrator, so Windows won't let me control it"
    return ""


def _is_elevated(pid: int) -> bool:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    process = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    token = wintypes.HANDLE()
    try:
        if not adv.OpenProcessToken(process, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return ctypes.get_last_error() == 5  # access denied: a higher-privilege process
        elevated, size = wintypes.DWORD(), wintypes.DWORD()
        ok = adv.GetTokenInformation(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(size))
        return bool(ok and elevated.value)
    finally:
        if token:
            k32.CloseHandle(token)
        k32.CloseHandle(process)


def floating_window_at(x: int, y: int) -> bool:
    """True when another program's always-on-top window catches clicks at this screen point."""
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    root = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)
    if not root:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(root), ctypes.byref(pid))
    style = user32.GetWindowLongW(wintypes.HWND(root), GWL_EXSTYLE)
    return pid.value != kernel32.GetCurrentProcessId() and bool(style & WS_EX_TOPMOST)


def pass_clicks_through(hwnd: int, seconds: float) -> None:
    """Let mouse input fall through one of our own windows for a moment, then restore it."""
    get_long, set_long = user32.GetWindowLongPtrW, user32.SetWindowLongPtrW
    get_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_long.restype = ctypes.c_ssize_t
    set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_long.restype = ctypes.c_ssize_t
    set_long(hwnd, GWL_EXSTYLE, get_long(hwnd, GWL_EXSTYLE) | WS_EX_TRANSPARENT | WS_EX_LAYERED)

    def restore() -> None:
        set_long(hwnd, GWL_EXSTYLE, get_long(hwnd, GWL_EXSTYLE) & ~WS_EX_TRANSPARENT)

    timer = threading.Timer(seconds, restore)
    timer.daemon = True
    timer.start()


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    try:
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return (rect.left, rect.top, rect.right, rect.bottom)
    except Exception:
        pass
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (rect.left, rect.top, rect.right, rect.bottom)
    return (0, 0, 0, 0)


def get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_window_info(hwnd: int) -> WindowInfo | None:
    if not hwnd:
        return None
    title = get_window_title(hwnd)
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    proc_name = ""
    if pid.value:
        try:
            proc_name = psutil.Process(pid.value).name()
        except Exception:
            proc_name = ""
    rect = get_window_rect(hwnd)
    return WindowInfo(
        hwnd=int(hwnd),
        title=title,
        process_name=proc_name,
        pid=int(pid.value),
        rect=rect,
    )


def get_foreground_window_info() -> WindowInfo | None:
    hwnd = user32.GetForegroundWindow()
    return get_window_info(hwnd)


def list_visible_windows() -> list[WindowInfo]:
    """Enumerate top-level visible windows with non-empty titles."""
    windows: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title = get_window_title(hwnd).strip()
        if not title:
            return True
        info = get_window_info(hwnd)
        if info and (info.rect[2] - info.rect[0] > 40) and (info.rect[3] - info.rect[1] > 30):
            windows.append(info)
        return True

    user32.EnumWindows(_enum_cb, 0)
    return windows


def focus_window_by_hwnd(hwnd: int) -> bool:
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if user32.GetForegroundWindow() == hwnd:
        return True
    # Windows may deny a background process foreground activation. Retry once
    # with a balanced Alt tap only when the caller explicitly requests focus.
    if not user32.SetForegroundWindow(hwnd) and not (user32.GetAsyncKeyState(0x12) & 0x8000):
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
    try:
        user32.BringWindowToTop(hwnd)
    except Exception:
        pass
    user32.SetForegroundWindow(hwnd)
    for _ in range(10):
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.01)
    return False


def get_clipboard_sequence() -> int:
    """Counter Windows bumps on every clipboard write. Reading it does not open the clipboard."""
    return int(user32.GetClipboardSequenceNumber())


def get_clipboard_text() -> str | None:
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.01)
    return None


def set_clipboard_text(text: str) -> bool:
    data = (text + "\x00").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                if not hmem:
                    return False
                ptr = kernel32.GlobalLock(hmem)
                if not ptr:
                    kernel32.GlobalFree(hmem)
                    return False
                try:
                    ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(hmem)
                if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
                    kernel32.GlobalFree(hmem)
                    return False
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.01)
    return False
