"""Live Karaoke Speculative Speech Pill Bar — renders pre-speech clause locks + negative latency badge."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget


@dataclass
class _SpeechPill:
    pill_id: str
    label: str
    state: str  # "locked" | "executing" | "verified" | "cancelled"
    latency_ms: float
    created_at: float


class SpeculativeSpeechPillBar(QWidget):
    """60 FPS animated karaoke voice rail showing live partial speech + speculative pre-execution pills."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pills: list[_SpeechPill] = []
        self._trailing_text: str = ""
        self._final_transcript: str = ""
        self._stt_ms: float = 0.0
        self._speech_start_ts: float = 0.0
        self._first_verified_ts: float = 0.0
        self._ahead_ms: float = 0.0
        self._listening: bool = False
        self._gen: int = 0
        self._phase: float = 0.0

        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setVisible(False)

    def start_listening(self) -> None:
        self._gen += 1
        self._pills.clear()
        self._trailing_text = "Listening… speak naturally (release Ctrl+Space to fire)"
        self._final_transcript = ""
        self._stt_ms = 0.0
        self._speech_start_ts = time.perf_counter()
        self._first_verified_ts = 0.0
        self._ahead_ms = 0.0
        self._listening = True
        self.setVisible(True)
        self.update()

    def set_preview(self, text: str) -> None:
        if not self._listening:
            return
        self._trailing_text = text.strip()
        self.setVisible(True)
        self.update()

    def upsert_pill(self, pill_id: str, label: str, state: str, latency_ms: float = 0.0) -> None:
        now = time.perf_counter()
        if state == "verified" and self._first_verified_ts == 0.0:
            self._first_verified_ts = now
        for p in self._pills:
            if p.pill_id == pill_id:
                p.label = label
                p.state = state
                p.latency_ms = latency_ms
                self.setVisible(True)
                self.update()
                return
        self._pills.append(_SpeechPill(pill_id, label, state, latency_ms, now))
        if len(self._pills) > 4:
            self._pills = self._pills[-4:]
        self.setVisible(True)
        self.update()

    def set_final_transcript(self, text: str, stt_ms: float) -> None:
        now = time.perf_counter()
        self._listening = False
        self._final_transcript = text.strip()
        self._trailing_text = ""
        self._stt_ms = stt_ms
        if self._first_verified_ts > 0.0:
            # Positive ahead_ms means a verified speculative action completed BEFORE speech ended!
            self._ahead_ms = max(0.0, (now - self._first_verified_ts) * 1000.0)
        self._gen += 1
        gen = self._gen
        self.setVisible(True)
        self.update()
        QTimer.singleShot(4400, lambda g=gen: self._auto_hide(g))

    def finish_without_transcript(self) -> None:
        self._listening = False
        if not self._pills and not self._final_transcript:
            self.setVisible(False)
        else:
            self._gen += 1
            gen = self._gen
            QTimer.singleShot(2200, lambda g=gen: self._auto_hide(g))
        self.update()

    def _auto_hide(self, gen: int) -> None:
        if gen != self._gen or self._listening:
            return
        self.setVisible(False)

    def tick(self) -> None:
        if self.isVisible():
            self._phase += 0.14
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        bg = QLinearGradient(0, 0, self.width(), 0)
        bg.setColorAt(0.0, QColor(14, 30, 52, 220))
        bg.setColorAt(0.5, QColor(16, 26, 46, 215))
        bg.setColorAt(1.0, QColor(12, 34, 48, 220))
        p.setBrush(bg)
        border_col = QColor(56, 189, 248, 125) if self._listening else QColor(52, 211, 153, 110)
        p.setPen(QPen(border_col, 1.0))
        p.drawRoundedRect(rect, 12.0, 12.0)

        font_pill = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        font_text = QFont("Segoe UI", 9, QFont.Weight.Medium)
        fm_pill = QFontMetrics(font_pill)
        fm_text = QFontMetrics(font_text)

        x = 10.0
        right_limit = self.width() - 10.0

        # Right-side badge: either "-0.49s AHEAD" (speculative win!) or Whisper latency
        right_badge_txt = ""
        right_badge_col = QColor("#34d399")
        if self._ahead_ms >= 30.0:
            right_badge_txt = f"⚡ -{self._ahead_ms / 1000.0:.2f}s AHEAD"
            right_badge_col = QColor("#34d399")
        elif self._stt_ms > 0.0:
            right_badge_txt = f"🎙 {self._stt_ms:.0f}ms"
            right_badge_col = QColor("#38bdf8")
        elif self._listening and self._first_verified_ts > 0.0:
            live_ahead = (time.perf_counter() - self._first_verified_ts)
            right_badge_txt = f"⚡ -{live_ahead:.2f}s AHEAD"
            right_badge_col = QColor("#22d3ee")

        if right_badge_txt:
            p.setFont(font_pill)
            bw = fm_pill.horizontalAdvance(right_badge_txt) + 18
            bx = right_limit - bw
            brect = QRectF(bx, 5.0, bw, self.height() - 10.0)
            b_fill = QColor(right_badge_col.red(), right_badge_col.green(), right_badge_col.blue(), 34)
            p.setBrush(b_fill)
            p.setPen(QPen(QColor(right_badge_col.red(), right_badge_col.green(), right_badge_col.blue(), 165), 1.0))
            p.drawRoundedRect(brect, 9.0, 9.0)
            p.setPen(right_badge_col)
            p.drawText(brect, Qt.AlignmentFlag.AlignCenter, right_badge_txt)
            right_limit = bx - 8.0

        # Render each verified/executing speculative clause pill
        p.setFont(font_pill)
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        for pill in self._pills:
            if pill.state == "verified":
                icon = "✓"
                fg = QColor("#6ee7b7")
                fill = QColor(16, 185, 129, 44)
                stroke = QColor(52, 211, 153, 185)
                suffix = f" {pill.latency_ms:.0f}ms" if pill.latency_ms >= 1.0 else ""
            elif pill.state == "executing":
                icon = "◉"
                fg = QColor("#7dd3fc")
                fill = QColor(14, 165, 233, int(38 + 38 * pulse))
                stroke = QColor(56, 189, 248, int(150 + 90 * pulse))
                suffix = "…"
            elif pill.state == "cancelled":
                icon = "✕"
                fg = QColor("#fcd34d")
                fill = QColor(245, 158, 11, 32)
                stroke = QColor(251, 191, 36, 155)
                suffix = ""
            else:
                icon = "○"
                fg = QColor("#bae6fd")
                fill = QColor(30, 58, 138, 42)
                stroke = QColor(56, 189, 248, 130)
                suffix = ""

            txt = f"{icon} {pill.label}{suffix}"
            pw = fm_pill.horizontalAdvance(txt) + 16
            if x + pw > right_limit - 40:
                break
            prect = QRectF(x, 5.0, pw, self.height() - 10.0)
            p.setBrush(fill)
            p.setPen(QPen(stroke, 1.0))
            p.drawRoundedRect(prect, 9.0, 9.0)
            p.setPen(fg)
            p.drawText(prect, Qt.AlignmentFlag.AlignCenter, txt)
            x += pw + 6.0

        # Render trailing partial speech or finalized transcript in remaining width
        avail = int(right_limit - x)
        if avail > 24:
            p.setFont(font_text)
            if self._listening:
                raw = f"◌ {self._trailing_text}" if self._trailing_text else "◌ Listening…"
                p.setPen(QColor("#cbd5e1"))
            else:
                raw = f'"{self._final_transcript}"' if self._final_transcript else ""
                p.setPen(QColor("#e2e8f0"))
            elided = fm_text.elidedText(raw, Qt.TextElideMode.ElideLeft, avail)
            p.drawText(QRectF(x, 0.0, avail, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        p.end()
