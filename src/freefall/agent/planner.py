"""Adaptive 1-Shot Task Planner: pairs optional local or cloud high-level planning with the 82 ms local reflex engine."""

from __future__ import annotations

import re

import httpx

from freefall.config import PlannerConfig
from freefall.llm.client import LocalLLMClient

_MULTI_CLAUSE_RE = re.compile(r"\b(then|after that|and then|next|finally|also|switch to|open .* and)\b", re.I)

PLANNER_SYSTEM = (
    "You are the high-level planner for Freefall, a fast Windows desktop agent. "
    "Break the user's goal into 3 to 6 short, concrete, ordered desktop milestones (1 line each, numbered 1..N). "
    "Be concise (<14 words per step). Never invent UI element IDs. Respect all negative/safety constraints."
)


def should_plan(goal: str, cfg: PlannerConfig) -> bool:
    """Zero latency overhead on crisp 1-4 step commands; auto-plan complex multi-clause/multi-app workflows."""
    if cfg.mode == "off":
        return False
    if cfg.mode == "always":
        return True
    g = goal.strip()
    if len(g) < cfg.auto_min_chars:
        return False
    clauses = len(_MULTI_CLAUSE_RE.findall(g)) + g.count(",")
    # Trigger local 4B self-planning only on genuinely long multi-stage paragraphs (or earlier if cloud planner is configured)
    min_clauses = 3 if (cfg.cloud_base_url and cfg.cloud_api_key and cfg.cloud_model) else 4
    return clauses >= min_clauses


def _parse_milestones(text: str, max_items: int = 6) -> list[str]:
    steps: list[str] = []
    for line in text.splitlines():
        clean = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip()
        if len(clean) >= 6:
            steps.append(clean[:110])
        if len(steps) >= max_items:
            break
    return steps


class TaskPlanner:
    """Generates a compact milestone checklist via optional cloud API or local Gemma 4 E4B."""

    def __init__(self, cfg: PlannerConfig) -> None:
        self._cfg = cfg

    async def build_plan(
        self,
        goal: str,
        active_window: str,
        open_windows: list[str],
        local_llm: LocalLLMClient,
    ) -> list[str]:
        if not should_plan(goal, self._cfg):
            return []

        user_msg = (
            f"GOAL: {goal}\n"
            f"ACTIVE_WINDOW: {active_window or '<none>'}\n"
            + (f"OPEN_WINDOWS: {', '.join(open_windows[:8])}\n" if open_windows else "")
            + f"Return at most {self._cfg.max_milestones} short numbered steps."
        )

        # Optional cloud planner escalation (OpenAI-compatible endpoint: Gemini / OpenAI / OpenRouter)
        if self._cfg.cloud_base_url and self._cfg.cloud_api_key and self._cfg.cloud_model:
            try:
                url = self._cfg.cloud_base_url.rstrip("/") + "/chat/completions"
                payload = {
                    "model": self._cfg.cloud_model,
                    "temperature": 0.1,
                    "max_tokens": 200,
                    "messages": [
                        {"role": "system", "content": PLANNER_SYSTEM},
                        {"role": "user", "content": user_msg},
                    ],
                }
                async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=3.0)) as client:
                    resp = await client.post(
                        url,
                        headers={
                            "Authorization": f"Bearer {self._cfg.cloud_api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                    if resp.status_code == 200:
                        content = resp.json()["choices"][0]["message"]["content"]
                        parsed = _parse_milestones(content, self._cfg.max_milestones)
                        if parsed:
                            return parsed
            except Exception:
                pass  # Fall back cleanly to local planner

        # 100% local 1-shot planner on the already-warm Gemma 4 E4B server (~250ms)
        try:
            info = local_llm.active_model
            if not info:
                return []
            url = info.server_url.rstrip("/") + "/chat/completions"
            payload = {
                "model": info.id,
                "temperature": 0.0,
                "max_tokens": 160,
                "stream": False,
                "messages": [
                    {"role": "system", "content": PLANNER_SYSTEM},
                    {"role": "user", "content": user_msg},
                ],
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=2.0)) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": "Bearer local", "Content-Type": "application/json"},
                    json=payload,
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"]
                    return _parse_milestones(content, self._cfg.max_milestones)
        except Exception:
            return []
        return []

    async def recover_stuck(
        self,
        goal: str,
        active_window: str,
        uia_excerpt: str,
        recent_history: list[str],
    ) -> str | None:
        """Optional 1-shot cloud frontier rescue hint when the local 4B reflex engine stalls on an unfamiliar UI."""
        if not (self._cfg.cloud_base_url and self._cfg.cloud_api_key and self._cfg.cloud_model):
            return None
        try:
            url = self._cfg.cloud_base_url.rstrip("/") + "/chat/completions"
            payload = {
                "model": self._cfg.cloud_model,
                "temperature": 0.1,
                "max_tokens": 90,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a desktop-agent recovery advisor. In 1 concise sentence (<25 words), "
                            "tell the local execution model the exact next UI action to get unstuck. Never invent IDs."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"GOAL: {goal}\nWINDOW: {active_window}\n"
                            f"RECENT: {' | '.join(recent_history[-6:])}\n"
                            f"SCREEN:\n{uia_excerpt[:1400]}"
                        ),
                    },
                ],
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                resp = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self._cfg.cloud_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if resp.status_code == 200:
                    hint = str(resp.json()["choices"][0]["message"]["content"]).strip()
                    return hint[:220] if hint else None
        except Exception:
            return None
        return None
