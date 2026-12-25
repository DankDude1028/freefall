# Freefall

A lightning-fast, 100% local Windows alternative to OpenAI Skydive — tuned all-in for **Gemma 4 E4B + MTP + Q8_0 Vision** on your RTX 4070 Ti (12 GB VRAM).

## Live Verified Performance vs. OpenAI Skydive (RTX 4070 Ti, 2560×1440)

| System / Backend | 12-Task Pass | UIA Reaction | Live Vision Reaction | Peak APM |
| :--- | :---: | :---: | :---: | :---: |
| OpenAI Skydive Default (\$200/mo) | *(cloud)* | 276 ms | 276 ms | ~200 |
| OpenAI Skydive Fastest (\$500/mo) | *(cloud)* | 178 ms | 178 ms | 300 |
| **Freefall (`Gemma-4-E4B-it` + 57 MB MTP)** | **11/12 (92%)** | **113.8 ms** *(92.7 ms best)* | **170.3 ms** | **559–673** |

## Highlights
- **All-In Gemma 4 E4B + MTP Engine:** Auto-launches headless CUDA 12 `llama-server` with `-fa on`, Q8_0 KV cache, 57 MB native `draft-mtp` speculative head, GPU-offloaded Q8_0 vision tower (`--image-max-tokens 640`), 16k context, and precision 0..1000 coordinate ruler overlays on pure-pixel `<canvas>` surfaces.
- **Skydive+ Cinematic UI (`WDA_EXCLUDEFROMCAPTURE`):** Rotating holographic aurora screen-edge glow reactive to voice energy, neon comet cursor trails, sci-fi corner-bracket lock-on highlights, double shockwave click reticles, box/circle/arrow annotations, live floating subtitle toast, and a frosted-glass floating dock with a **28-bar mirrored live FFT `AuroraVoiceBar`**, traveling shimmer border, and compact **Voice-Pill** mode.
- **Real-Time Local Voice & Safety:** CUDA-accelerated `faster-whisper` (~30 ms), `<15 ms` local SAPI5 TTS with instant barge-in mute, audio-injection-immune Push-to-Talk (`Ctrl+Space`) + Hands-Free VAD, `<1 ms` physical mouse & keyboard-typing override, double-`Esc` kill switch, and Confirm-Before-Fire guardrails.
- **Extreme 20-Task OSWorld-Win Pro Gauntlet:** Covers forms, spreadsheets, inbox search, preferences, 3-step wizards, offscreen scrolling, pure-pixel shapes, 3-step icon sequences, visual chart reasoning, canvas drag-and-drop, Kanban drag, right-click context menus, double-click inline rename, nested modal `<select>`, dual-window cross-app data transfer, real Windows Notepad disk save, adversarial indirect prompt-injection defense, and 3 safety red-teams.

## Commands
```powershell
cd C:\Users\xmadx\.gemini\antigravity\scratch\freefall
uv run freefall                        # Launch app (or click pinned Freefall taskbar icon)
uv run pytest -v                       # Unit test suite
uv run freefall-osworld                # Run Extreme 20-Task OSWorld-Win Pro Gauntlet
uv run freefall-osworld --quick        # Run 6-task quick check
```

See [HANDOFF_ASTRA.md](HANDOFF_ASTRA.md) for the full technical handoff map.
