"""Unit tests for LocalLLMClient model selection and vision capability detection."""

from freefall.config import LLMConfig
from freefall.llm.client import LocalLLMClient


def test_prefers_loaded_and_vram_friendly_models_over_oversized():
    client = LocalLLMClient(LLMConfig())
    client._v0_meta = {
        "ud@iq4_xs": {
            "id": "ud@iq4_xs",
            "type": "llm",
            "publisher": "Qwen4-35B-A3B-GGUF",
            "state": "not-loaded",
        },
        "ternary-bonsai-2.5-27b": {
            "id": "ternary-bonsai-2.5-27b",
            "type": "llm",
            "publisher": "prism-ml",
            "state": "not-loaded",
        },
        "qwen3-vl-4b-instruct": {
            "id": "qwen3-vl-4b-instruct",
            "type": "vlm",
            "publisher": "Qwen",
            "state": "not-loaded",
        },
    }

    ranked = sorted(client._v0_meta.keys(), key=client._score_candidate, reverse=True)
    # Fast VLM ranks #1, Bonsai 27B ranks #2, oversized 35B ranks last
    assert ranked == ["qwen3-vl-4b-instruct", "ternary-bonsai-2.5-27b", "ud@iq4_xs"]

    # If Bonsai is already loaded, prefer it immediately so we don't trigger a slow model swap
    client._v0_meta["ternary-bonsai-2.5-27b"]["state"] = "loaded"
    ranked_loaded = sorted(client._v0_meta.keys(), key=client._score_candidate, reverse=True)
    assert ranked_loaded[0] == "ternary-bonsai-2.5-27b"


def test_detects_vlm_vs_llm_authoritatively():
    client = LocalLLMClient(LLMConfig())
    client._v0_meta = {
        "qwen3-vl-4b-instruct": {"id": "qwen3-vl-4b-instruct", "type": "vlm"},
        "ternary-bonsai-2.5-27b": {"id": "ternary-bonsai-2.5-27b", "type": "llm", "capabilities": ["tool_use"]},
    }
    assert client._detect_vision_capability("qwen3-vl-4b-instruct") is True
    assert client._detect_vision_capability("ternary-bonsai-2.5-27b") is False


def test_launcher_discovers_local_cuda_llama_and_gguf():
    from freefall.llm.launcher import find_best_local_gguf, find_cuda_llama_server

    found_bin = find_cuda_llama_server()
    assert found_bin is not None
    exe, dll_dirs = found_bin
    assert exe.name.lower() == "llama-server.exe"
    assert len(dll_dirs) >= 1

    found_gguf = find_best_local_gguf()
    assert found_gguf is not None
    model_path, _ = found_gguf
    assert model_path.suffix.lower() == ".gguf"
    assert "bonsai" in model_path.name.lower() or model_path.stat().st_size < 11 * 1024**3

