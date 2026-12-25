"""Continuous local desktop workload. Run with uv run python scripts/sustained.py."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from random import Random
import statistics
import tempfile
import threading
import time

from freefall.agent.loop import AgentController, AgentCallbacks
from freefall.capture.screen import ScreenCapturer
from freefall.capture.uia import UIAExtractor
from freefall.config import load_config
from freefall.input.executor import InputExecutor
from freefall.input.monitor import HardwareSafetyMonitor
from freefall.osworld_bench import _find_chromium, _launch_app_window, _kill_proc_tree
from freefall.win32_utils import enable_dpi_awareness, get_foreground_window_info

PAGE = b"""<!doctype html><title>Local inventory entry</title>
<style>body{font:20px system-ui;padding:40px}input,button{font-size:20px;margin:14px;padding:6px}label{display:block}</style>
<h1>Inventory entry</h1><form id="entry"></form>
<script>
let count=0;
const fields=['Part number','Bay','Stock level','Reference'];
function render(){
  entry.replaceChildren();
  fields.push(fields.shift());
  for(const name of fields){
    const row=document.createElement('label'),input=document.createElement('input');
    input.name=name;input.setAttribute('aria-label',name);input.autocomplete="off";
    row.append(name,input);entry.append(row);
  }
  const b=document.createElement('button'); b.textContent='Record item';entry.append(b);
}
entry.onsubmit=e=>{
 e.preventDefault();
 const row=Object.fromEntries(new FormData(entry));
 render();
 fetch('/item',{method:'POST',body:JSON.stringify({count:++count,row})});
};
render();
</script>"""


def main():
    enable_dpi_awareness()
    browser = _find_chromium()
    assert browser
    cfg = load_config()
    cfg.speed.preset = "turbo"
    cfg.safety.confirm_high_risk = True
    records = Queue()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE)

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/item" or not 0 < size < 1024:
                self.send_error(400)
                return
            records.put(json.loads(self.rfile.read(size)))
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    capturer = ScreenCapturer()
    uia = UIAExtractor()
    monitor = HardwareSafetyMonitor(mouse_override_px=cfg.safety.mouse_override_px, keyboard_override=True)
    executor = InputExecutor()
    executor.set_abort_event(monitor.abort_event)
    finished = threading.Event()
    steps = []
    window = None

    def allow(action, bundle):
        active = get_foreground_window_info()
        if not window or active != window or bundle.uia.window != window:
            return False
        if action["op"] not in ("type_id", "click_id"):
            return False
        el = bundle.uia.get_by_id(int(action["id"]))
        if not el or el.is_password or el.is_chrome:
            return False
        if action["op"] == "type_id":
            return el.role == "input" and expected.get(el.name) == action["text"] and not action.get("enter")
        return el.role == "btn" and el.name == "Record item" and action.get("button", "left") == "left"

    callbacks = AgentCallbacks(
        on_state=lambda state, _: finished.set() if state == "idle" else None,
        on_telemetry=steps.append,
        allow_action=allow,
        on_confirm_needed=lambda risk: agent.resolve_confirmation(False),
        on_log=lambda kind, msg: print(kind, msg, flush=True) if kind in {"warn", "error"} else None,
    )
    agent = AgentController(cfg, capturer, uia, executor, monitor, callbacks)
    monitor.start()
    agent.start()
    proc = None
    rng = Random(15963)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        try:
            deadline = time.perf_counter() + 60
            while agent.llm_client.active_model is None:
                if time.perf_counter() > deadline:
                    raise RuntimeError("No local model")
                time.sleep(0.1)
            proc = _launch_app_window(
                browser, f"http://127.0.0.1:{server.server_port}/", Path(tmp), "Local inventory entry"
            )
            window = get_foreground_window_info()
            assert window and window.pid == proc.pid and window.title.startswith("Local inventory entry")
            completed = []
            start = time.perf_counter()
            while time.perf_counter() - start < 60:
                expected = {
                    "Part number": f"P{rng.randrange(100000, 999999)}",
                    "Stock level": str(rng.randrange(1, 250)),
                    "Reference": f"R{rng.randrange(100000, 999999)}",
                    "Bay": f"B{rng.randrange(100, 999)}",
                }
                items = list(expected.items())
                rng.shuffle(items)
                goal = ", ".join(f'type "{v}" into {k}' for k, v in items) + ', then click "Record item".'
                finished.clear()
                if monitor.abort_event.is_set():
                    raise RuntimeError("User override")
                agent.submit_command(goal)
                if not finished.wait(5):
                    raise RuntimeError("Task timed out")
                while agent.is_running:
                    time.sleep(0.001)
                if monitor.abort_event.is_set():
                    raise RuntimeError("User override")
                result = records.get(timeout=2)
                if result != {"count": len(completed) + 1, "row": expected}:
                    raise RuntimeError(f"Row mismatch at {len(completed) + 1}: {result}, expected {expected}")
                completed.append(time.perf_counter() - start)
                if len(completed) % 50 == 0:
                    print(len(completed), "verified", round(completed[-1], 2), "seconds", flush=True)
            elapsed = time.perf_counter() - start
            assert records.empty() and sum(s.inputs for s in steps) == len(completed) * 5
            report = {
                "elapsed_s": elapsed,
                "records": len(completed),
                "verified_operations": len(completed) * 5,
                "apm": 300 * len(completed) / elapsed,
                "reaction_median_ms": statistics.median(s.reaction_ms for s in steps),
                "direct_steps": sum(s.direct for s in steps),
                "steps": len(steps),
                "verified_ops_per_10s": [
                    5 * sum(t <= end and t > end - 10 for t in completed)
                    for end in range(10, 61, 10)
                ],
                "completion_times_s": completed,
            }
            print({k: v for k, v in report.items() if not isinstance(v, list)})
            dest = Path("runs/series")
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "sustained.json").write_text(json.dumps(report, indent=2))
        finally:
            agent.stop_service()
            monitor.stop()
            uia.close()
            capturer.close()
            _kill_proc_tree(proc)
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
