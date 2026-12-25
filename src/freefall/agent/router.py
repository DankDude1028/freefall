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
    r"red|blue|green|yellow|color|icon|image|photo|picture|chart|graph|diagram|video|youtube|thumbnail|watch|canvas|draw)\b",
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
        zoom_center: tuple[int, int] | None = None,
    ) -> PerceptionBundle:
        uia_snap = self._uia.snapshot() if self._cfg.uia.enabled else UISnapshot(window=None)
        content_controls = uia_snap.non_chrome_interactive_count
        text_nodes = [e for e in uia_snap.elements if e.role == "text" and e.name]
        # A text-rich prose document/article/wiki (long sentences/paragraphs) is scrollable content,
        # whereas short labels on a draggable card board (Kanban/Trello) or canvas still need visual_marks!
        total_text_chars = sum(len(e.name) for e in text_nodes)
        long_paras = sum(1 for e in text_nodes if len(e.name) >= 65)
        has_rich_dom_text = total_text_chars >= 480 and long_paras >= 3
        sparse_uia = content_controls < self._cfg.uia.min_elements_for_uia_only and not has_rich_dom_text
        # Only treat as pure-pixel surface when there are zero real controls AND no long prose article text
        pure_visual_surface = content_controls == 0 and not has_rich_dom_text

        win_title_low = uia_snap.window.title.lower() if uia_snap.window else ""
        is_media_grid = any(tok in win_title_low for tok in ("youtube", "netflix", "twitch", "spotify"))
        wants_visual = (
            force_vision
            or zoom_center is not None
            or is_media_grid
            or bool(VISUAL_INTENT_RE.search(goal))
            or (sparse_uia and not any(
                e.name and not e.is_chrome and e.role not in ('doc', 'text') and e.name.casefold() in goal.casefold()
                for e in uia_snap.elements))
        )

        if wants_visual and vision_available:
            if zoom_center is not None:
                frame = self._capturer.grab_zoom(zoom_center[0], zoom_center[1])
                marks = visual_marks(frame, uia_snap.elements)
                if marks:
                    uia_snap.elements = marks + [e for e in uia_snap.elements if e.role == "text"]
                data_uri, _, _, encode_ms = frame.to_jpeg_base64(
                    max_width=self._cfg.speed.vision_max_width,
                    quality=min(90, self._cfg.speed.vision_jpeg_quality + 8),
                    som_boxes=uia_snap.som_boxes(),
                    draw_coord_ruler=True,
                )
                return PerceptionBundle(
                    tier="Tier 2 Vision (Zoom)",
                    uia=uia_snap,
                    frame=frame,
                    image_data_uri=data_uri,
                    capture_ms=frame.capture_ms,
                    encode_ms=encode_ms,
                    vision_only_surface=True,
                )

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
            if sparse_uia and not force_vision:
                marks = visual_marks(
                    frame,
                    uia_snap.elements,
                    exclude_existing_uia=not pure_visual_surface,
                )
                if marks:
                    if pure_visual_surface:
                        uia_snap.elements = marks + [e for e in uia_snap.elements if e.role == "text"]
                    else:
                        # Hybrid embedded canvas (e.g. Figma/Excalidraw/Arena with a 1-3 button navbar):
                        # preserve real UIA controls as #1..#k and append visual canvas targets as #(k+1)..#m.
                        existing_interactive = [e for e in uia_snap.elements if e.role != "text"]
                        text_els = [e for e in uia_snap.elements if e.role == "text"]
                        next_id = max((e.id for e in existing_interactive), default=0) + 1
                        for offset, m in enumerate(marks):
                            m.id = next_id + offset
                        uia_snap.elements = existing_interactive + marks + text_els
            # Draw Set-of-Mark boxes when real controls/regions exist; draw 0..1000 precision ruler on pure pixel surfaces
            som_boxes = uia_snap.som_boxes()
            data_uri, _, _, encode_ms = frame.to_jpeg_base64(
                max_width=self._cfg.speed.vision_max_width,
                quality=self._cfg.speed.vision_jpeg_quality,
                som_boxes=som_boxes,
                draw_coord_ruler=pure_visual_surface or not som_boxes,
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
