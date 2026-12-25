"""Ultra-low-latency local Speech-to-Text via faster-whisper with automatic VRAM-safe device selection."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import subprocess
import threading
import time

import numpy as np

from freefall.config import VoiceConfig
from freefall.setup import voice_folder


def voice_on_disk(cfg: VoiceConfig) -> bool:
    """Is the speech model here already, ours or one another app downloaded?"""
    if cfg.whisper_model != "base.en":
        return True  # a choice made in config.yaml: faster-whisper fetches it by itself
    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    return bool(voice_folder()) or any(hub.glob("models--Systran--faster-whisper-base.en/snapshots/*/model.bin"))


_cuda_libraries: list = []  # kept loaded for as long as Freefall runs


def _load_cuda_libraries() -> bool:
    """The speech engine needs NVIDIA's cuBLAS but does not bring it. The model's engine does, so share it."""
    if _cuda_libraries:
        return True
    from freefall.llm.launcher import find_cuda_llama_server

    found = find_cuda_llama_server()
    for folder in found[1] if found else []:
        paths = [folder / n for n in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll")]
        if not all(p.exists() for p in paths[1:]):
            continue
        try:
            _cuda_libraries.extend(ctypes.WinDLL(str(p)) for p in paths if p.exists())
            return True
        except OSError:
            _cuda_libraries.clear()
    try:
        _cuda_libraries.append(ctypes.WinDLL("cublas64_12.dll"))  # a full CUDA install has it on the PATH
        return True
    except OSError:
        return False


def _free_vram_mb() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        first = out.strip().splitlines()[0].strip()
        return int(first)
    except Exception:
        return 0


class LocalSTT:
    """Lazy-initialized faster-whisper transcriber returning text in ~60-180 ms."""

    def __init__(self, cfg: VoiceConfig) -> None:
        self._cfg = cfg
        self._lock = threading.Lock()
        self._model = None
        self._device_used = "cpu"
        self._load_error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None

    @property
    def device_used(self) -> str:
        return self._device_used

    def _pick_device(self) -> tuple[str, str]:
        if self._cfg.device != "auto":
            dev = self._cfg.device
            ctype = self._cfg.compute_type
            if ctype == "auto":
                ctype = "float16" if dev == "cuda" else "int8"
            return dev, ctype

        # Keep GPU VRAM free when a large local model (like Bonsai 27B) is taking most of 12GB VRAM
        free_mb = _free_vram_mb()
        if free_mb >= 3600:
            try:
                import ctranslate2  # type: ignore

                if ctranslate2.get_cuda_device_count() > 0 and _load_cuda_libraries():
                    return "cuda", "int8_float16"
            except Exception:
                pass
        return "cpu", "int8"

    @staticmethod
    def _threads() -> int:
        return max(2, min(6, (os.cpu_count() or 4) // 2))

    @staticmethod
    def _run(model, audio: np.ndarray) -> str:
        segments, _ = model.transcribe(
            audio,
            language="en",
            beam_size=1,
            best_of=1,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        return " ".join(seg.text.strip() for seg in segments if seg.text).strip()

    def warm_up(self) -> tuple[bool, str]:
        with self._lock:
            if self._model is not None:
                return True, f"Whisper ({self._cfg.whisper_model}) ready on {self._device_used}"
            if not voice_on_disk(self._cfg):
                return False, "The speech model isn't on this PC yet"
            own = voice_folder() if self._cfg.whisper_model == "base.en" else None
            name = str(own) if own else self._cfg.whisper_model
            try:
                from faster_whisper import WhisperModel  # type: ignore

                dev, ctype = self._pick_device()
                self._model = None
                for device, compute in dict.fromkeys(((dev, ctype), ("cpu", "int8"))):
                    try:
                        model = WhisperModel(name, device=device, compute_type=compute, cpu_threads=self._threads())
                        # A graphics card can load the model and still fail on the first sound, so try one now.
                        self._run(model, np.zeros(self._cfg.sample_rate, dtype=np.float32))
                        self._model, self._device_used = model, device
                        break
                    except Exception as exc:
                        if device == "cpu":
                            raise
                        print(f"[warn] Voice can't use the graphics card, using the processor: {exc}", flush=True)
                self._load_error = None
                return True, f"Whisper ({self._cfg.whisper_model}) ready on {self._device_used}"
            except Exception as exc:
                self._load_error = str(exc)
                return False, f"Voice STT unavailable: {exc}"

    def transcribe(self, audio_f32: np.ndarray) -> tuple[str, float]:
        """Transcribe 16 kHz mono float32 audio array directly from RAM."""
        if audio_f32.size < int(self._cfg.sample_rate * 0.12):
            return "", 0.0
        if self._model is None:
            ok, _ = self.warm_up()
            if not ok or self._model is None:
                return "", 0.0

        t0 = time.perf_counter()
        with self._lock:
            text = self._run(self._model, audio_f32)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return text, elapsed_ms
