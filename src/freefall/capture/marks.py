"""Universal visual region detector: combines color contours, monochrome border detection, and native Windows WinRT OCR."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

from freefall.capture.screen import CapturedFrame, cv2
from freefall.capture.uia import UIElement

_OCR_POOL: ThreadPoolExecutor | None = None
_OCR_ENGINE_TLS = threading.local()


def _get_ocr_engine():
    engine = getattr(_OCR_ENGINE_TLS, "engine", None)
    if engine is None:
        from winrt.windows.media.ocr import OcrEngine

        engine = OcrEngine.try_create_from_user_profile_languages()
        _OCR_ENGINE_TLS.engine = engine
    return engine


def _run_mta(fn, *args):
    """Run WinRT OCR directly on MTA threads; transparently bounce to an MTA worker if called on STA."""
    global _OCR_POOL
    try:
        return fn(*args)
    except RuntimeError as exc:
        if "single-threaded apartment" not in str(exc).lower():
            raise
        if _OCR_POOL is None:
            _OCR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="freefall-ocr")
        return _OCR_POOL.submit(fn, *args).result(timeout=4.0)


def _winrt_words_sync(crop) -> list[tuple[float, float, str]]:
    """Run local Windows WinRT OCR returning word centers (cx, cy, text) inside crop."""
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.security.cryptography import CryptographicBuffer

    engine = _get_ocr_engine()
    if not engine:
        return []
    data = CryptographicBuffer.create_from_byte_array(crop.tobytes())
    h, w = crop.shape
    bitmap = SoftwareBitmap.create_copy_from_buffer(data, BitmapPixelFormat.GRAY8, w, h)
    try:
        result = engine.recognize_async(bitmap).get()
        return [
            (
                word.bounding_rect.x + word.bounding_rect.width / 2.0,
                word.bounding_rect.y + word.bounding_rect.height / 2.0,
                word.text,
            )
            for line in result.lines
            for word in line.words
        ]
    finally:
        bitmap.close()


def _winrt_words(crop) -> list[tuple[float, float, str]]:
    return _run_mta(_winrt_words_sync, crop)


_words = _winrt_words


def _ocr_lines_sync(gray) -> list[tuple[int, int, int, int, str]]:
    """Run local Windows WinRT OCR (~15-25ms) returning spatially distinct label boxes (x, y, w, h, text).

    Splits words on the same horizontal row when separated by a wide gap (> 2.2x line height)
    so separate toolbar buttons or diagram nodes on the same y-level never merge into one label.
    """
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.security.cryptography import CryptographicBuffer

    engine = _get_ocr_engine()
    if not engine:
        return []
    data = CryptographicBuffer.create_from_byte_array(gray.tobytes())
    h, w = gray.shape
    bitmap = SoftwareBitmap.create_copy_from_buffer(data, BitmapPixelFormat.GRAY8, w, h)
    try:
        result = engine.recognize_async(bitmap).get()
        items: list[tuple[int, int, int, int, str]] = []
        for line in result.lines:
            words = sorted(list(line.words), key=lambda w_obj: w_obj.bounding_rect.x)
            if not words:
                continue
            avg_h = max(10.0, sum(w_obj.bounding_rect.height for w_obj in words) / len(words))
            gap_thresh = max(24.0, avg_h * 2.2)
            groups: list[list] = [[words[0]]]
            for prev_w, cur_w in zip(words, words[1:]):
                gap = cur_w.bounding_rect.x - (prev_w.bounding_rect.x + prev_w.bounding_rect.width)
                if gap > gap_thresh:
                    groups.append([cur_w])
                else:
                    groups[-1].append(cur_w)
            for grp in groups:
                x0 = min(w_obj.bounding_rect.x for w_obj in grp)
                y0 = min(w_obj.bounding_rect.y for w_obj in grp)
                x1 = max(w_obj.bounding_rect.x + w_obj.bounding_rect.width for w_obj in grp)
                y1 = max(w_obj.bounding_rect.y + w_obj.bounding_rect.height for w_obj in grp)
                txt = " ".join(w_obj.text for w_obj in grp).strip()
                if txt:
                    items.append((int(x0), int(y0), max(8, int(x1 - x0)), max(8, int(y1 - y0)), txt))
        return items
    finally:
        bitmap.close()


def _ocr_lines(gray) -> list[tuple[int, int, int, int, str]]:
    return _run_mta(_ocr_lines_sync, gray)


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / max(1, union)


def _dedup_boxes(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    # Keep distinct non-overlapping (or smaller inner) boxes cleanly
    boxes = sorted(boxes, key=lambda b: b[2] * b[3])
    kept: list[tuple[int, int, int, int]] = []
    for box in boxes:
        if any(_iou(box, prev) > 0.65 for prev in kept):
            continue
        kept.append(box)
    return kept


def _detect_color_boxes(frame: CapturedFrame) -> list[tuple[int, int, int, int]]:
    hsv = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (0, 130, 68), (179, 255, 255))
    mask |= cv2.inRange(hsv, (0, 65, 154), (179, 255, 255))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[tuple[int, int, int, int]] = []
    max_area = frame.width * frame.height * 0.45
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if frame.height > 300 and y < 32:
            continue
        if min(w, h) >= 34 and w * h < max_area and cv2.contourArea(contour) > w * h * 0.35:
            boxes.append((x, y, w, h))
    return _dedup_boxes(boxes)


def _prep_ocr_gray(gray):
    """Windows WinRT OCR reads dark-on-light text far more accurately; invert dark-mode canvases."""
    return (255 - gray) if float(gray.mean()) < 115.0 else gray


def _detect_monochrome_boxes(gray, frame_w: int, frame_h: int) -> list[tuple[int, int, int, int]]:
    """Detect outlined monochrome/light-mode or dark low-contrast boxes while ignoring background grids."""
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    max_area = frame_w * frame_h * 0.25

    def _scan(lo: int, hi: int) -> list[tuple[int, int, int, int]]:
        edges = cv2.Canny(gray, lo, hi)
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        found: list[tuple[int, int, int, int]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            area = w * h
            if not (34 <= w <= frame_w * 0.55 and 24 <= h <= frame_h * 0.45 and area < max_area):
                continue
            if frame_h > 300 and y < 32:
                continue
            peri = cv2.arcLength(contour, True)
            if peri < 90:
                continue
            approx = cv2.approxPolyDP(contour, 0.04 * peri, True)
            if 3 <= len(approx) <= 14 and cv2.contourArea(contour) > area * 0.50:
                found.append((x, y, w, h))
        found = _dedup_boxes(found)
        # Filter out repeating uniform background grid tiles (e.g., 44x44 graph-paper cells)
        if len(found) > 16:
            buckets: dict[tuple[int, int], int] = {}
            for _, _, w, h in found:
                key = (w // 6, h // 6)
                buckets[key] = buckets.get(key, 0) + 1
            found = [b for b in found if buckets[(b[2] // 6, b[3] // 6)] < 12]
        return found

    # Try crisp threshold first (ignores faint 1px background gridlines), fall back to ultra-subtle borders
    boxes = _scan(48, 125)
    if not (1 <= len(boxes) <= 28):
        boxes = _scan(25, 80)
    return boxes


def _point_in_rects(x: float, y: float, rects: list[tuple[int, int, int, int]], pad: int = 4) -> bool:
    return any((l - pad) <= x <= (r + pad) and (t - pad) <= y <= (b + pad) for l, t, r, b in rects)


def _drop_enclosing_containers(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Discard outer container boxes (e.g., toolbar frames or sidebar panels) that enclose >= 2 smaller targets."""
    if len(boxes) <= 1:
        return boxes
    kept: list[tuple[int, int, int, int]] = []
    for idx, (x, y, w, h) in enumerate(boxes):
        contained = sum(
            1
            for j, (bx, by, bw, bh) in enumerate(boxes)
            if j != idx and (x - 4) <= bx and (y - 4) <= by and (bx + bw) <= (x + w + 4) and (by + bh) <= (y + h + 4)
        )
        if contained >= 2:
            continue
        kept.append((x, y, w, h))
    return kept


def visual_marks(
    frame: CapturedFrame,
    elements: list[UIElement],
    exclude_existing_uia: bool = False,
) -> list[UIElement]:
    """Detect interactive visual targets on ANY theme (dark neon, light monochrome, or hybrid embedded canvas) and label with local OCR."""
    if cv2 is None:
        return []

    gray = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2GRAY)
    ox, oy = frame.origin_x, frame.origin_y

    # Local rects of existing UIA elements (non-doc, non-chrome) so hybrid pages never duplicate DOM navbars/pills
    existing_uia_rects: list[tuple[int, int, int, int]] = [
        (e.rect[0] - ox, e.rect[1] - oy, e.rect[2] - ox, e.rect[3] - oy)
        for e in elements
        if e.role != "doc" and not e.is_chrome
    ]
    existing_interactive_boxes: list[tuple[int, int, int, int]] = [
        (e.rect[0] - ox, e.rect[1] - oy, max(1, e.rect[2] - e.rect[0]), max(1, e.rect[3] - e.rect[1]))
        for e in elements
        if e.role not in ("text", "doc") and not e.is_chrome
    ]

    body_top = 0
    if exclude_existing_uia and existing_uia_rects:
        header_bottoms = [b for _, _, _, b in existing_uia_rects if 0 < b < int(frame.height * 0.35)]
        if header_bottoms:
            # Clear the sticky navbar's bottom CSS padding/border/progress bar so WinRT OCR starts cleanly in the workspace
            body_top = min(max(header_bottoms) + 16, max(0, frame.height - 80))

    def _filter_uia(cand: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
        if not (exclude_existing_uia and (existing_uia_rects or existing_interactive_boxes)):
            return cand
        return [
            b
            for b in cand
            if not _point_in_rects(b[0] + b[2] / 2.0, b[1] + b[3] / 2.0, existing_uia_rects)
            and not any(_iou(b, ib) > 0.25 for ib in existing_interactive_boxes)
        ]

    color_boxes = _filter_uia(_detect_color_boxes(frame))
    color_box_set: set[tuple[int, int, int, int]] = set()

    def _mono_for_content() -> list[tuple[int, int, int, int]]:
        if body_top > 0:
            sub = gray[body_top:, :]
            found = [(x, y + body_top, w, h) for x, y, w, h in _detect_monochrome_boxes(sub, sub.shape[1], sub.shape[0])]
            return _filter_uia(found)
        return _filter_uia(_detect_monochrome_boxes(gray, frame.width, frame.height))

    # If color segmentation found nothing (or too many fragments), run universal monochrome box detection
    if not (1 <= len(color_boxes) <= 24):
        boxes = _mono_for_content()
    else:
        color_box_set = set(color_boxes)
        boxes = list(color_boxes)
        if len(boxes) <= 6:
            # Supplement sparse color accents with monochrome boxes (e.g., active highlight + muted canvas nodes)
            mono = _mono_for_content()
            if 1 <= len(mono) <= 24:
                boxes = _dedup_boxes(boxes + mono)

    boxes = _drop_enclosing_containers(boxes)

    words: list[tuple[float, float, str]] = [
        (e.cx - ox, e.cy - oy, e.name) for e in elements if e.role == "text" and e.name
    ]

    # Step 1: Fast per-polarity 2x tight-crop OCR over detected boxes (crucial for bright colored icons on dark canvases)
    unlabeled_boxes = [
        b for b in boxes if not any(b[0] <= a < b[0] + b[2] and b[1] <= y < b[1] + b[3] for a, y, _ in words)
    ]
    if unlabeled_boxes:
        if _words is _winrt_words:
            groups: list[list[tuple[int, int, int, int]]] = [[], []]
            for b in unlabeled_boxes:
                bx, by, bw, bh = b
                patch = gray[by : by + bh, bx : bx + bw]
                groups[1 if (patch.size and float(patch.mean()) < 115.0) else 0].append(b)
            for is_dark, grp in enumerate(groups):
                if not grp:
                    continue
                left = min(x for x, _, _, _ in grp)
                top = min(y for _, y, _, _ in grp)
                right = max(x + w for x, _, w, _ in grp)
                bottom = max(y + h for _, y, _, h in grp)
                crop = cv2.resize(gray[top:bottom, left:right], None, fx=2, fy=2)
                if is_dark:
                    crop = 255 - crop
                try:
                    words.extend((left + a / 2.0, top + b / 2.0, s) for a, b, s in _words(crop))
                except (ImportError, OSError, RuntimeError):
                    pass
        else:
            left = min(x for x, _, _, _ in unlabeled_boxes)
            top = min(y for _, y, _, _ in unlabeled_boxes)
            right = max(x + w for x, _, w, _ in unlabeled_boxes)
            bottom = max(y + h for _, y, _, h in unlabeled_boxes)
            crop = cv2.resize(gray[top:bottom, left:right], None, fx=2, fy=2)
            try:
                words.extend((left + a / 2.0, top + b / 2.0, s) for a, b, s in _words(crop))
            except (ImportError, OSError, RuntimeError):
                pass

    # Step 2: 2x WinRT OCR over content area — catches subtle/borderless toolbar buttons missed by Canny.
    # Skip anything geometrically inside existing UIA elements so DOM navbars never become fake regions.
    uia_text_exact = {e.name.casefold() for e in elements if e.role == "text" and e.name}
    if _words is _winrt_words:
        try:
            sub_gray = gray[body_top:, :]
            if sub_gray.size > 0:
                scale = 2 if max(sub_gray.shape) < 1500 else 1
                ocr_img = cv2.resize(sub_gray, None, fx=scale, fy=scale) if scale > 1 else sub_gray
                ocr_img = _prep_ocr_gray(ocr_img)
                for rx, ry, rw, rh, txt in _ocr_lines(ocr_img):
                    x = int(rx / scale)
                    y = int(ry / scale) + body_top
                    w = max(12, int(rw / scale))
                    h = max(12, int(rh / scale))
                    if frame.height > 300 and y < 34:
                        continue
                    cx_o, cy_o = x + w / 2.0, y + h / 2.0
                    if exclude_existing_uia and _point_in_rects(cx_o, cy_o, existing_uia_rects):
                        continue
                    words.append((cx_o, cy_o, txt))
                    txt_low = txt.casefold()
                    if not exclude_existing_uia and txt_low in uia_text_exact:
                        continue
                    # Only consider the label already boxed if a reasonably tight box covers it (not a wide container toolbar)
                    tightly_boxed = any(
                        bx <= cx_o < bx + bw
                        and by <= cy_o < by + bh
                        and bw <= max(260, w * 3.2)
                        and bh <= max(140, h * 4.5)
                        for bx, by, bw, bh in boxes
                    )
                    if len(txt) <= 36 and not tightly_boxed:
                        pad_x, pad_y = 14, 10
                        bx = max(0, x - pad_x)
                        by = max(0, y - pad_y)
                        bw = min(frame.width - bx, w + 2 * pad_x)
                        bh = min(frame.height - by, h + 2 * pad_y)
                        boxes.append((bx, by, bw, bh))
        except (ImportError, OSError, RuntimeError):
            pass

    boxes = _drop_enclosing_containers(_dedup_boxes(boxes))
    if not boxes:
        return []

    # Cap at 28 cleanest regions sorted top-to-bottom / left-to-right (prioritizing labeled targets)
    enriched: list[tuple[int, int, int, int, str, bool]] = []
    for box in boxes:
        x, y, w, h = box
        labels = dict.fromkeys(s for a, b, s in words if x <= a < x + w and y <= b < y + h)
        label = " ".join(labels).strip()[:64]
        is_color = box in color_box_set
        enriched.append((x, y, w, h, label, is_color))

    # When a diagram/whiteboard has labeled buttons/nodes, drop unlabeled hollow monochrome grid fragments
    # while keeping solid colored icons/shapes intact.
    if sum(1 for item in enriched if item[4]) >= 2:
        enriched = [item for item in enriched if item[4] or item[5]]

    enriched.sort(key=lambda item: (0 if item[4] else 1, item[1] // 24, item[0]))
    enriched = enriched[:28]
    enriched.sort(key=lambda item: (item[1] // 24, item[0]))

    marks: list[UIElement] = []
    for i, (x, y, w, h, label, _) in enumerate(enriched, 1):
        l, t = ox + x, oy + y
        marks.append(UIElement(i, "region", label, "", (l, t, l + w, t + h), l + w // 2, t + h // 2))
    return marks
