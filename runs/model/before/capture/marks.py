"""Group large flat-colour regions and label them with local Windows OCR or UIA."""

from __future__ import annotations

from freefall.capture.screen import CapturedFrame, cv2
from freefall.capture.uia import UIElement


def _words(gray):
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.security.cryptography import CryptographicBuffer

    engine = OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        return []
    data = CryptographicBuffer.create_from_byte_array(gray.tobytes())
    h, w = gray.shape
    bitmap = SoftwareBitmap.create_copy_from_buffer(data, BitmapPixelFormat.GRAY8, w, h)
    try:
        result = engine.recognize_async(bitmap).get()
        words = []
        for line in result.lines:
            for word in line.words:
                r = word.bounding_rect
                words.append((r.x + r.width / 2, r.y + r.height / 2, word.text))
        return words
    finally:
        bitmap.close()


def visual_marks(frame: CapturedFrame, elements: list[UIElement]) -> list[UIElement]:
    if cv2 is None:
        return []
    # Connected blocks of saturated colour, including dim tinted drop targets.
    hsv = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (0, 130, 68), (179, 255, 255))
    mask |= cv2.inRange(hsv, (0, 65, 154), (179, 255, 255))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if (
            min(w, h) >= 36
            and w * h < frame.width * frame.height * 0.45
            and cv2.contourArea(contour) > w * h * 0.35
        ):
            boxes.append((x, y, w, h))
    if not 1 <= len(boxes) <= 24:
        return []
    ox, oy = frame.origin_x, frame.origin_y
    words = [(e.cx - ox, e.cy - oy, e.name) for e in elements if e.role == "text"]
    if not all(any(x <= a < x + w and y <= b < y + h for a, b, _ in words) for x, y, w, h in boxes):
        try:
            gray = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2GRAY)
            x0 = min(x for x, y, w, h in boxes)
            y0 = min(y for x, y, w, h in boxes)
            x1 = max(x + w for x, y, w, h in boxes)
            y1 = max(y + h for x, y, w, h in boxes)
            crop = gray[y0:y1, x0:x1]
            scale = 2 if max(crop.shape) < 1500 else 1
            crop = cv2.resize(crop, None, fx=scale, fy=scale)
            words.extend((x0 + a / scale, y0 + b / scale, s) for a, b, s in _words(crop))
        except (ImportError, OSError, RuntimeError):
            pass  # OCR is optional. Keep the visual marks.
    marks = []
    for i, (x, y, w, h) in enumerate(sorted(boxes), 1):
        labels = dict.fromkeys(s for a, b, s in words if x <= a < x + w and y <= b < y + h)
        label = " ".join(labels)[:64]
        l, t = ox + x, oy + y
        marks.append(UIElement(i, "region", label, "", (l, t, l + w, t + h), l + w // 2, t + h // 2))
    return marks
