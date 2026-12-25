"""3-Tier hybrid perception router: decides between Tier 1 UIA-only vs Tier 2 Vision+UIA."""

from __future__ import annotations

from dataclasses import dataclass
import re

from freefall.capture.marks import visual_marks
from freefall.capture.screen import CapturedFrame, ScreenCapturer
from freefall.capture.uia import UIAExtractor, UISnapshot
from freefall.config import FreefallConfig

VISUAL_INTENT_RE = re.compile(
    r"\b(look|see|what'?s on|what is on|screen|circle|highlight|annotate|point to|"
    r"red|blue|green|yellow|color|icon|image|photo|picture|chart|graph|diagram|video|canvas|draw)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PerceptionBundle:
    tier: str  # "Tier 1 UIA" or "Tier 2 Vision"
    uia: UISnapshot
    frame: CapturedFrame | None
    image_data_uri: str | None
    capture_ms: float
    encode_ms: float
    vision_only_surface: bool = False


class PerceptionRouter:
    """Dynamically selects ultra-fast UIA-only or Vision+UIA perception per step."""

    def __init__(
        self,
        cfg: FreefallConfig,
        capturer: ScreenCapturer,
        uia: UIAExtractor,
    ) -> None:
        self._cfg = cfg
        self._capturer = capturer
        self._uia = uia

    def capture_step(
        self,
        goal: str,
        vision_available: bool,
        force_vision: bool = False,
    ) -> PerceptionBundle:
        uia_snap = self._uia.snapshot() if self._cfg.uia.enabled else UISnapshot(window=None)
        content_controls = uia_snap.non_chrome_interactive_count
        sparse_uia = content_controls < self._cfg.uia.min_elements_for_uia_only
        # Only hide ELEMENTS when there are literally ZERO real interactive controls (pure canvas/game/image)
        pure_visual_surface = content_controls == 0

        wants_visual = (
            force_vision
            or bool(VISUAL_INTENT_RE.search(goal))
            or (sparse_uia and not any(
                e.name and not e.is_chrome and e.role not in ('doc', 'text') and e.name.casefold() in goal.casefold()
                for e in uia_snap.elements))
        )

        if wants_visual and vision_available:
            region = None
            if (
                self._cfg.speed.vision_prefer_active_window
                and uia_snap.window is not None
                and not force_vision
            ):
                l, t, r, b = uia_snap.window.rect
                if (r - l) >= 400 and (b - t) >= 300:
                    region = (l, t, r, b)
            frame = self._capturer.grab(region=region)
            if pure_visual_surface and not force_vision and region and VISUAL_INTENT_RE.search(goal):
                marks = visual_marks(frame, uia_snap.elements)
                if marks:
                    uia_snap.elements = marks + [e for e in uia_snap.elements if e.role == "text"]
            # Draw Set-of-Mark boxes when real controls exist; on pure-pixel canvases draw 0..1000 precision ruler!
            som_boxes = uia_snap.som_boxes()
            data_uri, _, _, encode_ms = frame.to_jpeg_base64(
                max_width=self._cfg.speed.vision_max_width,
                quality=self._cfg.speed.vision_jpeg_quality,
                som_boxes=som_boxes,
                draw_coord_ruler=pure_visual_surface,
            )
            return PerceptionBundle(
                tier="Tier 2 Vision",
                uia=uia_snap,
                frame=frame,
                image_data_uri=data_uri,
                capture_ms=frame.capture_ms,
                encode_ms=encode_ms,
                vision_only_surface=pure_visual_surface,
            )

        return PerceptionBundle(
            tier="Tier 1 UIA",
            uia=uia_snap,
            frame=None,
            image_data_uri=None,
            capture_ms=0.0,
            encode_ms=0.0,
            vision_only_surface=False,
        )
