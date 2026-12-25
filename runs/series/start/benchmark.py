"""Live hardware latency benchmark for Freefall on your local rig."""

from __future__ import annotations

import asyncio
import time

from freefall.capture.diff import compute_frame_diff
from freefall.capture.screen import ScreenCapturer
from freefall.capture.uia import UIAExtractor
from freefall.config import load_config
from freefall.llm.client import LocalLLMClient, StreamMetrics
from freefall.llm.prompts import SYSTEM_PROMPT, build_step_message
from freefall.win32_utils import enable_dpi_awareness


async def _run_benchmark() -> None:
    enable_dpi_awareness()
    cfg = load_config()

    print("=" * 64)
    print("  FREEFALL LOCAL LATENCY BENCHMARK")
    print("=" * 64)

    # 1. Screen capture speed (10 frames)
    capturer = ScreenCapturer(prefer_dxgi=True)
    cap_times: list[float] = []
    enc_times: list[float] = []
    thumbs = []
    for _ in range(10):
        frame = capturer.grab()
        cap_times.append(frame.capture_ms)
        thumbs.append(frame.to_thumbnail())
    _, ew, eh, enc_ms = frame.to_jpeg_base64(
        max_width=cfg.speed.vision_max_width,
        quality=cfg.speed.vision_jpeg_quality,
    )
    enc_times.append(enc_ms)

    t_diff = time.perf_counter()
    diff_m = compute_frame_diff(thumbs[0], thumbs[-1])
    diff_ms = (time.perf_counter() - t_diff) * 1000.0

    print(f"[Capture] Backend: {capturer.backend.upper()} | Frame: {frame.width}x{frame.height}")
    print(
        f"[Capture] Avg grab: {sum(cap_times)/len(cap_times):.2f} ms "
        f"(min {min(cap_times):.2f} ms) | JPEG ({ew}x{eh}): {enc_ms:.2f} ms | Diff: {diff_ms:.3f} ms (changed={diff_m.changed})"
    )

    # 2. Windows UIA CacheRequest extraction speed (5 runs)
    uia = UIAExtractor(max_elements=cfg.uia.max_elements)
    uia_times: list[float] = []
    snap = None
    for _ in range(5):
        snap = uia.snapshot()
        uia_times.append(snap.extract_ms)
    # Exclude first cold COM init from steady-state average
    steady = uia_times[1:] if len(uia_times) > 1 else uia_times
    win_label = snap.window.title[:40] if (snap and snap.window) else "<none>"
    print(
        f"[UIA]     Cold: {uia_times[0]:.1f} ms | Steady avg: {sum(steady)/len(steady):.1f} ms "
        f"| Elements: {len(snap.elements) if snap else 0} | Window: {win_label}"
    )

    # 3. Local LLM Streaming TTFT + TTFA benchmark (non-destructive dry run!)
    llm = LocalLLMClient(cfg.llm)
    try:
        info = await llm.ensure_ready()
        print(f"[LLM]     Server: {info.server_url} | Model: {info.id} | Vision: {llm.vision_available}")
        prompt = build_step_message(
            goal="Dry run benchmark: simply emit a say action with 'Ready' and a done action.",
            step_num=1,
            uia_text=snap.format_for_prompt() if snap else "ACTIVE_WINDOW: <none>",
            recent_history=[],
            has_image=False,
            vision_available=llm.vision_available,
        )
        # Run 2 turns: turn 1 warms KV cache prefix, turn 2 measures steady-state KV-cached TTFA!
        for run_idx in (1, 2):
            metrics = StreamMetrics()
            actions = []
            async for act in llm.stream_actions(SYSTEM_PROMPT, prompt, metrics=metrics):
                actions.append(act)
            label = "Warmup (cold KV)" if run_idx == 1 else "Steady (cached KV)"
            est_apm = (60000.0 / max(50.0, metrics.ttfa_ms or metrics.total_ms)) * max(1, len(actions))
            print(
                f"[LLM #{run_idx}]  {label}: TTFT={metrics.ttft_ms:.0f} ms | "
                f"TTFA={metrics.ttfa_ms:.0f} ms | Total={metrics.total_ms:.0f} ms | "
                f"Actions={len(actions)} | Est. peak={est_apm:.0f} APM"
            )
    except Exception as exc:
        print(f"[LLM]     Skipped live inference test: {type(exc).__name__}: {exc}")
    finally:
        await llm.close()
        uia.close()
        capturer.close()

    print("=" * 64)


def main() -> int:
    asyncio.run(_run_benchmark())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
