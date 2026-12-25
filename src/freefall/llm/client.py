"""Async OpenAI-compatible streaming client for LM Studio, llama-server, and Ollama."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, AsyncIterator

import httpx

from freefall.config import LLMConfig
from freefall.llm.constraints import FREEFALL_ACTION_GBNF, should_use_grammar
from freefall.llm.launcher import ManagedBackend, find_best_local_gguf, find_cuda_llama_server, list_local_gguf_models, model_roots, port_is_free
from freefall.llm.parser import IncrementalActionParser

VISION_MODEL_HINTS = (
    "vl",
    "vision",
    "fara",
    "tars",
    "gemma4",
    "gemma-4",
    "qwen3.5",
    "qwen35",
    "molmo",
    "pixtral",
    "llava",
    "minicpm-v",
    "internvl",
    "sensenova",
    "omni",
)

# Hints for models that comfortably fit in 12 GB VRAM for fast real-time execution
FAST_MODEL_PREFERENCES = (
    "qwen3.5-4b",
    "gemma-4-e4b",
    "qwen3-vl-4b",
    "qwen3vl-4b",
    "fara-7b",
    "qwen3-vl-8b",
    "qwen3vl-8b",
    "ui-tars",
    "gemma4",
    "bonsai",
    "4b",
    "7b",
    "8b",
    "9b",
)

OVERSIZED_HINTS = (
    "35b",
    "70b",
    "72b",
    "120b",
    "235b",
    "qwen4",
    "iq4_xs",
    "iq2_xs",
)


@dataclass(slots=True)
class ModelInfo:
    id: str
    vision_capable: bool
    server_url: str
    loaded: bool = False


@dataclass(slots=True)
class StreamMetrics:
    ttft_ms: float = 0.0
    ttfa_ms: float = 0.0
    total_ms: float = 0.0
    chunk_count: int = 0
    action_count: int = 0
    vision_used: bool = False


class ModelUnavailable(RuntimeError):
    """Its text is a sentence for the person using Freefall. `detail` is for the log."""

    def __init__(self, text: str, detail: str = "") -> None:
        super().__init__(text)
        self.detail = detail


class LocalLLMClient:
    """Persistent async HTTP client with LM Studio /api/v0 smart discovery and SSE action streaming."""

    def __init__(self, cfg: LLMConfig) -> None:
        self._cfg = cfg
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(cfg.timeout_seconds, connect=4.0),
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        )
        self._active_model: ModelInfo | None = None
        self._supports_extra_kwargs: bool = True
        self._supports_grammar: bool = True
        self._vision_rejected_by_server: bool = False
        self._v0_meta: dict[str, dict[str, Any]] = {}
        self._managed_backend = ManagedBackend(port=8080, ctx_size=cfg.llama_ctx_size)
        self._starting = asyncio.Lock()

    @property
    def active_model(self) -> ModelInfo | None:
        if self._managed_backend.has_died:
            self._active_model = None  # so the next request starts it again
        return self._active_model

    @property
    def vision_available(self) -> bool:
        if self._vision_rejected_by_server:
            return False
        if self._cfg.vision_enabled is True:
            return True
        if self._cfg.vision_enabled is False:
            return False
        return bool(self._active_model and self._active_model.vision_capable)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._cfg.api_key}",
            "Content-Type": "application/json",
        }

    async def _fetch_lmstudio_v0_models(self) -> list[dict[str, Any]]:
        """Query LM Studio's richer /api/v0/models endpoint (exposes loaded state, type=vlm/llm, publisher)."""
        base = self._cfg.base_url.rstrip("/")
        if base.endswith("/v1"):
            v0_url = base[:-3] + "/api/v0/models"
        else:
            v0_url = base + "/api/v0/models"
        try:
            resp = await self._client.get(v0_url, headers=self._headers(), timeout=2.0)
            if resp.status_code == 200:
                items = resp.json().get("data", [])
                self._v0_meta = {item["id"]: item for item in items if "id" in item}
                return items
        except Exception:
            pass
        return []

    async def list_models(self) -> list[str]:
        v0 = await self._fetch_lmstudio_v0_models()
        if v0:
            non_embed = [m["id"] for m in v0 if m.get("type") != "embeddings"]
            if non_embed:
                return non_embed

        url = self._cfg.base_url.rstrip("/") + "/models"
        resp = await self._client.get(url, headers=self._headers())
        resp.raise_for_status()
        data = resp.json()
        models = [
            item["id"]
            for item in data.get("data", [])
            if "id" in item and "embed" not in item["id"].lower()
        ]
        return models

    def _detect_vision_capability(self, model_id: str) -> bool:
        if self._cfg.vision_enabled is True:
            return True
        if self._cfg.vision_enabled is False:
            return False
        meta = self._v0_meta.get(model_id)
        if meta:
            if meta.get("type") == "vlm":
                return True
            caps = [str(c).lower() for c in meta.get("capabilities", [])]
            if any("vision" in c or "image" in c for c in caps):
                return True
            if meta.get("type") == "llm":
                # Check if user placed an mmproj alongside it on disk
                return self._has_mmproj_on_disk(model_id)

        low = model_id.lower()
        if any(hint in low for hint in VISION_MODEL_HINTS):
            return True
        return self._has_mmproj_on_disk(model_id)

    @staticmethod
    def _has_mmproj_on_disk(model_id: str) -> bool:
        slug = model_id.lower().split("/")[-1].split(":")[0]
        if len(slug) < 5:
            return False
        return any(slug[:10] in str(p).lower() for root in model_roots() for p in root.rglob("*mmproj*.gguf"))

    def _score_candidate(self, model_id: str) -> tuple[int, str]:
        """Rank models so loaded, vision-capable, VRAM-friendly models beat huge unloaded ones."""
        meta = self._v0_meta.get(model_id, {})
        score = 0
        if meta.get("state") == "loaded":
            score += 1000
        if meta.get("type") == "vlm":
            score += 250

        hay = f"{model_id} {meta.get('publisher', '')} {meta.get('arch', '')}".lower()
        for rank, hint in enumerate(FAST_MODEL_PREFERENCES):
            if hint in hay:
                score += 180 - rank * 10
                break
        if any(big in hay for big in OVERSIZED_HINTS):
            score -= 300
        return (score, model_id)

    async def ensure_ready(self) -> ModelInfo:
        """Find or start the model. Two callers at once share one start instead of launching two servers."""
        async with self._starting:
            return self.active_model or await self._connect()

    async def _connect(self) -> ModelInfo:
        """Connect to running backend (llama-server / LM Studio / Strata / Ollama) or auto-start headless CUDA 12 llama-server."""
        backend_urls = {
            "llama": "http://127.0.0.1:8080/v1",
            "lmstudio": "http://127.0.0.1:1234/v1",
            "strata": "http://127.0.0.1:8095/v1",
            "ollama": "http://127.0.0.1:11434/v1",
        }
        if self._cfg.backend in backend_urls:
            self._cfg.base_url = backend_urls[self._cfg.backend]

        models: list[str] = []
        detail = ""
        try:
            if self._cfg.backend == "llama" and self._cfg.auto_start_backend and port_is_free(8080):
                raise ConnectionError("nothing is running yet")
            models = await self.list_models()
        except Exception:
            # First check any already-running local servers when in "auto" mode
            if self._cfg.backend == "auto":
                for url in (
                    "http://127.0.0.1:8080/v1",
                    "http://127.0.0.1:1234/v1",
                    "http://127.0.0.1:8095/v1",
                    "http://127.0.0.1:11434/v1",
                ):
                    try:
                        resp = await self._client.get(f"{url}/models", timeout=1.2)
                        if resp.status_code == 200:
                            found = [
                                m["id"]
                                for m in resp.json().get("data", [])
                                if "id" in m and "embed" not in m["id"].lower()
                            ]
                            if found:
                                self._cfg.base_url = url
                                models = found
                                break
                    except Exception:
                        continue

            # Auto-start preferred backend if none responded
            if not models and self._cfg.auto_start_backend:
                if self._cfg.backend in ("llama", "auto"):
                    hint = "" if self._cfg.model == "auto" else self._cfg.model
                    ok, detail = await asyncio.to_thread(self._managed_backend.start_llama_server, hint, image_max_tokens=self._cfg.image_max_tokens)
                    if ok:
                        self._cfg.base_url = self._managed_backend.base_url
                        models = await self.list_models()
                elif self._cfg.backend == "lmstudio":
                    await self._try_start_lmstudio()
                    for _ in range(12):
                        await asyncio.sleep(0.5)
                        try:
                            models = await self.list_models()
                            break
                        except Exception:
                            continue

            # Last-resort fallback probe across remaining ports
            if not models:
                for fallback in (
                    "http://127.0.0.1:8080/v1",
                    "http://127.0.0.1:1234/v1",
                    "http://127.0.0.1:8095/v1",
                    "http://127.0.0.1:11434/v1",
                ):
                    if fallback == self._cfg.base_url.rstrip("/"):
                        continue
                    try:
                        resp = await self._client.get(f"{fallback}/models", timeout=1.2)
                        if resp.status_code == 200:
                            found = [
                                m["id"]
                                for m in resp.json().get("data", [])
                                if "id" in m and "embed" not in m["id"].lower()
                            ]
                            if found:
                                self._cfg.base_url = fallback
                                models = found
                                break
                    except Exception:
                        continue

        if not models:
            if self._cfg.backend in ("llama", "auto") and not (find_cuda_llama_server() and find_best_local_gguf()):
                raise ModelUnavailable("Freefall's model isn't on this PC yet.", detail)
            if self._cfg.backend in ("llama", "auto"):
                raise ModelUnavailable(
                    "The model couldn't start. Close games or other apps that use the graphics card, then try again.",
                    detail,
                )
            raise ModelUnavailable(
                f"{self._cfg.backend} isn't running. Start it, then try again.", f"no reply at {self._cfg.base_url}"
            )

        if self._cfg.model and self._cfg.model.lower() != "auto":
            want = self._cfg.model.lower()
            chosen = next((m for m in models if want in m.lower()), self._cfg.model)
        else:
            ranked = sorted(models, key=self._score_candidate, reverse=True)
            chosen = ranked[0]

        meta = self._v0_meta.get(chosen, {})
        self._active_model = ModelInfo(
            id=chosen,
            vision_capable=self._detect_vision_capability(chosen),
            server_url=self._cfg.base_url,
            loaded=(meta.get("state") == "loaded" or self._managed_backend.is_running),
        )
        return self._active_model

    async def prime(self, system_prompt: str) -> None:
        """Have the model read its instructions now, so the first request is as quick as the rest.
        On a slower graphics card this is several seconds the person would otherwise wait."""
        if self._active_model is None:
            return
        body: dict[str, Any] = {
            "model": self._active_model.id,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": "Ready?"}],
            "max_tokens": 1,
            "temperature": 0.0,
        }
        if self._cfg.disable_thinking and self._supports_extra_kwargs:
            body["reasoning_effort"] = "none"
        try:
            await self._client.post(
                self._cfg.base_url.rstrip("/") + "/chat/completions", headers=self._headers(), json=body, timeout=120.0
            )
        except httpx.HTTPError:
            pass  # only a head start: the first request works without it

    async def _try_start_lmstudio(self) -> None:
        lms = shutil.which("lms")
        if not lms:
            candidate = Path.home() / ".lmstudio" / "bin" / "lms.exe"
            if candidate.exists():
                lms = str(candidate)
        if not lms:
            return
        try:
            subprocess.Popen(
                [lms, "server", "start"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    def list_local_models_metadata(self) -> list[dict[str, Any]]:
        """Return verified local GGUF models on disk with size/vision/MTP capabilities."""
        return list_local_gguf_models()

    async def hot_swap_local_model(self, model_hint: str) -> ModelInfo:
        """Stop our own llama-server and start the chosen model. Servers other apps run are left alone."""
        async with self._starting:
            return await self._swap(model_hint)

    async def _swap(self, model_hint: str) -> ModelInfo:
        self._active_model = None
        self._cfg.model = model_hint
        self._vision_rejected_by_server = False
        self._supports_grammar = True
        await asyncio.to_thread(self._managed_backend.stop)
        await asyncio.sleep(0.8)  # the graphics card needs a moment to give the memory back
        ok, msg = await asyncio.to_thread(
            self._managed_backend.start_llama_server,
            model_hint,
            120.0,
            True,
            self._cfg.image_max_tokens,
        )
        if not ok:
            raise ModelUnavailable("That model couldn't start. It may be too big for this graphics card.", msg)
        self._cfg.base_url = self._managed_backend.base_url
        models = await self.list_models()
        chosen = models[0] if models else model_hint
        self._active_model = ModelInfo(
            id=chosen,
            vision_capable=self._detect_vision_capability(chosen),
            server_url=self._cfg.base_url,
            loaded=True,
        )
        return self._active_model

    def set_model(self, model_id: str) -> ModelInfo:
        self._cfg.model = model_id
        self._vision_rejected_by_server = False
        meta = self._v0_meta.get(model_id, {})
        self._active_model = ModelInfo(
            id=model_id,
            vision_capable=self._detect_vision_capability(model_id),
            server_url=self._cfg.base_url,
            loaded=(meta.get("state") == "loaded"),
        )
        return self._active_model

    async def stream_actions(
        self,
        system_prompt: str,
        user_prompt: str,
        image_data_uri: str | None = None,
        metrics: StreamMetrics | None = None,
        earlier: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream chat completion tokens and yield parsed action dicts the instant each JSON closes."""
        if self._active_model is None:
            await self.ensure_ready()
        assert self._active_model is not None

        use_image = bool(image_data_uri and self.vision_available)
        if metrics is not None:
            metrics.vision_used = use_image

        user_content: Any
        if use_image and image_data_uri:
            user_content = [
                {"type": "text", "text": user_prompt},
                {"type": "image_url", "image_url": {"url": image_data_uri, "detail": "low"}},
            ]
        else:
            user_content = user_prompt

        payload: dict[str, Any] = {
            "model": self._active_model.id,
            "messages": [
                {"role": "system", "content": system_prompt},
                *(earlier or []),
                {"role": "user", "content": user_content},
            ],
            "temperature": self._cfg.temperature,
            "max_tokens": self._cfg.max_tokens,
            "stream": True,
        }
        if self._cfg.disable_thinking and self._supports_extra_kwargs:
            payload["reasoning_effort"] = "none"
        if self._supports_grammar and should_use_grammar(self._active_model.id, self._cfg.constrained_grammar):
            payload["grammar"] = FREEFALL_ACTION_GBNF

        url = self._cfg.base_url.rstrip("/") + "/chat/completions"
        t0 = time.perf_counter()
        parser = IncrementalActionParser()

        async def _attempt(body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
            async with self._client.stream("POST", url, headers=self._headers(), json=body) as resp:
                if resp.status_code == 400:
                    err_text = (await resp.aread()).decode("utf-8", errors="replace")
                    raise _BadRequestError(err_text)
                resp.raise_for_status()

                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices")
                    if not choices:
                        continue
                    delta_obj = choices[0].get("delta") or {}
                    text_delta = delta_obj.get("content") or ""
                    if not text_delta:
                        continue

                    now_ms = (time.perf_counter() - t0) * 1000.0
                    if metrics is not None:
                        if metrics.ttft_ms == 0.0:
                            metrics.ttft_ms = now_ms
                        metrics.chunk_count += 1

                    for action in parser.feed(text_delta):
                        if metrics is not None:
                            if metrics.ttfa_ms == 0.0:
                                metrics.ttfa_ms = (time.perf_counter() - t0) * 1000.0
                            metrics.action_count += 1
                        yield action

                for action in parser.finish() or parser.rescue_reply():
                    if metrics is not None:
                        if metrics.ttfa_ms == 0.0:
                            metrics.ttfa_ms = (time.perf_counter() - t0) * 1000.0
                        metrics.action_count += 1
                    yield action

        try:
            async for act in _attempt(payload):
                yield act
        except _BadRequestError as exc:
            err_low = str(exc).lower()
            retry_body = dict(payload)
            if "grammar" in err_low:
                self._supports_grammar = False
                retry_body.pop("grammar", None)
            elif "reasoning_effort" in err_low or "chat_template_kwargs" in err_low or "thinking" in err_low or "unknown" in err_low:
                self._supports_extra_kwargs = False
                retry_body.pop("reasoning_effort", None)
                retry_body.pop("grammar", None)
            elif use_image and any(k in err_low for k in ("image", "vision", "mmproj", "multimodal", "content")):
                self._vision_rejected_by_server = True
                fallback_prompt = user_prompt.replace(
                    "SCREENSHOT: Attached (prefer #id from ELEMENTS; batch canvas tool + target [region] clicks together when both are visible; use normalized 0..1000 x,y or zoom only if no #id matches).",
                    "MODE: UIA+OS Fast Mode (no vision encoder loaded; use #id, hotkeys, open_app, open_url, focus_window).",
                )
                retry_body["messages"] = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": fallback_prompt},
                ]
                if metrics is not None:
                    metrics.vision_used = False
            else:
                self._supports_extra_kwargs = False
                retry_body.pop("reasoning_effort", None)
            async for act in _attempt(retry_body):
                yield act
        finally:
            if metrics is not None:
                metrics.total_ms = (time.perf_counter() - t0) * 1000.0

    async def close(self) -> None:
        await self._client.aclose()
        self._managed_backend.stop()


class _BadRequestError(Exception):
    pass
