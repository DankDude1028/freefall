package com.foldharness.app.harness

import com.foldharness.app.inference.EngineStreamEvent
import com.foldharness.app.inference.GenerationParams
import com.foldharness.app.inference.InferenceEngine
import com.foldharness.app.inference.InferenceMessage
import com.foldharness.app.tools.ApprovalMode

enum class PlannerMode(val wireValue: String, val buttonLabel: String) {
    AUTO("auto", "Plan:A"),
    ALWAYS("always", "Plan:ON"),
    OFF("off", "Plan:0");

    fun next(): PlannerMode = when (this) {
        AUTO -> ALWAYS
        ALWAYS -> OFF
        OFF -> AUTO
    }
}

enum class SpeedPreset(
    val wireValue: String,
    val approvalMode: ApprovalMode,
    val maxSteps: Int,
    val settleDelayMs: Long
) {
    FAST("fast", ApprovalMode.AUTO_WRITES, 10, 420L),
    TURBO("turbo", ApprovalMode.TURBO, 14, 240L),
    CAREFUL("careful", ApprovalMode.SAFE, 8, 550L);

    fun next(): SpeedPreset = when (this) {
        FAST -> TURBO
        TURBO -> CAREFUL
        CAREFUL -> FAST
    }

    companion object {
        fun fromWire(wire: String?): SpeedPreset =
            entries.firstOrNull { it.wireValue.equals(wire, ignoreCase = true) } ?: TURBO
    }
}

/**
 * 1:1 Kotlin port of Freefall's `agent/planner.py` (`TaskPlanner` + `should_plan`).
 * Zero latency overhead on crisp 1–4 step commands; generates a compact 3–6 milestone checklist
 * when [PlannerMode.ALWAYS] is active or when a long multi-clause goal triggers [PlannerMode.AUTO].
 */
object FreefallPlanner {
    private val MULTI_CLAUSE_RE = Regex(
        """\b(then|after that|and then|next|finally|also|switch to|open .* and)\b""",
        RegexOption.IGNORE_CASE
    )

    private const val PLANNER_SYSTEM =
        "You are the high-level planner for Freefall, a fast Android phone agent. " +
            "Break the user's goal into 3 to 6 short, concrete, ordered phone milestones (1 line each, numbered 1..N). " +
            "Be concise (<14 words per step). Never invent UI element IDs. Respect all safety constraints."

    fun shouldPlan(goal: String, mode: PlannerMode, minChars: Int = 72): Boolean {
        return when (mode) {
            PlannerMode.OFF -> false
            PlannerMode.ALWAYS -> true
            PlannerMode.AUTO -> {
                val g = goal.trim()
                if (g.length < minChars) return false
                val clauses = MULTI_CLAUSE_RE.findAll(g).count() + g.count { it == ',' }
                clauses >= 3
            }
        }
    }

    fun parseMilestones(text: String, maxItems: Int = 6): List<String> {
        val steps = mutableListOf<String>()
        for (line in text.lineSequence()) {
            val clean = line.replace(Regex("""^\s*(?:[-*•]|\d+[.)])\s*"""), "").trim()
            if (clean.length >= 6) {
                steps.add(clean.take(110))
            }
            if (steps.size >= maxItems) break
        }
        return steps
    }

    suspend fun buildPlan(
        goal: String,
        mode: PlannerMode,
        activeApp: String,
        engine: InferenceEngine,
        maxMilestones: Int = 6
    ): List<String> {
        if (!shouldPlan(goal, mode)) return emptyList()
        val prompt = buildString {
            appendLine("GOAL: $goal")
            appendLine("ACTIVE_APP: ${activeApp.ifBlank { "<home>" }}")
            append("Return at most $maxMilestones short numbered steps.")
        }
        val sb = StringBuilder()
        runCatching {
            engine.generateStream(
                messages = listOf(
                    InferenceMessage("system", PLANNER_SYSTEM),
                    InferenceMessage("user", prompt)
                ),
                params = GenerationParams(
                    maxTokens = 160,
                    temperature = 0.05f,
                    enableThinking = false
                )
            ).collect { ev ->
                if (ev is EngineStreamEvent.Token) sb.append(ev.text)
            }
        }
        return parseMilestones(sb.toString(), maxMilestones)
    }
}
