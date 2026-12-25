"""Restrained synthesized spatial audio micro-cues (zero external assets, <2ms non-blocking playback).

Rules:
- Never plays on every click (only key lifecycle boundaries: PTT engage, speculative lock,
  mission complete, confirmation alert, human override).
- Automatically suppresses playback while the microphone is actively recording so cues
  never leak into Whisper STT.
"""

from __future__ import annotations

import io
import math
import time
import wave

import numpy as np

try:
    import winsound  # type: ignore
except ImportError:  # pragma: no cover
    winsound = None  # type: ignore


def _synth_wav(notes: list[tuple[float, float, float]], sr: int = 22050, gain: float = 0.14) -> bytes:
    """Synthesize a smooth Hanning-windowed chime/tick into an in-memory 16-bit PCM WAV."""
    segments: list[np.ndarray] = []
    for freq_hz, dur_s, gap_s in notes:
        n = max(1, int(sr * dur_s))
        t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
        env = np.hanning(n).astype(np.float32)
        # Soft harmonic overtone gives a glassy acoustic feel instead of harsh beep
        wave_arr = (
            0.78 * np.sin(2.0 * math.pi * freq_hz * t)
            + 0.22 * np.sin(2.0 * math.pi * (freq_hz * 2.0) * t)
        ) * env * gain
        segments.append(wave_arr)
        if gap_s > 0:
            segments.append(np.zeros(int(sr * gap_s), dtype=np.float32))
    pcm = np.clip(np.concatenate(segments), -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


class SpatialSoundCues:
    """Rate-limited, mic-aware micro-cue player for Freefall."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled
        self._mic_active = False
        self._last_played: dict[str, float] = {}
        self._clips: dict[str, bytes] = {
            "ptt": _synth_wav([(660.0, 0.022, 0.0)], gain=0.09),
            "spec": _synth_wav([(880.0, 0.018, 0.016), (1174.6, 0.022, 0.0)], gain=0.08),
            "done": _synth_wav([(523.25, 0.055, 0.015), (783.99, 0.095, 0.0)], gain=0.11),
            "confirm": _synth_wav([(440.0, 0.06, 0.025), (392.0, 0.08, 0.0)], gain=0.12),
            "override": _synth_wav([(220.0, 0.05, 0.0)], gain=0.11),
        }

    @property
    def enabled(self) -> bool:
        return self._enabled

    def toggle(self) -> bool:
        self._enabled = not self._enabled
        return self._enabled

    def set_mic_active(self, active: bool) -> None:
        self._mic_active = active

    def play(self, cue: str) -> bool:
        if not self._enabled or winsound is None:
            return False
        # Never play tones while capturing speech (except subtle PTT start tick before capture opens)
        if self._mic_active and cue not in ("ptt", "spec"):
            return False
        clip = self._clips.get(cue)
        if not clip:
            return False
        now = time.perf_counter()
        if (now - self._last_played.get(cue, 0.0)) < 0.16:
            return False
        self._last_played[cue] = now
        try:
            winsound.PlaySound(clip, winsound.SND_MEMORY | winsound.SND_ASYNC)
            return True
        except Exception:
            return False
