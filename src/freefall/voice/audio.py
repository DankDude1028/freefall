"""WASAPI microphone-only capture with real-time 14-band FFT spectrum, Push-to-Talk (audio-injection immune), and Hands-Free VAD."""

from __future__ import annotations

from collections import deque
import threading
import time
from typing import Callable

import numpy as np

from freefall.config import VoiceConfig
from freefall.voice.speculative import SpeculativeClauseDispatcher
from freefall.voice.stt import LocalSTT, voice_on_disk


def _compute_spectrum_bands(mono: np.ndarray, n_bands: int = 14) -> list[float]:
    """Compute a fast (<0.1ms) normalized log-spaced 14-band voice spectrum for the live HUD equalizer."""
    if mono.size < 64:
        return [0.05] * n_bands
    windowed = mono * np.hanning(mono.size).astype(np.float32)
    spec = np.abs(np.fft.rfft(windowed))
    # Focus on human voice frequencies (bins ~2..140 at 16kHz/480 samples ≈ 66Hz..4600Hz)
    hi = min(len(spec), 144)
    lo = min(2, hi - 1)
    voice_bins = spec[lo:hi]
    if voice_bins.size < n_bands:
        return [0.05] * n_bands
    edges = np.geomspace(1, voice_bins.size, num=n_bands + 1).astype(int) - 1
    bands: list[float] = []
    for i in range(n_bands):
        a = int(edges[i])
        b = max(a + 1, int(edges[i + 1]))
        energy = float(np.mean(voice_bins[a:b]))
        # Smooth perceptual compression into [0.05..1.0]
        val = min(1.0, max(0.05, float(np.log1p(energy * 3.8) / 2.6)))
        bands.append(val)
    return bands


class VoicePipeline:
    """Streams mic audio via sounddevice, emits live 14-band voice spectrum, segments utterances, and runs local Whisper."""

    def __init__(
        self,
        cfg: VoiceConfig,
        on_transcript: Callable[[str, float], None],
        on_spectrum: Callable[[float, list[float], bool], None] | None = None,
        on_listening: Callable[[bool], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_problem: Callable[[str], None] | None = None,
        on_speech_start: Callable[[], None] | None = None,
        on_preview: Callable[[str], None] | None = None,
        on_speculative: Callable[[dict], tuple[bool, str] | None] | None = None,
    ) -> None:
        self._cfg = cfg
        self._on_preview = on_preview
        self._on_speculative = on_speculative
        self._spec = SpeculativeClauseDispatcher()
        self._on_transcript = on_transcript
        self._on_spectrum = on_spectrum
        self._on_listening = on_listening
        self._on_status = on_status
        self._on_problem = on_problem or (lambda text: None)
        self._failed_before = False
        self._on_speech_start = on_speech_start
        self._stt = LocalSTT(cfg)

        self._stream = None
        self._stream_sr = cfg.sample_rate
        self._running = False
        self._lock = threading.Lock()
        self._mode = cfg.mode  # "ptt" or "hands_free"

        self._frame_samples = int(cfg.sample_rate * 0.03)
        self._preroll: deque[np.ndarray] = deque(maxlen=8)  # 240ms pre-roll
        self._ptt_recording = False
        self._ptt_chunks: list[np.ndarray] = []

        self._vad_speaking = False
        self._vad_chunks: list[np.ndarray] = []
        self._vad_silence_frames = 0
        self._last_spec_emit = 0.0

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def is_push_to_talk(self) -> bool:
        """True while the talk key is held, or whenever always-listening is off."""
        return self._ptt_recording or self._mode == "ptt"

    def toggle_mode(self) -> str:
        if self._mode == "ptt" and self._cannot_hear():
            return self._mode
        with self._lock:
            self._mode = "hands_free" if self._mode == "ptt" else "ptt"
            self._vad_speaking = False
            self._vad_chunks.clear()
            self._vad_silence_frames = 0
            new_mode = self._mode
        if self._on_listening:
            self._on_listening(new_mode == "hands_free")
        if self._on_status:
            label = (
                "Hands-Free VAD listening active"
                if new_mode == "hands_free"
                else "Push-to-Talk mode (hold Ctrl+Space)"
            )
            self._on_status(label)
        return new_mode

    def start(self) -> None:
        if not self._cfg.enabled or self._running:
            return
        try:
            import sounddevice as sd  # type: ignore

            if self._failed_before:  # the list of microphones is read once, so read it again
                sd._terminate()
                sd._initialize()
            try:
                self._stream = sd.InputStream(
                    samplerate=self._cfg.sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=self._frame_samples,
                    callback=self._audio_callback,
                )
                self._stream_sr = self._cfg.sample_rate
            except Exception:
                dev_info = sd.query_devices(kind="input")
                native_sr = int(dev_info.get("default_samplerate", 48000))
                self._stream_sr = native_sr
                self._stream = sd.InputStream(
                    samplerate=native_sr,
                    channels=1,
                    dtype="float32",
                    blocksize=int(native_sr * 0.03),
                    callback=self._audio_callback,
                )
            self._stream.start()
            self._running = True
            threading.Thread(target=self._warmup_bg, name="freefall-stt-warmup", daemon=True).start()
        except Exception as exc:
            self._running = False
            self._failed_before = True
            self._stream = None
            if self._on_status:
                self._on_status(f"Mic unavailable (text mode still works): {exc}")

    @property
    def has_microphone(self) -> bool:
        return self._running

    @property
    def can_transcribe(self) -> bool:
        return self._stt.ready

    def warm_up(self) -> None:
        """Load the speech model now that setup has fetched it."""
        threading.Thread(target=self._warmup_bg, name="freefall-stt-warmup", daemon=True).start()

    def _cannot_hear(self) -> bool:
        """Say why talking won't work, instead of ignoring the key."""
        if not self._running:
            self.start()  # perhaps a microphone was plugged in since
        if not self._running:
            self._on_problem("No microphone found. Plug one in, or type instead.")
            return True
        if not self._stt.ready:
            if voice_on_disk(self._cfg):
                self._on_problem("Voice is still getting ready. Try again in a moment.")
            else:
                self._on_problem("")  # empty: the speech model has to be downloaded first
            return True
        return False

    def _warmup_bg(self) -> None:
        _, msg = self._stt.warm_up()
        if self._on_status:
            self._on_status(msg)

    def stop(self) -> None:
        with self._lock:
            self._running = self._ptt_recording = False
            self._ptt_chunks = []
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def ptt_press(self) -> None:
        if not self._cfg.enabled or self._cannot_hear():
            return
        with self._lock:
            if self._ptt_recording:
                return
            self._ptt_recording = True
            self._ptt_chunks = list(self._preroll)
            session = self._ptt_chunks
        self._spec.reset()
        if self._on_speech_start:
            self._on_speech_start()
        if self._on_listening:
            self._on_listening(True)

        if self._on_preview or self._on_speculative:
            threading.Thread(target=self._preview_loop, args=(session,), daemon=True).start()

    def _preview_loop(self, session: list[np.ndarray]) -> None:
        """Stream live partial transcript previews and safely pre-execute Tier-0 nav clauses while held."""
        previous = ""
        while True:
            time.sleep(0.28)
            with self._lock:
                if not self._running or session is not self._ptt_chunks:
                    return
                chunks = session[-180:]
            if len(session) > 600:
                return
            if len(chunks) < 10:
                continue
            audio = np.concatenate(chunks)
            if np.max(np.abs(audio)) < self._cfg.vad_energy_threshold:
                continue
            try:
                text, _ = self._stt.transcribe(audio)
            except Exception:
                return
            with self._lock:
                if session is not self._ptt_chunks or not self._running:
                    return
            if text and text != previous:
                previous = text
                if self._on_preview:
                    self._on_preview(text)
            if text and self._on_speculative:
                for spec_action in self._spec.feed_partial(text):
                    try:
                        res = self._on_speculative(spec_action)
                        if isinstance(res, tuple) and res[0]:
                            self._spec.record_executed(res[1])
                    except Exception:
                        pass

    def ptt_release(self) -> None:
        if not self._running:
            return
        with self._lock:
            if not self._ptt_recording:
                return
            self._ptt_recording = False
            chunks = self._ptt_chunks
            self._ptt_chunks = []
        if self._on_listening:
            self._on_listening(self._mode == "hands_free")
        if len(chunks) > 600:
            self._on_problem("That was too long to follow. Say it in shorter parts.")
            return
        if chunks:
            audio = np.concatenate(chunks)
            threading.Thread(target=self._transcribe_and_emit, args=(audio, False), daemon=True).start()

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        mono = indata[:, 0].copy()
        if self._stream_sr != self._cfg.sample_rate and mono.size > 1:
            target_len = max(1, int(round(mono.size * self._cfg.sample_rate / self._stream_sr)))
            xp = np.linspace(0.0, 1.0, mono.size, dtype=np.float32)
            x_new = np.linspace(0.0, 1.0, target_len, dtype=np.float32)
            mono = np.interp(x_new, xp, mono).astype(np.float32)

        rms = float(np.sqrt(np.mean(mono * mono)))
        now = time.perf_counter()

        talking_now = False
        started_speaking = False
        utterance_to_decode: np.ndarray | None = None

        with self._lock:
            self._preroll.append(mono)

            if self._ptt_recording:
                talking_now = True
                # Never fire a partial command just because a long PTT exceeded
                # the memory cap. Discard it and notify on release instead.
                if len(self._ptt_chunks) <= 600:
                    self._ptt_chunks.append(mono)

            elif self._mode == "hands_free":
                thresh = self._cfg.vad_energy_threshold
                silence_limit_frames = max(5, self._cfg.vad_silence_ms // 30)
                min_speech_frames = max(4, self._cfg.min_speech_ms // 30)

                if rms >= thresh:
                    if not self._vad_speaking:
                        self._vad_speaking = True
                        self._vad_chunks = list(self._preroll)
                        started_speaking = True
                    else:
                        self._vad_chunks.append(mono)
                    self._vad_silence_frames = 0
                    talking_now = True
                elif self._vad_speaking:
                    self._vad_chunks.append(mono)
                    self._vad_silence_frames += 1
                    talking_now = True
                    if self._vad_silence_frames >= silence_limit_frames or len(self._vad_chunks) > 450:
                        if len(self._vad_chunks) >= min_speech_frames + silence_limit_frames // 2:
                            utterance_to_decode = np.concatenate(self._vad_chunks)
                        self._vad_speaking = False
                        self._vad_chunks = []
                        self._vad_silence_frames = 0

        if started_speaking and self._on_speech_start:
            self._on_speech_start()

        if self._on_spectrum and (now - self._last_spec_emit) >= 0.032:
            self._last_spec_emit = now
            norm_lvl = min(1.0, rms * 16.0)
            bands = _compute_spectrum_bands(mono, 14) if (talking_now or norm_lvl > 0.06) else [0.05] * 14
            self._on_spectrum(norm_lvl, bands, talking_now)

        if utterance_to_decode is not None:
            is_hf = self._mode == "hands_free"
            threading.Thread(
                target=self._transcribe_and_emit,
                args=(utterance_to_decode, is_hf),
                daemon=True,
            ).start()

    def _transcribe_and_emit(self, audio: np.ndarray, check_wake_word: bool) -> None:
        held_key = not check_wake_word
        if held_key and not np.any(audio):
            self._on_problem("Your microphone is silent. Check that it isn't muted and that Windows lets apps use it.")
            return
        try:
            text, ms = self._stt.transcribe(audio)
        except Exception as exc:
            print(f"[error] Voice: {exc!r}", flush=True)
            if held_key:
                self._on_problem("Voice stopped working. Restart Freefall, or type instead.")
            return
        low = text.lower().strip(" .!?,")
        # Whisper hears these in silence. With the key held and a real voice, "thanks" means thanks.
        spoken = held_key and float(np.max(np.abs(audio))) >= self._cfg.vad_energy_threshold * 3
        if low in ("", "you", "mm", "hmm", "uh") or (low in ("thank you", "thanks", "bye") and not spoken):
            if held_key and audio.size > self._cfg.sample_rate * 0.6:  # a quick tap means nothing was said
                self._on_problem("I didn't catch that. Hold Ctrl+Space while you talk.")
            return

        if check_wake_word and self._cfg.wake_word.strip():
            wake = self._cfg.wake_word.strip().lower()
            if wake not in low:
                return
            idx = low.find(wake)
            text = text[idx + len(wake) :].lstrip(" ,.:;-")
            if not text:
                return

        self._on_transcript(text, ms)
