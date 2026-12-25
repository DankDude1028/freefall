"""Core tests for Win32 SendInput struct layout, visual diff settle, UIA filtering, and capture encoding."""

import ctypes
import threading
import numpy as np

from freefall.capture.diff import compute_frame_diff, wait_for_ui_settle
from freefall.capture.screen import CapturedFrame
from freefall.capture.uia import filter_and_rank_elements
from freefall.input.executor import INPUT, screen_to_absolute


def test_win32_sendinput_struct_size():
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(INPUT) == expected


def test_screen_to_absolute_bounds():
    ax, ay = screen_to_absolute(0, 0)
    assert 0 <= ax <= 65535
    assert 0 <= ay <= 65535


def test_visual_diff_and_settle_fast_exit():
    base = np.zeros((90, 160), dtype=np.uint8)
    same = np.zeros((90, 160), dtype=np.uint8)
    changed = np.zeros((90, 160), dtype=np.uint8)
    changed[10:40, 20:80] = 200

    assert compute_frame_diff(base, same).changed is False
    assert compute_frame_diff(base, changed).changed is True

    # Simulate UI reacting on poll 2 then stabilizing immediately
    frames = [base, changed, changed, changed, changed, changed]
    idx = {"i": 0}

    def _grab():
        f = frames[min(idx["i"], len(frames) - 1)]
        idx["i"] += 1
        return f

    res = wait_for_ui_settle(_grab, base, poll_ms=15, stable_ms=40, max_wait_ms=300)
    assert res.saw_change is True
    assert res.settled is True
    assert res.aborted is False
    assert res.waited_ms < 250


def test_visual_diff_instant_abort():
    base = np.zeros((90, 160), dtype=np.uint8)
    ev = threading.Event()
    ev.set()
    res = wait_for_ui_settle(lambda: base, base, abort_event=ev)
    assert res.aborted is True
    assert res.waited_ms < 25


def test_uia_filter_masks_passwords_and_prioritizes_focus():
    raw = [
        {"role": "btn", "name": "Cancel", "value": "", "rect": (10, 10, 80, 40), "is_focused": False, "is_password": False},
        {"role": "btn", "name": "Cancel", "value": "", "rect": (11, 10, 81, 40), "is_focused": False, "is_password": False},  # dup
        {"role": "input", "name": "Password", "value": "hunter2", "rect": (10, 60, 200, 90), "is_focused": True, "is_password": True},
        {"role": "btn", "name": "Offscreen", "value": "", "rect": (-500, -500, -400, -450), "is_focused": False, "is_password": False},
    ]
    els = filter_and_rank_elements(raw, max_elements=10, screen_bounds=(0, 0, 1920, 1080))
    assert len(els) == 2
    pw = next(e for e in els if e.is_password)
    assert pw.value == ""
    assert "val=[PASSWORD]" in pw.format_line()
    assert "*focused*" in pw.format_line()


def test_captured_frame_encode_and_coordinate_mapping():
    rgb = np.full((1080, 1920, 3), 64, dtype=np.uint8)
    frame = CapturedFrame(rgb=rgb, origin_x=0, origin_y=0, width=1920, height=1080, capture_ms=2.1, backend="dxgi", timestamp=0.0)
    uri, ew, eh, enc_ms = frame.to_jpeg_base64(
        max_width=960, quality=75, som_boxes=[(1, (100, 100, 300, 200))], draw_coord_ruler=True
    )
    assert uri.startswith("data:image/jpeg;base64,")
    assert ew == 960
    assert eh == 540
    assert enc_ms >= 0.0
    assert frame.normalized_to_screen(500, 500) == (960, 540)


def test_voice_fft_spectrum_bands():
    from freefall.voice.audio import _compute_spectrum_bands

    t = np.linspace(0, 0.03, 480, dtype=np.float32)
    sine = 0.25 * np.sin(2.0 * np.pi * 440.0 * t)
    bands = _compute_spectrum_bands(sine, n_bands=14)
    assert len(bands) == 14
    assert all(0.05 <= b <= 1.0 for b in bands)
    assert max(bands) > 0.2

