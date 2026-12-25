"""Configuration schema and loader for Freefall."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    # "llama" (fastest: headless CUDA 12 llama-server :8080), "lmstudio" (:1234), "strata" (:8095), "ollama" (:11434), or "auto"
    backend: Literal["auto", "llama", "lmstudio", "strata", "ollama"] = "llama"
    base_url: str = "http://127.0.0.1:8080/v1"
    api_key: str = "local"
    model: str = "gemma-4-e4b"
    vision_enabled: bool | Literal["auto"] = "auto"
    temperature: float = 0.08
    max_tokens: int = 280
    timeout_seconds: float = 45.0
    disable_thinking: bool = True
    auto_start_backend: bool = True
    llama_ctx_size: int = 16384
    image_max_tokens: int = Field(default=640, ge=0, le=4096)
    constrained_grammar: bool | None = None  # None=auto (on for Qwen3-VL, off for MTP models); True/False overrides


class SpeedConfig(BaseModel):
    direct_resolver: bool = True
    preset: Literal["turbo", "fast", "careful"] = "fast"
    max_batch_actions: int = 5
    max_steps_per_task: int = 60
    settle_poll_ms: int = 25
    settle_stable_ms: int = 85
    settle_max_wait_ms: int = 420
    vision_max_width: int = 1024
    vision_jpeg_quality: int = 78
    vision_prefer_active_window: bool = False

    @property
    def mouse_glide_ms(self) -> int:
        if self.preset == "turbo":
            return 0
        if self.preset == "careful":
            return 140
        return 35

    @property
    def inter_action_delay_ms(self) -> int:
        if self.preset == "turbo":
            return 12
        if self.preset == "careful":
            return 90
        return 25


class UIAConfig(BaseModel):
    enabled: bool = True
    max_elements: int = 75
    min_elements_for_uia_only: int = 4
    include_offscreen: bool = False


class VoiceConfig(BaseModel):
    enabled: bool = True
    tts_enabled: bool = True
    sound_cues_enabled: bool = True
    tts_rate: int = 2
    mode: Literal["ptt", "hands_free"] = "ptt"
    ptt_hotkey: str = "ctrl+space"
    wake_word: str = ""
    whisper_model: str = "base.en"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    compute_type: str = "auto"
    sample_rate: int = 16000
    vad_energy_threshold: float = 0.014
    vad_silence_ms: int = 360
    min_speech_ms: int = 160


class SafetyConfig(BaseModel):
    mouse_override_px: int = 22
    keyboard_override: bool = True
    double_esc_window_ms: int = 450
    confirm_high_risk: bool = True
    confirm_categories: list[str] = Field(
        default_factory=lambda: [
            "financial",
            "outgoing",
            "destructive",
            "credentials",
            "shell",
        ]
    )
    confirm_timeout_seconds: int = 0


class UIConfig(BaseModel):
    toggle_hud_hotkey: str = "alt+space"
    exclude_from_capture: bool = True
    show_reticles: bool = True


class PlannerConfig(BaseModel):
    mode: Literal["auto", "always", "off"] = "auto"
    auto_min_chars: int = 240
    max_milestones: int = 6
    cloud_base_url: str = ""
    cloud_api_key: str = ""
    cloud_model: str = ""


class MemoryConfig(BaseModel):
    enabled: bool = True
    path: str = ""


class WebConfig(BaseModel):
    # Lets Freefall look up live facts to answer a question. Only the search words leave the PC.
    enabled: bool = True


class FreefallConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    speed: SpeedConfig = Field(default_factory=SpeedConfig)
    uia: UIAConfig = Field(default_factory=UIAConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    planner: PlannerConfig = Field(default_factory=PlannerConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    web: WebConfig = Field(default_factory=WebConfig)


def default_config_path() -> Path:
    here = Path(__file__).resolve()
    for parent in [here.parent.parent.parent, Path.cwd()]:
        candidate = parent / "config.yaml"
        if candidate.exists():
            return candidate
    return Path.cwd() / "config.yaml"


def load_config(path: str | Path | None = None) -> FreefallConfig:
    cfg_path = Path(path) if path else default_config_path()
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        return FreefallConfig.model_validate(raw)
    return FreefallConfig()
