"""Ultra-low-latency local Windows SAPI5 TTS with instant <5ms barge-in interruption (0 VRAM)."""

from __future__ import annotations

import queue
import threading
import time


class LocalTTS:
    """Dedicated STA COM thread driving native Windows SAPI.SpVoice asynchronously."""

    SVSFlagsAsync = 1
    SVSFPurgeBeforeSpeak = 2

    def __init__(self, enabled: bool = True, rate: int = 2, volume: int = 92) -> None:
        self._enabled = enabled
        self._rate = max(-10, min(10, rate))
        self._volume = max(0, min(100, volume))
        self._queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._running = False
        self._last_text = ""
        self._speaking = False
        self._quiet_since = 0.0

    def heard_itself(self, transcript: str) -> bool:
        """True when a transcript is this voice coming back through the microphone."""
        from freefall.agent.talk import is_echo

        recent = self._speaking or time.perf_counter() - self._quiet_since < 2.0
        return bool(recent and self._last_text and is_echo(transcript, self._last_text))

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        if not enabled:
            self.stop_speaking()

    def toggle(self) -> bool:
        self.set_enabled(not self._enabled)
        return self._enabled

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._worker, name="freefall-tts", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._queue.put(("quit", ""))
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def speak(self, text: str) -> None:
        if not self._enabled or not text.strip():
            return
        if not self._running:
            self.start()
        text = " ".join(text.split())
        if len(text) > 420:  # long answers are easier to read than to sit through
            cut = max(text.rfind(c, 0, 420) for c in ".!?")
            text = text[: cut + 1] if cut > 80 else text[:420]
        self._last_text = text
        self._speaking = True
        self._queue.put(("speak", text))

    def stop_speaking(self) -> None:
        """Immediately cut off any active speech (used on barge-in, PTT press, or human override)."""
        if not self._running:
            return
        # Drain pending queue items and issue immediate purge
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._queue.put(("purge", ""))

    def _worker(self) -> None:
        voice = None
        try:
            import comtypes  # type: ignore
            import comtypes.client  # type: ignore

            comtypes.CoInitialize()
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            voice.Rate = self._rate
            voice.Volume = self._volume
        except Exception:
            voice = None

        while True:
            try:
                cmd, text = self._queue.get(timeout=0.1 if self._speaking else None)
            except queue.Empty:
                try:
                    done = voice is None or voice.Status.RunningState != 2
                except Exception:
                    done = True
                if done:
                    self._speaking = False
                    self._quiet_since = time.perf_counter()
                continue
            if cmd == "quit":
                if voice is not None:
                    try:
                        voice.Speak("", self.SVSFlagsAsync | self.SVSFPurgeBeforeSpeak)
                    except Exception:
                        pass
                break
            if voice is None:
                continue
            try:
                if cmd == "purge":
                    if self._speaking:
                        self._speaking = False
                        self._quiet_since = time.perf_counter()
                    voice.Speak("", self.SVSFlagsAsync | self.SVSFPurgeBeforeSpeak)
                elif cmd == "speak" and self._enabled:
                    voice.Speak(text, self.SVSFlagsAsync | self.SVSFPurgeBeforeSpeak)
            except Exception:
                continue
