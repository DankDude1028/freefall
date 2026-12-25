"""Run old and current microbench on one foreground fixture. No inputs dispatched."""
import asyncio
import json
import importlib.util
import sys
import tempfile
from pathlib import Path
from freefall import osworld_bench as bench
from freefall.win32_utils import get_foreground_window_info
from freefall.llm import prompts

async def compare():
    bench.enable_dpi_awareness()
    server = bench._ExtremeGauntletServer()
    cfg = bench.load_config()
    uia = bench.UIAExtractor()
    capture = bench.ScreenCapturer()
    client = bench.LocalLLMClient(cfg.llm)
    original = {}
    exec(Path("runs/original/freefall/llm/prompts.py").read_text(encoding="utf8"),original)
    spec = importlib.util.spec_from_file_location("old_screen", "runs/original/freefall/capture/screen.py")
    old = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = old
    spec.loader.exec_module(old)
    from freefall.capture.screen import CapturedFrame
    encoder = CapturedFrame.to_jpeg_base64
    current = vars(prompts)
    output = {"before": [], "after": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        p = bench._launch_app_window(bench._find_chromium(), server.url("/prefs"), Path(tmp), "OSWorld App Preferences")
        try:
            await client.ensure_ready()
            for variant in ["before","after","after","before","before","after"]:
                assert get_foreground_window_info().pid == p.pid
                version = original if variant=="before" else current
                CapturedFrame.to_jpeg_base64 = old.CapturedFrame.to_jpeg_base64 if variant=="before" else encoder
                bench.SYSTEM_PROMPT = version["SYSTEM_PROMPT"]
                bench.build_step_message = version["build_step_message"]
                metrics = await bench._run_micro_latency(cfg,capture,uia,client)
                assert get_foreground_window_info().pid == p.pid
                output[variant].append(metrics)
                print(variant, metrics, flush=True)
            Path("runs/paired.json").write_text(json.dumps(output,indent=2))
        finally:
            bench._kill_proc_tree(p)
            server.close()
            await client.close()
            capture.close()
            uia.close()

asyncio.run(compare())
