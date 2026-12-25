# Freefall Mobile (Android — Samsung Galaxy Z Fold 8 Ultra / SM8850)

Android 1:1 companion port of Freefall (`com.foldharness.app`, v6.0.0) using Jetpack Compose, Qualcomm GenieX (`com.qualcomm.qti:geniex-android:0.10.0`), Android Accessibility UIA, and a floating Skydive-style One-Bar overlay.

## Key Modules (`app/src/main/java/com/foldharness/app/`)
- `harness/AgentHarness.kt` — Main closed-loop agent controller (Talk vs. Work, Guide Mode, Pause/Resume on touch, mid-task talk, post-task verification, stale-target approval verification).
- `harness/TalkRouter.kt` — 1:1 port of `src/freefall/agent/talk.py` + `named_control`.
- `harness/WebLookupEngine.kt` — 1:1 port of `src/freefall/agent/web.py` (Open-Meteo weather, Google News RSS, DuckDuckGo HTML, PII & private-IP guards).
- `harness/CompletionVerifier.kt` — 1:1 port of `src/freefall/agent/verify.py`.
- `harness/SafetyClassifier.kt` — Consequence-based safety gate + `approvedTargetUnchanged`.
- `harness/AndroidDirectExecutor.kt` — Tier-0 fast-paths (whole-phone ROMs/folder search, Settings deep-links, alarms, URLs, live UIA actions).
- `accessibility/FreefallAccessibilityService.kt` + `UiSnapshot.kt` + `SemanticUiaAnnotator.kt` — Multi-window UIA extraction, descendant label merging, inline semantic row context, reliable tap/type+IME Enter.
- `overlay/FreefallOverlayService.kt` + `AuroraOverlayView.kt` — Floating matte One-Bar (`bar_dark.png`) and Guide/Waiting overlay (`overlay_dark.png`).
- `ui/components/FreefallBarComponents.kt` + `FreefallSettingsPane.kt` + `ChatPane.kt` + `FoldHarnessScreen.kt` — Adaptive Z Fold cover/unfolded Compose UI matching `bar_dark.png` and `settings_dark.png`.
- `inference/GenieXInferenceEngine.kt` + `MemoryGuardrails.kt` + `BundledModelBootstrapper.kt` — On-device QAIRT / `llama_cpp` inference + 12 GB RAM guardrails + `onTrimMemory` Foreground Service.

## Bundled Model Weights (excluded from Git via `.gitignore`)
Place `Qwen3-4B-Instruct-2507-Q4_0.gguf` (2.3 GB) at `app/src/main/assets/models/Qwen3-4B-Instruct-2507-Q4_0.gguf` before building the production APK.

## Build & Test
```bash
# Run all 41 unit + Robolectric Compose UI tests (skips 2.3 GB asset for 32-bit Robolectric FileMap)
./gradlew testDebugUnitTest -PemuTest=true --no-daemon

# Build production arm64-v8a APK with GenieX NPU libs + bundled GGUF
./gradlew lintDebug assembleDebug --no-daemon
```
