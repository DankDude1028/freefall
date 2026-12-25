"""Auto-managed local inference backend launcher: headless CUDA 12 llama-server (fastest), LM Studio, Strata, or Ollama."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time

import httpx

from freefall.setup import data_dir, engine_dir, models_dir


def _version(path: Path) -> tuple[int, ...]:
    """2.100.0 is newer than 2.90.0, which sorting by name gets wrong."""
    return tuple(int(n) for n in re.findall(r"\d+", path.parent.name.rsplit("-", 1)[-1]))


def model_roots() -> list[Path]:
    """Where models may already be: Freefall's own folder, then wherever LM Studio keeps them."""
    roots = [models_dir()]
    try:
        chosen = json.loads((Path.home() / ".lmstudio" / "settings.json").read_text(encoding="utf-8"))["downloadsFolder"]
        roots.append(Path(chosen))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    roots.append(Path.home() / ".lmstudio" / "models")
    unique: list[Path] = []
    for r in roots:
        if r not in unique and r.is_dir():
            unique.append(r)
    return unique


def _local_ggufs() -> list[Path]:
    found: list[Path] = []
    for root in model_roots():
        for p in root.rglob("*.gguf"):
            low = p.name.lower()
            if "mmproj" in low or "embed" in low or "00002-of-" in low or low.startswith(("mtp-", "draft-")):
                continue
            found.append(p)
    return found


def _plain(text: str) -> str:
    return text.lower().replace("-", "").replace("_", "").replace(".", "")


def has_model(hint: str = "") -> bool:
    """Is the model Freefall was asked to use on this PC? With no preference, any usable one counts."""
    wanted = _plain("" if hint == "auto" else hint)
    return any(wanted in _plain(str(p)) for p in _local_ggufs())


def own_engine() -> Path | None:
    """The engine Freefall downloaded for itself, once every part of it is unpacked."""
    done = [p for p in engine_dir().glob("*/llama-*.done")]
    for receipt in sorted(done, reverse=True):
        cuda = "cuda" in receipt.name
        exe = receipt.parent / "llama-server.exe"
        if exe.exists() and (not cuda or any(receipt.parent.glob("cudart-*.done"))):
            return exe
    return None


def has_fast_engine() -> bool:
    """True for our own engine or a CUDA 12 one. A CPU-only engine on disk does not count."""
    if own_engine():
        return True
    found = find_cuda_llama_server()
    return bool(found and (shutil.which("llama-server") or "cuda12" in str(found[0])))


def _runtime_folder() -> str:
    """Microsoft's C++ files, which llama-server needs and a new PC may lack. Qt brings a copy.
    It goes last on the PATH, so the PC's own copy wins when there is one."""
    spec = importlib.util.find_spec("PySide6")
    folder = Path(spec.origin).parent if spec and spec.origin else None
    return str(folder) if folder and (folder / "msvcp140.dll").exists() else ""


def port_is_free(port: int) -> bool:
    """Asking Windows for the port is instant. Trying to connect to a closed one takes two seconds."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def find_cuda_llama_server() -> tuple[Path, list[Path]] | None:
    """Locate the newest CUDA 12 llama-server.exe (PATH or LM Studio's bundled CUDA 12 backend)."""
    own = own_engine()
    if own:
        return own, [own.parent]
    on_path = shutil.which("llama-server")
    if on_path:
        p = Path(on_path)
        return p, [p.parent]

    backends_dir = Path.home() / ".lmstudio" / "extensions" / "backends"
    if not backends_dir.exists():
        return None

    candidates = sorted(
        backends_dir.glob("llama.cpp-win-x86_64-nvidia-cuda12-*/llama-server.exe"),
        key=_version,
        reverse=True,
    )
    if not candidates:
        candidates = sorted(
            backends_dir.glob("llama.cpp-win-x86_64-nvidia-cuda-*/llama-server.exe"),
            key=_version,
            reverse=True,
        )
    if not candidates:
        candidates = sorted(
            backends_dir.glob("llama.cpp-win-x86_64-*/llama-server.exe"),
            key=_version,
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
    ggufs = _local_ggufs()
    if not ggufs:
        return None

    # Normalize hint so "qwen3vl-4b", "qwen3-vl-4b", "gemma-4-e4b", "qwen3.5-4b" all match cleanly
    norm_hint = _plain(preferred_hint)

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
    entries: list[dict] = []
    for p in _local_ggufs():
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


def server_running(port: int = 8080) -> bool:
    return not port_is_free(port) and ManagedBackend(port)._serves_models()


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
        self._adopted_pid = 0  # a server an earlier Freefall left running

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def has_died(self) -> bool:
        """Freefall started a server and it is gone, after sleep or a driver reset for example."""
        return self._proc is not None and self._proc.poll() is not None

    def _settle_on_port(self) -> bool:
        """True when a llama-server is already up. Otherwise picks a port nothing else is using."""
        for port in range(self._port, self._port + 10):
            if port_is_free(port):
                self._port = port
                return False
            before, self._port = self._port, port
            if self._serves_models():
                self._adopt()
                return True
            self._port = before
        return False

    def _serves_models(self) -> bool:
        if not self._check_health(timeout=0.6):
            return False
        try:
            r = httpx.get(f"{self.base_url}/models", timeout=1.0)
            return r.status_code == 200 and bool(r.json().get("data"))
        except Exception:
            return False

    def _pid_file(self) -> Path:
        return data_dir() / "engine.pid"

    def _adopt(self) -> None:
        """If an earlier Freefall crashed and left this server, it is ours to stop. Anyone else's is not."""
        try:
            pid = int(self._pid_file().read_text(encoding="utf-8"))
            import psutil

            proc = psutil.Process(pid)
            if proc.name().lower() == "llama-server.exe" and any(
                c.laddr.port == self._port for c in proc.net_connections(kind="tcp") if c.status == "LISTEN"
            ):
                self._adopted_pid = pid
        except Exception:
            self._adopted_pid = 0

    def start_llama_server(
        self,
        model_hint: str = "",
        timeout_s: float = 120.0,
        enable_ngram_spec: bool = True,
        image_max_tokens: int = 640,
    ) -> tuple[bool, str]:
        """Launch headless CUDA 12 llama-server maxed out for Gemma 4 E4B + MTP + Q8_0 Vision."""
        if self._settle_on_port():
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
            if spec_mode == "small":
                # Too little graphics memory for the full setup: let the engine decide what fits where.
                c = [str(exe), "-m", str(model_path), "--host", "127.0.0.1", "--port", str(self._port),
                     "-c", "8192", "-np", "1", "--reasoning", "off", "--jinja"]
                return c + (["--mmproj", str(mmproj_path)] if mmproj_path is not None else [])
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
        env["PATH"] = os.pathsep.join(filter(None, (extra_path, env.get("PATH", ""), _runtime_folder())))

        # Try MTP speculative head (e.g. Gemma 4 E4B) -> ngram-mod self-speculation -> plain
        attempts: list[tuple[str, bool]] = []
        if enable_ngram_spec:
            if mtp_path is not None:
                attempts.append(("mtp", True))
            attempts.append(("ngram", True))
        attempts.extend([("none", True), ("none", False), ("small", False)])

        last_err = "Failed to start llama-server"
        for spec_mode, use_cap in attempts:
            cmd = _build_cmd(spec_mode, use_cap)
            try:
                data_dir().mkdir(parents=True, exist_ok=True)
                with open(data_dir() / "engine.log", "wb") as log:  # why it failed, if it does
                    self._proc = subprocess.Popen(
                        cmd,
                        env=env,
                        stdout=log,
                        stderr=log,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                self._pid_file().write_text(str(self._proc.pid), encoding="utf-8")
            except OSError as exc:
                return False, f"Could not run llama-server: {exc}"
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
        if self._adopted_pid:
            try:
                import psutil

                left = psutil.Process(self._adopted_pid)
                if left.name().lower() == "llama-server.exe":
                    left.terminate()
                    left.wait(timeout=3.0)
            except Exception:
                pass
        if self._proc is not None or self._adopted_pid:
            self._pid_file().unlink(missing_ok=True)
        self._adopted_pid = 0
        self._proc = None
