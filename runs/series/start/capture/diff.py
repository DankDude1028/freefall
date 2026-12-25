"""Sub-millisecond visual diff & UI settle detector (eliminates blind sleeps)."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Callable

import numpy as np


@dataclass(slots=True)
class DiffMetrics:
    mean_abs_diff: float
    changed_ratio: float  # fraction of pixels differing by > pixel_threshold
    changed: bool


def compute_frame_diff(
    prev_thumb: np.ndarray,
    curr_thumb: np.ndarray,
    pixel_threshold: int = 12,
    ratio_threshold: float = 0.004,
) -> DiffMetrics:
    """Compute sub-millisecond visual difference between two grayscale thumbnails."""
    if prev_thumb.shape != curr_thumb.shape:
        return DiffMetrics(mean_abs_diff=255.0, changed_ratio=1.0, changed=True)

    diff = np.abs(curr_thumb.astype(np.int16) - prev_thumb.astype(np.int16))
    mean_diff = float(diff.mean())
    changed_ratio = float((diff > pixel_threshold).mean())
    return DiffMetrics(
        mean_abs_diff=mean_diff,
        changed_ratio=changed_ratio,
        changed=(changed_ratio >= ratio_threshold) or (mean_diff >= 2.2),
    )


@dataclass(slots=True)
class SettleResult:
    waited_ms: float
    saw_change: bool
    settled: bool
    aborted: bool


def wait_for_ui_settle(
    grab_thumb: Callable[[], np.ndarray],
    baseline_thumb: np.ndarray,
    poll_ms: int = 25,
    stable_ms: int = 85,
    max_wait_ms: int = 420,
    initial_change_grace_ms: int = 150,
    abort_event: threading.Event | None = None,
) -> SettleResult:
    """Wait until UI reacts to an action and finishes animating, then return immediately."""
    t_start = time.perf_counter()
    poll_s = max(0.010, poll_ms / 1000.0)
    stable_s = max(0.030, stable_ms / 1000.0)
    max_s = max(0.080, max_wait_ms / 1000.0)
    grace_s = max(0.050, initial_change_grace_ms / 1000.0)

    prev = baseline_thumb
    saw_change = False
    last_change_t = t_start

    while True:
        if abort_event is not None and abort_event.is_set():
            return SettleResult(
                waited_ms=(time.perf_counter() - t_start) * 1000.0,
                saw_change=saw_change,
                settled=False,
                aborted=True,
            )

        now = time.perf_counter()
        elapsed = now - t_start
        if elapsed >= max_s:
            return SettleResult(
                waited_ms=elapsed * 1000.0,
                saw_change=saw_change,
                settled=False,
                aborted=False,
            )

        time.sleep(min(poll_s, max(0.005, max_s - elapsed)))
        if abort_event is not None and abort_event.is_set():
            return SettleResult(
                waited_ms=(time.perf_counter() - t_start) * 1000.0,
                saw_change=saw_change,
                settled=False,
                aborted=True,
            )

        curr = grab_thumb()
        now = time.perf_counter()
        elapsed = now - t_start

        if not saw_change:
            vs_base = compute_frame_diff(baseline_thumb, curr)
            if vs_base.changed:
                saw_change = True
                last_change_t = now
            elif elapsed >= grace_s:
                # Action caused no visible pixel delta (e.g., focus or silent hotkey); don't stall
                return SettleResult(
                    waited_ms=elapsed * 1000.0,
                    saw_change=False,
                    settled=True,
                    aborted=False,
                )
        else:
            vs_prev = compute_frame_diff(prev, curr)
            if vs_prev.changed:
                last_change_t = now
            elif (now - last_change_t) >= stable_s:
                return SettleResult(
                    waited_ms=elapsed * 1000.0,
                    saw_change=True,
                    settled=True,
                    aborted=False,
                )

        prev = curr
