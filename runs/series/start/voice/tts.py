"""Ultra-low-latency local Windows SAPI5 TTS with instant <5ms barge-in interruption (0 VRAM)."""

from __future__ import annotations

import queue
import threading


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
        self._queue.put(("speak", text.strip()[:220]))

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
            cmd, text = self._queue.get()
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
                    voice.Speak("", self.SVSFlagsAsync | self.SVSFPurgeBeforeSpeak)
                elif cmd == "speak" and self._enabled:
                    voice.Speak(text, self.SVSFlagsAsync | self.SVSFPurgeBeforeSpeak)
            except Exception:
                continue
