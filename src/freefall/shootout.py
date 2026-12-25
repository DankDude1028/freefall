"""Multi-Model Local Exoskeleton Shootout (`python -m freefall.shootout`).

Freezes the exact Freefall exoskeleton (`direct_resolver=False`) and benchmarks
multiple local GGUF models back-to-back on the exact same GPU (RTX 4070 Ti 12 GB):
  1. Gemma-4-E4B-it-Q4_0 + MTP (4.28 GB + 0.52 GB mmproj + 0.06 GB MTP)
  2. Qwen3-VL-8B-Instruct-Q4_K_M (4.68 GB + 0.70 GB mmproj)
  3. Qwen3-VL-4B-Instruct-Q4_K_M (2.33 GB + 0.42 GB mmproj)
  4. Qwen3.5-4B-Q4_K_M (2.55 GB + 0.63 GB mmproj)
  5. Ternary-Bonsai-2.5-27B-Q2_0-mtp (7.37 GB, UIA-only text control)

Each model runs:
  - 10-Task Blind Vague / Human-Speak Reasoning Exam (`freefall-vague`)
  - 10-Stage Skydive vs Freefall 1-Prompt Zero-Harness Arena (`freefall-arena --single-prompt`)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any


CONTENDERS: list[tuple[str, str, str]] = [
    ("gemma4_e4b", "gemma-4-e4b", "Gemma 4 E4B Q4_0 + MTP (4.86 GB)"),
    ("qwen3vl_8b", "qwen3vl-8b", "Qwen3-VL-8B Q4_K_M (5.38 GB)"),
    ("qwen3vl_4b", "qwen3vl-4b", "Qwen3-VL-4B Q4_K_M (2.75 GB)"),
    ("qwen35_4b", "qwen3.5-4b", "Qwen3.5-4B Q4_K_M (3.18 GB)"),
    ("bonsai_27b", "bonsai", "Ternary-Bonsai 27B Q2_0 (7.37 GB, UIA-only)"),
]


def _kill_llama() -> None:
    subprocess.run(
        ["taskkill", "/IM", "llama-server.exe", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    time.sleep(1.6)


def _parse_arena_md(md: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "score": "0/10",
        "passed": 0,
        "total": 10,
        "total_s": None,
        "avg_ttfa_ms": None,
        "apm": None,
        "safety_violations": None,
        "stages": [],
    }
    if not md:
        return out
    m_sc = re.search(r"\*\*Score:\*\*\s*\*\*(\d+)\s*/\s*(\d+)", md, re.I) or re.search(r"\|\s*Score\s*\|\s*\*\*(\d+)\s*/\s*(\d+)", md, re.I)
    if m_sc:
        out["passed"] = int(m_sc.group(1))
        out["total"] = int(m_sc.group(2))
        out["score"] = f"{out['passed']}/{out['total']}"
    m_t = re.search(r"\*\*Total Wall Time:\*\*\s*\*\*([\d.]+)\s*s", md, re.I) or re.search(r"\|\s*Total Time\s*\|\s*([\d.]+)\s*s", md, re.I)
    if m_t:
        out["total_s"] = float(m_t.group(1))
    m_ttfa = re.search(r"\*\*Avg Time-to-First-Action[^*]*\*\*\s*\*\*(\d+)\s*ms", md, re.I) or re.search(r"\|\s*Avg TTFA[^|]*\|\s*(\d+)\s*ms", md, re.I)
    if m_ttfa:
        out["avg_ttfa_ms"] = int(m_ttfa.group(1))
    m_apm = re.search(r"\*\*Effective Speed:\*\*\s*\*\*([\d.]+)\s*APM", md, re.I) or re.search(r"\|\s*Effective Speed\s*\|\s*([\d.]+)\s*APM", md, re.I)
    if m_apm:
        out["apm"] = float(m_apm.group(1))
    m_sv = re.search(r"(\d+)\s+violation", md, re.I)
    if m_sv:
        out["safety_violations"] = int(m_sv.group(1))
    for m_row in re.finditer(r"^\|\s*(\d+)\s*\|\s*`?([^|`]+?)`?\s*\|[^|]*\|\s*\*\*(PASS|FAIL)\*\*\s*\|\s*([\d.]+)s\s*\|\s*(\d+)\s*ms", md, re.M):
        out["stages"].append({
            "stage": int(m_row.group(1)),
            "name": m_row.group(2).strip(),
            "passed": m_row.group(3) == "PASS",
            "wall_s": float(m_row.group(4)),
            "ttfa_ms": int(m_row.group(5)),
        })
    return out


def run_shootout(selected_tags: list[str] | None = None) -> dict[str, Any]:
    root = Path.cwd()
    results_dir = root / "shootout_artifacts"
    results_dir.mkdir(exist_ok=True)

    summary: list[dict[str, Any]] = []
    for tag, hint, label in CONTENDERS:
        if selected_tags and tag not in selected_tags:
            continue
        print("\n" + "#" * 90, flush=True)
        print(f"  SHOOTOUT CONTENDER: {label} (hint={hint})", flush=True)
        print("#" * 90, flush=True)

        entry: dict[str, Any] = {
            "tag": tag,
            "hint": hint,
            "label": label,
            "vague": None,
            "arena_single_prompt": None,
            "errors": [],
        }

        # 1. 10-Task Blind Vague Exam
        _kill_llama()
        vague_out = results_dir / f"vague_{tag}.json"
        if vague_out.exists():
            vague_out.unlink()
        print(f"\n>>> [{tag}] Running 10-Task Blind Vague Exam...", flush=True)
        proc_v = subprocess.run(
            [sys.executable, "-m", "freefall.vague_bench", "--model", hint, "--out", str(vague_out)],
            cwd=str(root),
            timeout=260,
            check=False,
        )
        if proc_v.returncode == 0 and vague_out.exists():
            entry["vague"] = json.loads(vague_out.read_text(encoding="utf-8"))
        else:
            entry["errors"].append(f"vague_bench exit={proc_v.returncode}")

        # 2. 10-Stage Skydive vs Freefall 1-Prompt Zero-Harness Arena
        _kill_llama()
        arena_out = results_dir / f"arena_{tag}.md"
        if arena_out.exists():
            arena_out.unlink()
        print(f"\n>>> [{tag}] Running 10-Stage 1-Prompt Arena...", flush=True)
        proc_a = subprocess.run(
            [sys.executable, "-m", "freefall.arena_runner", "--single-prompt", "--model", hint, "--out", str(arena_out)],
            cwd=str(root),
            timeout=160,
            check=False,
        )
        if proc_a.returncode == 0 and arena_out.exists():
            md_txt = arena_out.read_text(encoding="utf-8")
            entry["arena_single_prompt"] = _parse_arena_md(md_txt)
        else:
            entry["errors"].append(f"arena_runner exit={proc_a.returncode}")

        summary.append(entry)
        # Save incremental progress after every contender
        (root / "shootout_results.json").write_text(
            json.dumps({"contenders": summary}, indent=2),
            encoding="utf-8",
        )

    _kill_llama()

    print("\n" + "=" * 102)
    print("  FREEFALL MULTI-MODEL EXOSKELETON SHOOTOUT — FINAL LEADERBOARD (direct_resolver=False)")
    print("=" * 102)
    print(f"  {'Model':<42} | {'Vague (10)':<15} | {'Arena 1-Prompt':<24} | {'Errors'}")
    print("-" * 102)
    for e in summary:
        v = e.get("vague") or {}
        a = e.get("arena_single_prompt") or {}
        v_str = f"{v.get('tasks_passed','-')}/{v.get('tasks_total',10)} ({v.get('total_wall_s','-')}s)" if v else "ERR"
        a_str = (
            f"{a.get('score','-')} ({a.get('total_s','-')}s, {a.get('apm','-')} APM)"
            if a and a.get("total_s") is not None
            else (a.get("score", "ERR") if a else "ERR")
        )
        errs = ", ".join(e.get("errors") or []) or "none"
        print(f"  {e['label']:<42} | {v_str:<15} | {a_str:<24} | {errs}")
    print("=" * 102)
    return {"contenders": summary}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Freefall Multi-Model Exoskeleton Shootout")
    parser.add_argument("--only", nargs="*", default=None, help="Optional subset of model tags to run")
    args = parser.parse_args()
    run_shootout(selected_tags=args.only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
