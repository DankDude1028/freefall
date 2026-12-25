"""Capture subsystem exports."""

from freefall.capture.diff import DiffMetrics, SettleResult, compute_frame_diff, wait_for_ui_settle
from freefall.capture.screen import CapturedFrame, ScreenCapturer
from freefall.capture.uia import UIAExtractor, UIElement, UISnapshot

__all__ = [
    "CapturedFrame",
    "DiffMetrics",
    "ScreenCapturer",
    "SettleResult",
    "UIAExtractor",
    "UIElement",
    "UISnapshot",
    "compute_frame_diff",
    "wait_for_ui_settle",
]
