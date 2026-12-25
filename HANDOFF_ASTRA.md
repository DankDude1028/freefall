# Freefall — Project Handoff Guide (for Astra / Collaborators)

**Project Root:** `C:\Users\xmadx\.gemini\antigravity\scratch\freefall`  
**Target Hardware:** NVIDIA RTX 4070 Ti (12 GB VRAM), Intel i5-12600KF, 16 GB RAM, Windows 11, 2560×1440 primary display.

---

## 1. Champion Model & Runtime (All-In on Gemma 4 E4B + MTP)

Headless **CUDA 12 `llama-server.exe`** (`2.90.0`, auto-discovered from `~/.lmstudio/extensions/backends/`) running:
- **Weights:** `C:\Users\xmadx\.lmstudio\models\ggml-org\gemma-4-E4B-it-GGUF\gemma-4-E4B-it-Q4_0.gguf` (4.38 GB)
- **Vision Tower:** `mmproj-gemma-4-E4B-it-Q8_0.gguf` (534 MB, GPU-offloaded via `--mmproj-offload`)
- **Speculative Draft Head:** `mtp-gemma-4-E4B-it-Q4_0.gguf` (57 MB, enabled via `--spec-type draft-mtp -md ...`)
- **Turbo Server Flags (`src/freefall/llm/launcher.py`):**
  `-ngl 99 -fa on -c 16384 -b 2048 -ub 1024 -np 1 -ctk q8_0 -ctv q8_0 --prio 3 --prio-batch 3 -sps 0.25 --reasoning off --reasoning-budget 0 --cache-reuse 256 --jinja --mmproj-offload --image-max-tokens 640`

### Last Verified Live Benchmarks (12-Task Gauntlet, prior to 20-Task expansion)
| System | Pass Rate | UIA TTFT | UIA Reaction | Live 2560×1440 Vision | Peak APM |
| :--- | :---: | :---: | :---: | :---: | :---: |
| OpenAI Skydive Default (\$200/mo) | cloud | — | 276 ms | 276 ms | ~200 |
| OpenAI Skydive Fastest (\$500/mo) | cloud | — | 178 ms | 178 ms | 300 |
| **Freefall (`Gemma-4-E4B-it` + MTP)** | **11/12 (92%)** | **29.6 ms** | **113.8 ms** *(92.7 ms best)* | **170.3 ms** | **559–673** |

---

## 2. Key Architecture Map

- **`src/freefall/main.py`** — Entrypoint, Per-Monitor DPI v2, `AppUserModelID`, System Tray, single-instance summon IPC (`127.0.0.1:47831`), `pythonw.exe` log redirection (`~/.freefall/freefall.log`).
- **`src/freefall/llm/launcher.py`** — Auto-launches & stops headless CUDA 12 `llama-server` maxed out for Gemma 4 E4B + MTP + Q8_0 vision.
- **`src/freefall/llm/client.py` & `parser.py` & `prompts.py`** — Async SSE streaming client, incremental JSONL action dispatcher (fires action #1 before token stream ends), anti-prompt-injection Gemma 4 system prompt.
- **`src/freefall/capture/screen.py` & `diff.py` & `uia.py`** — 60 FPS continuous DXGI Desktop Duplication (`0.0 ms` cached read), OpenCV SIMD JPEG encoding (`~5 ms`), **0..1000 graph-paper coordinate ruler overlay** on pure-pixel `<canvas>` frames for <10px Gemma 4 grounding, `<1 ms` visual settle detector, single-IPC `IUIAutomation::FindAllBuildCache` STA COM worker with chrome demotion + `VISIBLE_TEXT` reading + password masking.
- **`src/freefall/input/executor.py` & `monitor.py`** — 64-bit Win32 `SendInput` (glide/click/right-click/double-click/drag/scroll/Unicode burst typing/Tier 0 OS fast-path) + `<1 ms` `WH_MOUSE_LL` / `WH_KEYBOARD_LL` physical mouse & typing override + double-`Esc` kill switch + `Ctrl+Space` PTT + `Alt+Space` HUD toggle.
- **`src/freefall/voice/audio.py` & `stt.py` & `tts.py`** — WASAPI mic-only capture, real-time 14-band FFT spectrum emitter, PTT + Hands-Free VAD, CUDA/CPU `faster-whisper`, `<15 ms` Windows SAPI5 TTS with instant barge-in mute.
- **`src/freefall/ui/overlay.py` & `hud.py`** — Click-through `WDA_EXCLUDEFROMCAPTURE` Skydive+ overlay (rotating aurora perimeter glow reactive to voice energy, neon comet cursor trail, sci-fi corner-bracket lock-on highlights, double shockwave click reticles, box/circle/arrow annotations, live floating subtitle toast) + frosted-glass floating Voice Bar & Command Dock (`AuroraVoiceBar` 28-bar mirrored FFT visualizer, traveling holographic shimmer border, compact Voice-Pill toggle, live speech bubble chip, Confirm-Before-Fire inline gate).
- **`src/freefall/osworld_bench.py`** — **Extreme 20-Task OSWorld-Win Pro Gauntlet** (NOT yet executed after expansion — ready for you + Astra to run!).

---

## 3. Ready-to-Run Commands (for You + Astra)

```powershell
cd C:\Users\xmadx\.gemini\antigravity\scratch\freefall

# Launch Freefall desktop app (or use pinned Freefall taskbar icon)
uv run freefall

# Run unit tests (0.5s, no GUI windows)
uv run pytest -v

# Run the NEW Extreme 20-Task OSWorld-Win Pro Gauntlet on Gemma 4 E4B + MTP
uv run freefall-osworld --model gemma-4-e4b

# Or quick 6-task subset / multi-model race
uv run freefall-osworld --model gemma-4-e4b --quick
uv run freefall-osworld --race gemma-4-e4b qwen3vl-4b
```

## 4. Highest-Leverage Next Ideas for Astra
1. **Verify the new 0..1000 precision ruler** on `T08_Canvas_Icon_Sequence`, `T10_Canvas_Drag_Drop`, and `T11_Kanban_Drag_Move` in the 20-task gauntlet and tune drag/right-click/select-dropdown mechanics where needed.
2. **Native Gemma 4 Audio Input:** Gemma 4 E4B natively accepts audio tokens in its architecture — if `llama-server` / `mtmd` adds direct audio input support in a future build, Freefall can bypass Whisper STT completely for true mid-sentence act-while-speaking!
3. **Streaming Partial Whisper:** Add a 400 ms sliding-window partial transcript preview in `VoicePipeline` so the HUD's live speech bubble streams words *while* you're still speaking!
4. **Native `<select>` Option Picking:** In `uia.py` / `executor.py`, verify how `T14_Modal_Nested_Select` interacts with HTML `<select>` controls (click + ArrowDown/type option text + Enter, or UIA `ExpandCollapse`/`SelectionItemPattern`).
