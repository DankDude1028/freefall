"""Auto-managed local inference backend launcher: headless CUDA 12 llama-server (fastest), LM Studio, Strata, or Ollama."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import time

import httpx


def find_cuda_llama_server() -> tuple[Path, list[Path]] | None:
    """Locate the newest CUDA 12 llama-server.exe (PATH or LM Studio's bundled CUDA 12 backend)."""
    on_path = shutil.which("llama-server")
    if on_path:
        p = Path(on_path)
        return p, [p.parent]

    backends_dir = Path.home() / ".lmstudio" / "extensions" / "backends"
    if not backends_dir.exists():
        return None

    candidates = sorted(
        backends_dir.glob("llama.cpp-win-x86_64-nvidia-cuda12-*/llama-server.exe"),
        reverse=True,
    )
    if not candidates:
        candidates = sorted(
            backends_dir.glob("llama.cpp-win-x86_64-nvidia-cuda-*/llama-server.exe"),
            reverse=True,
        )
    if not candidates:
        candidates = sorted(
            backends_dir.glob("llama.cpp-win-x86_64-*/llama-server.exe"),
            reverse=True,
        )
    if not candidates:
        return None

    exe = candidates[0]
    dll_dirs = [exe.parent]
    vendor_cuda12 = backends_dir / "vendor" / "win-llama-cuda12-vendor-v2"
    if vendor_cuda12.exists():
        dll_dirs.insert(0, vendor_cuda12)
    return exe, dll_dirs


def _pick_best_mmproj(folder: Path) -> Path | None:
    mmprojs = list(folder.glob("*mmproj*.gguf"))
    if not mmprojs:
        return None
    # Prefer Q8_0 (fastest + tiny VRAM), then F16, then BF16
    def _rank(p: Path) -> int:
        n = p.name.lower()
        if "q8_0" in n:
            return 0
        if "f16" in n and "bf16" not in n:
            return 1
        if "bf16" in n:
            return 2
        return 3

    mmprojs.sort(key=_rank)
    return mmprojs[0]


def find_best_local_gguf(preferred_hint: str = "") -> tuple[Path, Path | None] | None:
    """Find the fastest VRAM-friendly GGUF on disk plus any matching mmproj vision projector."""
    models_root = Path.home() / ".lmstudio" / "models"
    if not models_root.exists():
        return None

    ggufs: list[Path] = []
    for p in models_root.rglob("*.gguf"):
        low = p.name.lower()
        if (
            "mmproj" in low
            or "embed" in low
            or "00002-of-" in low
            or low.startswith("mtp-")
            or low.startswith("draft-")
        ):
            continue
        ggufs.append(p)

    if not ggufs:
        return None

    # Normalize hint so "qwen3vl-4b", "qwen3-vl-4b", "gemma-4-e4b", "qwen3.5-4b" all match cleanly
    norm_hint = preferred_hint.lower().replace("-", "").replace("_", "").replace(".", "") if preferred_hint else ""

    def _score(path: Path) -> tuple[int, int]:
        name = str(path).lower()
        norm_name = name.replace("-", "").replace("_", "").replace(".", "")
        size_mb = int(path.stat().st_size / (1024 * 1024))
        score = 0
        if norm_hint and norm_hint in norm_name:
            score += 1000
        for bonus, key in (
            (360, "gemma4e4b"),
            (345, "qwen3vl4b"),
            (335, "qwen354b"),
            (295, "fara7b"),
            (285, "qwen3vl8b"),
            (270, "uitars"),
            (210, "bonsai"),
        ):
            if key in norm_name:
                score += bonus
                break
        if size_mb > 10500:
            score -= 400
        return (score, -size_mb)

    ggufs.sort(key=_score, reverse=True)
    chosen = ggufs[0]
    mmproj = _pick_best_mmproj(chosen.parent)
    return chosen, mmproj


def list_local_gguf_models(max_gb: float = 11.5) -> list[dict]:
    """Enumerate all VRAM-viable local GGUF models with verified vision mmproj & MTP head metadata."""
    models_root = Path.home() / ".lmstudio" / "models"
    if not models_root.exists():
        return []
    entries: list[dict] = []
    for p in models_root.rglob("*.gguf"):
        low = p.name.lower()
        if (
            "mmproj" in low
            or "embed" in low
            or "00002-of-" in low
            or low.startswith("mtp-")
            or low.startswith("draft-")
        ):
            continue
        size_gb = round(p.stat().st_size / (1024**3), 2)
        if size_gb > max_gb:
            continue
        mmproj = _pick_best_mmproj(p.parent)
        mtp = next((m for m in p.parent.glob("mtp-*.gguf")), None)
        mm_gb = round(mmproj.stat().st_size / (1024**3), 2) if mmproj else 0.0
        mtp_gb = round(mtp.stat().st_size / (1024**3), 2) if mtp else 0.0
        entries.append(
            {
                "id": str(p),
                "name": p.stem,
                "hint": p.stem.lower(),
                "size_gb": round(size_gb + mm_gb + mtp_gb, 2),
                "has_vision": mmproj is not None,
                "has_mtp": mtp is not None,
                "mmproj_name": mmproj.name if mmproj else "",
            }
        )
    # Sort preferred local VLMs first
    def _rank(e: dict) -> tuple[int, float]:
        n = e["name"].lower().replace("-", "").replace("_", "").replace(".", "")
        for idx, k in enumerate(("gemma4e4b", "qwen354b", "qwen3vl8b", "qwen3vl4b", "bonsai")):
            if k in n:
                return (idx, e["size_gb"])
        return (50, e["size_gb"])

    entries.sort(key=_rank)
    return entries


def find_strata_cli() -> Path | None:
    found = shutil.which("strata")
    if found:
        return Path(found)
    candidate = Path.home() / "AppData" / "Local" / "Strata" / "terminal" / "current" / "bin" / "strata.cmd"
    return candidate if candidate.exists() else None


class ManagedBackend:
    """Starts and cleanly shuts down a dedicated headless CUDA 12 llama-server tuned for ultra-low latency."""

    def __init__(self, port: int = 8080, ctx_size: int = 8192) -> None:
        self._port = port
        self._ctx_size = ctx_size
        self._proc: subprocess.Popen | None = None
        self._model_path: Path | None = None
        self._mmproj_path: Path | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start_llama_server(
        self,
        model_hint: str = "",
        timeout_s: float = 40.0,
        enable_ngram_spec: bool = True,
        image_max_tokens: int = 640,
    ) -> tuple[bool, str]:
        """Launch headless CUDA 12 llama-server maxed out for Gemma 4 E4B + MTP + Q8_0 Vision."""
        if self._check_health(timeout=0.6):
            return True, f"Connected to existing llama-server on :{self._port}"

        found_bin = find_cuda_llama_server()
        if not found_bin:
            return False, "llama-server.exe not found"
        exe, dll_dirs = found_bin

        found_model = find_best_local_gguf(preferred_hint=model_hint)
        if not found_model:
            return False, "No suitable local GGUF model found"
        model_path, mmproj_path = found_model
        mtp_path = next((p for p in model_path.parent.glob("mtp-*.gguf")), None)
        self._model_path = model_path
        self._mmproj_path = mmproj_path

        def _build_cmd(spec_mode: str, use_img_cap: bool) -> list[str]:
            c = [
                str(exe),
                "-m",
                str(model_path),
                "--host",
                "127.0.0.1",
                "--port",
                str(self._port),
                "-ngl",
                "99",
                "-fa",
                "on",
                "-c",
                str(self._ctx_size),
                "-b",
                "2048",
                "-ub",
                "1024",
                "-np",
                "1",
                "-ctk",
                "q8_0",
                "-ctv",
                "q8_0",
                "--prio",
                "3",
                "--prio-batch",
                "3",
                "-sps",
                "0.25",
                "--reasoning",
                "off",
                "--reasoning-budget",
                "0",
                "--cache-reuse",
                "256",
                "--jinja",
            ]
            if spec_mode == "mtp" and mtp_path is not None:
                c.extend(["--spec-type", "draft-mtp", "-md", str(mtp_path)])
            elif spec_mode == "ngram":
                c.extend(["--spec-type", "ngram-mod"])
            if mmproj_path is not None:
                c.extend(["--mmproj", str(mmproj_path), "--mmproj-offload"])
                if use_img_cap and image_max_tokens > 0:
                    c.extend(["--image-max-tokens", str(image_max_tokens)])
            return c

        env = os.environ.copy()
        extra_path = os.pathsep.join(str(d) for d in dll_dirs)
        env["PATH"] = f"{extra_path}{os.pathsep}{env.get('PATH', '')}"

        # Try MTP speculative head (e.g. Gemma 4 E4B) -> ngram-mod self-speculation -> plain
        attempts: list[tuple[str, bool]] = []
        if enable_ngram_spec:
            if mtp_path is not None:
                attempts.append(("mtp", True))
            attempts.append(("ngram", True))
        attempts.extend([("none", True), ("none", False)])

        last_err = "Failed to start llama-server"
        for spec_mode, use_cap in attempts:
            cmd = _build_cmd(spec_mode, use_cap)
            self._proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.perf_counter() + timeout_s
            exited_early = False
            while time.perf_counter() < deadline:
                if self._proc.poll() is not None:
                    last_err = f"llama-server exited early (code {self._proc.returncode})"
                    exited_early = True
                    break
                if self._check_health(timeout=0.6):
                    vis = " + Vision mmproj" if mmproj_path else ""
                    spec_tag = f" + {spec_mode}-spec" if spec_mode != "none" else ""
                    return True, f"Started CUDA 12 llama-server ({model_path.name}{vis}{spec_tag}) on :{self._port}"
                time.sleep(0.2)
            self.stop()
            if not exited_early:
                return False, "Timed out waiting for llama-server to load model"

        return False, last_err

    def _check_health(self, timeout: float = 0.6) -> bool:
        try:
            r = httpx.get(f"http://127.0.0.1:{self._port}/health", timeout=timeout)
            return r.status_code == 200 and r.json().get("status") == "ok"
        except Exception:
            return False

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        self._proc = None
