"""Helper script to inspect LM Studio models and optionally pull a fast vision model or Bonsai mmproj."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


RECOMMENDED_MODELS = {
    "qwen3-vl-4b": {
        "desc": "Fastest full-vision GUI model (~3.5 GB VRAM) — leaves 6+ GB VRAM for KV cache & CUDA Whisper",
        "lms_query": "Qwen3-VL-4B-Instruct-GGUF",
    },
    "qwen3-vl-8b": {
        "desc": "Higher-accuracy vision GUI model (~5.8 GB VRAM) — great OCR & dense desktop apps",
        "lms_query": "Qwen3-VL-8B-Instruct-GGUF",
    },
    "fara-7b": {
        "desc": "Microsoft Fara-7B specialized Computer-Use Agent (~5.5 GB VRAM, ~16 avg steps/task)",
        "lms_query": "Fara-7B-GGUF",
    },
    "bonsai-mmproj": {
        "desc": "Standalone vision tower (~0.7 GB) for your existing Ternary-Bonsai-2.5-27B on disk",
        "hf_repo": "prism-ml/Ternary-Bonsai-2.5-27B-GGUF",
        "hf_file": "Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf",
    },
}


def find_lms() -> str | None:
    found = shutil.which("lms")
    if found:
        return found
    candidate = Path.home() / ".lmstudio" / "bin" / "lms.exe"
    return str(candidate) if candidate.exists() else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Freefall local model setup helper")
    parser.add_argument(
        "--install",
        choices=list(RECOMMENDED_MODELS.keys()),
        help="Download one of the recommended vision models via LM Studio CLI",
    )
    parser.add_argument(
        "--start-bonsai",
        action="store_true",
        help="Start LM Studio headless server and load Ternary-Bonsai-2.5-27B immediately",
    )
    args = parser.parse_args()

    lms = find_lms()
    if not lms:
        print("LM Studio CLI (`lms`) not found. Install LM Studio or run llama-server / Ollama.")
        return 1

    if args.start_bonsai:
        print("Starting LM Studio local server and loading ternary-bonsai-2.5-27b (8k ctx, GPU max)...")
        subprocess.run([lms, "server", "start"], check=False)
        subprocess.run(
            [lms, "load", "ternary-bonsai-2.5-27b", "--context-length", "8192", "--gpu", "max", "-y"],
            check=False,
        )
        return 0

    if args.install:
        spec = RECOMMENDED_MODELS[args.install]
        if "lms_query" in spec:
            print(f"Downloading {args.install} via LM Studio: {spec['desc']}")
            return subprocess.call([lms, "get", spec["lms_query"]])
        print(
            f"To add vision to Ternary-Bonsai-2.5-27B, download {spec['hf_file']} from "
            f"https://huggingface.co/{spec['hf_repo']} into:\n"
            f"  {Path.home() / '.lmstudio' / 'models' / 'prism-ml' / 'Ternary-Bonsai-2.5-27B-GGUF'}"
        )
        return 0

    print("Freefall Recommended Vision Models for RTX 4070 Ti (12 GB VRAM):\n")
    for key, spec in RECOMMENDED_MODELS.items():
        print(f"  --install {key:<14} : {spec['desc']}")
    print("\nOr launch your existing Ternary-Bonsai-2.5-27B right now:")
    print("  uv run python scripts/setup_models.py --start-bonsai")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
