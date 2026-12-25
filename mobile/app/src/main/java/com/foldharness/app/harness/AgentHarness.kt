package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.FreefallAccessibilityService
import com.foldharness.app.inference.EngineStreamEvent
import com.foldharness.app.inference.GenerationParams
import com.foldharness.app.inference.InferenceEngine
import com.foldharness.app.inference.InferenceMessage
import com.foldharness.app.overlay.COLOR_AMBER
import com.foldharness.app.overlay.COLOR_CYAN
import com.foldharness.app.overlay.COLOR_EMERALD
import com.foldharness.app.overlay.ConfirmBannerState
import com.foldharness.app.overlay.HudState
import com.foldharness.app.overlay.OverlayBus
import com.foldharness.app.tools.ApprovalMode
import com.foldharness.app.tools.ToolCategory
import com.foldharness.app.tools.ToolRegistry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

enum class ChatRole { USER, ASSISTANT, TOOL_EVENT, SYSTEM_NOTICE }

data class ChatDisplayItem(
    val id: String = UUID.randomUUID().toString(),
    val role: ChatRole,
    val text: String,
    val timestampMs: Long = System.currentTimeMillis(),
    val isStreaming: Boolean = false,
    val toolName: String? = null,
    val toolSuccess: Boolean? = null,
    val toolDurationMs: Long? = null
)

enum class TraceStatus {
    PENDING_APPROVAL,
    EXECUTING,
    SUCCEEDED,
    REJECTED,
    FAILED
}

data class ToolTraceEntry(
    val id: String = UUID.randomUUID().toString(),
    val stepNumber: Int,
    val toolName: String,
    val category: ToolCategory,
    val argumentsJson: String,
    val status: TraceStatus,
    val resultSummary: String = "",
    val outputJson: String = "",
    val durationMs: Long = 0L,
    val transactionId: Long? = null,
    val riskCategory: RiskCategory = RiskCategory.NONE,
    val riskReason: String = "",
    val timestampMs: Long = System.currentTimeMillis()
)

data class PendingToolApproval(
    val traceId: String,
    val stepNumber: Int,
    val toolName: String,
    val category: ToolCategory,
    val argumentsJson: String,
    val riskCategory: RiskCategory = RiskCategory.NONE,
    val riskReason: String = "",
    val plainAction: String = "",
    val confirmVerb: String = "Allow"
)

data class StepHistoryItem(
    val id: String = UUID.randomUUID().toString(),
    val label: String,
    val elapsedSec: Float,
    val ok: Boolean = true
)

data class ActionLogEntry(
    val id: String = UUID.randomUUID().toString(),
    val timeText: String,
    val kind: String, // user, steer, action, think, spec, say, done, warn, error, system
    val message: String
)

data class HarnessPerformanceMetrics(
    val totalActionsExecuted: Int = 0,
    val lastTurnTtfaMs: Long = 0L,
    val actionsPerMinute: Double = 0.0,
    val guardsTriggered: Int = 0,
    val activeTier: String = "NPU"
)

/**
 * 1:1 Android port of Freefall PC's `AgentController` (`src/freefall/agent/loop.py`):
 *  - Talk vs Work separation (`TalkRouter`): answers questions/small talk in words without clicking
 *  - Privacy-first live Web Lookup (`WebLookupEngine`): weather, news, live facts (sends only query words)
 *  - Guide Mode (`where do I...` / `how do I...`): points with overlay circle/tooltip and clicks NOTHING
 *  - Mid-task talk: stop, pause/hold, continue/resume, status checks, and spoken/typed approval answers
 *  - Pause-and-continue on physical screen touch (`Paused while you use the screen` + Continue)
 *  - Tier-0 Direct Fast-Path ([AndroidDirectExecutor]) + Semantic UIA row annotations
 *  - Consequence-based [SafetyClassifier] + stale-target verification (`approvedTargetUnchanged`)
 *  - Post-task screen verification ([CompletionVerifier]) — honest verified vs unconfirmed status
 */
class AgentHarness(
    private val engineProvider: () -> InferenceEngine,
    private val toolRegistry: ToolRegistry,
    private val harnessRulesProvider: () -> String,
    private val workspaceLabelProvider: () -> String,
    private val memory: FreefallMemory? = null,
    private val webLookupEnabledProvider: () -> Boolean = { true },
    private val homeLocationProvider: () -> String = { "" },
    private val userInstructionsProvider: () -> String = { "" },
    private val onWorkspaceMutated: () -> Unit = {},
    private val onSpeakReply: (String) -> Unit = {},
    private val onAutoSummonOverlay: () -> Unit = {},
    private val onTurnFinished: () -> Unit = {},
    initialApprovalMode: ApprovalMode = ApprovalMode.TURBO
) {
    constructor(
        engine: InferenceEngine,
        toolRegistry: ToolRegistry,
        harnessRulesProvider: () -> String,
        workspaceLabelProvider: () -> String,
        onWorkspaceMutated: () -> Unit = {},
        onSpeakReply: (String) -> Unit = {},
        onAutoSummonOverlay: () -> Unit = {},
        initialApprovalMode: ApprovalMode = ApprovalMode.TURBO
    ) : this(
        engineProvider = { engine },
        toolRegistry = toolRegistry,
        harnessRulesProvider = harnessRulesProvider,
        workspaceLabelProvider = workspaceLabelProvider,
        memory = null,
        webLookupEnabledProvider = { true },
        homeLocationProvider = { "" },
        userInstructionsProvider = { "" },
        onWorkspaceMutated = onWorkspaceMutated,
        onSpeakReply = onSpeakReply,
        onAutoSummonOverlay = onAutoSummonOverlay,
        onTurnFinished = {},
        initialApprovalMode = initialApprovalMode
    )

    private val conversationHistory = mutableListOf<InferenceMessage>()
    private val historyLock = Any()
    private val timeFormat = SimpleDateFormat("HH:mm:ss", Locale.US)
    private val nowFormat = SimpleDateFormat("EEE, MMM d, yyyy h:mm a", Locale.US)

    private val _chatItems = MutableStateFlow<List<ChatDisplayItem>>(emptyList())
    val chatItems: StateFlow<List<ChatDisplayItem>> = _chatItems.asStateFlow()

    private val _traceEntries = MutableStateFlow<List<ToolTraceEntry>>(emptyList())
    val traceEntries: StateFlow<List<ToolTraceEntry>> = _traceEntries.asStateFlow()

    private val _stepHistory = MutableStateFlow<List<StepHistoryItem>>(emptyList())
    val stepHistory: StateFlow<List<StepHistoryItem>> = _stepHistory.asStateFlow()

    private val _actionLog = MutableStateFlow<List<ActionLogEntry>>(emptyList())
    val actionLog: StateFlow<List<ActionLogEntry>> = _actionLog.asStateFlow()

    private val _pendingApproval = MutableStateFlow<PendingToolApproval?>(null)
    val pendingApproval: StateFlow<PendingToolApproval?> = _pendingApproval.asStateFlow()

    private val _isRunning = MutableStateFlow(false)
    val isRunning: StateFlow<Boolean> = _isRunning.asStateFlow()

    private val _isPaused = MutableStateFlow(false)
    val isPaused: StateFlow<Boolean> = _isPaused.asStateFlow()

    private val _pauseReason = MutableStateFlow("")
    val pauseReason: StateFlow<String> = _pauseReason.asStateFlow()

    private val _currentStep = MutableStateFlow(0)
    val currentStep: StateFlow<Int> = _currentStep.asStateFlow()

    private val _lastStatusLine = MutableStateFlow("")
    val lastStatusLine: StateFlow<String> = _lastStatusLine.asStateFlow()

    private val _lastReplyText = MutableStateFlow("")
    val lastReplyText: StateFlow<String> = _lastReplyText.asStateFlow()

    private val _askingQuestion = MutableStateFlow<String?>(null)
    val askingQuestion: StateFlow<String?> = _askingQuestion.asStateFlow()

    private val _speedPreset = MutableStateFlow(
        when (initialApprovalMode) {
            ApprovalMode.SAFE -> SpeedPreset.CAREFUL
            ApprovalMode.AUTO_WRITES -> SpeedPreset.FAST
            ApprovalMode.TURBO -> SpeedPreset.TURBO
        }
    )
    val speedPreset: StateFlow<SpeedPreset> = _speedPreset.asStateFlow()

    private val _plannerMode = MutableStateFlow(PlannerMode.AUTO)
    val plannerMode: StateFlow<PlannerMode> = _plannerMode.asStateFlow()

    private val _approvalMode = MutableStateFlow(initialApprovalMode)
    val approvalMode: StateFlow<ApprovalMode> = _approvalMode.asStateFlow()

    private val _autoApproveWorkspaceWrites = MutableStateFlow(initialApprovalMode != ApprovalMode.SAFE)
    val autoApproveWorkspaceWrites: StateFlow<Boolean> = _autoApproveWorkspaceWrites.asStateFlow()

    private val _performance = MutableStateFlow(HarnessPerformanceMetrics())
    val performance: StateFlow<HarnessPerformanceMetrics> = _performance.asStateFlow()

    private val recentActionTimestamps = mutableListOf<Long>()

    @Volatile
    private var pendingSteeringNote: String? = null

    @Volatile
    private var approvalDeferred: CompletableDeferred<Boolean>? = null

    @Volatile
    private var resumeDeferred: CompletableDeferred<Unit>? = null

    @Volatile
    private var cancelRequested = false

    @Volatile
    private var pendingAskGoalAndQuestion: Pair<String, String>? = null

    @Volatile
    private var lastSpokenReply: String = ""

    @Volatile
    private var lastSpokenAtMs: Long = 0L

    fun setSpeedPreset(preset: SpeedPreset) {
        _speedPreset.value = preset
        _approvalMode.value = preset.approvalMode
        _autoApproveWorkspaceWrites.value = preset.approvalMode != ApprovalMode.SAFE
        appendLog("system", "Action speed: ${preset.wireValue}")
    }

    fun cyclePlannerMode(): PlannerMode {
        val next = _plannerMode.value.next()
        _plannerMode.value = next
        appendLog("system", "Planner mode: ${next.wireValue}")
        return next
    }

    fun setPlannerEnabled(enabled: Boolean) {
        _plannerMode.value = if (enabled) PlannerMode.AUTO else PlannerMode.OFF
        appendLog("system", "Plan long tasks first: ${if (enabled) "on" else "off"}")
    }

    fun setApprovalMode(mode: ApprovalMode) {
        _approvalMode.value = mode
        _autoApproveWorkspaceWrites.value = mode != ApprovalMode.SAFE
        _speedPreset.value = when (mode) {
            ApprovalMode.SAFE -> SpeedPreset.CAREFUL
            ApprovalMode.AUTO_WRITES -> SpeedPreset.FAST
            ApprovalMode.TURBO -> SpeedPreset.TURBO
        }
    }

    fun setAutoApproveWorkspaceWrites(enabled: Boolean) {
        setApprovalMode(if (enabled) ApprovalMode.AUTO_WRITES else ApprovalMode.SAFE)
    }

    fun resolveApproval(approved: Boolean) {
        approvalDeferred?.complete(approved)
        approvalDeferred = null
        _pendingApproval.value = null
        OverlayBus.setConfirmBanner(null)
    }

    fun pauseRun(reason: String = "Paused while you use the screen") {
        if (!_isRunning.value || _isPaused.value) return
        _isPaused.value = true
        _pauseReason.value = reason
        _lastStatusLine.value = reason
        if (resumeDeferred == null || resumeDeferred?.isCompleted == true) {
            resumeDeferred = CompletableDeferred()
        }
        appendLog("warn", reason)
        OverlayBus.flashOverride(reason)
    }

    fun resumeRun() {
        if (!_isPaused.value) return
        _isPaused.value = false
        _pauseReason.value = ""
        _lastStatusLine.value = "Continuing…"
        resumeDeferred?.complete(Unit)
        resumeDeferred = null
        appendLog("system", "Continuing")
        OverlayBus.setHudState(HudState.ACTING, "Continuing…")
    }

    suspend fun stopRun() {
        cancelRequested = true
        pendingSteeringNote = null
        _isPaused.value = false
        _pauseReason.value = ""
        resumeDeferred?.complete(Unit)
        resumeDeferred = null
        resolveApproval(false)
        engineProvider().stopGeneration()
        _lastStatusLine.value = "Stopped"
        appendLog("warn", "Stopped")
        OverlayBus.setHudState(HudState.IDLE, "Stopped")
    }

    /**
     * Freefall PC parity: physical touch pauses smoothly ("Paused while you use the screen")
     * with a one-tap Continue button instead of hard-killing the user's task.
     */
    fun abortByPhysicalOverride() {
        if (!_isRunning.value) return
        pauseRun("Paused while you use the screen")
    }

    fun clearSession() {
        synchronized(historyLock) {
            conversationHistory.clear()
        }
        _chatItems.value = emptyList()
        _traceEntries.value = emptyList()
        _stepHistory.value = emptyList()
        _actionLog.value = emptyList()
        _pendingApproval.value = null
        _askingQuestion.value = null
        pendingAskGoalAndQuestion = null
        _lastStatusLine.value = ""
        _lastReplyText.value = ""
        _currentStep.value = 0
        OverlayBus.setConfirmBanner(null)
        OverlayBus.clearAnnotations()
    }

    fun appendLog(kind: String, message: String) {
        val entry = ActionLogEntry(
            timeText = synchronized(timeFormat) { timeFormat.format(Date()) },
            kind = kind.lowercase(Locale.US),
            message = message
        )
        _actionLog.update { (it + entry).takeLast(120) }
    }

    /**
     * 1:1 Freefall PC mid-task talk handler:
     * handles Stop, Hold/Pause, Resume/Continue, Status ("are you there?"),
     * spoken/typed approval answers ("yes"/"no"/"what will you send?"/"no, make it 5pm"),
     * and live task steering without killing the run!
     */
    suspend fun steerLive(note: String, fromVoice: Boolean = false): Boolean {
        val cleaned = note.trim()
        if (cleaned.isEmpty() || !_isRunning.value) return false
        if (fromVoice && (System.currentTimeMillis() - lastSpokenAtMs) < 4_000L && TalkRouter.isEcho(cleaned, lastSpokenReply)) return true

        // 1. Mid-approval talk
        val pending = _pendingApproval.value
        if (pending != null) {
            when (TalkRouter.approvalAnswer(cleaned)) {
                ApprovalReply.YES -> {
                    appendLog("user", cleaned)
                    resolveApproval(true)
                    return true
                }
                ApprovalReply.NO -> {
                    appendLog("user", cleaned)
                    resolveApproval(false)
                    return true
                }
                ApprovalReply.QUESTION -> {
                    val info = "${pending.riskReason}. Next action: ${pending.plainAction.ifBlank { pending.toolName }}. Say yes to proceed or cancel."
                    _lastReplyText.value = info
                    appendLog("say", info)
                    emitAssistantOnly(info)
                    speakAndTrack(info)
                    return true
                }
                ApprovalReply.CHANGE -> {
                    pendingSteeringNote = cleaned
                    appendLog("steer", cleaned)
                    resolveApproval(false)
                    return true
                }
            }
        }

        // 2. Instant Stop / Hold / Resume / Status
        if (TalkRouter.isStop(cleaned)) {
            stopRun()
            return true
        }
        if (TalkRouter.isHold(cleaned)) {
            pauseRun("Paused")
            return true
        }
        if (TalkRouter.isResume(cleaned)) {
            resumeRun()
            return true
        }
        if (TalkRouter.isStatusQuestion(cleaned)) {
            val statusMsg = when {
                _isPaused.value -> "I'm paused right now. Tap Continue or say continue when you're ready."
                _lastStatusLine.value.isNotBlank() -> "I'm on step ${_currentStep.value}: ${_lastStatusLine.value}."
                else -> "Yes, I'm working on it."
            }
            _lastReplyText.value = statusMsg
            appendLog("say", statusMsg)
            emitAssistantOnly(statusMsg)
            speakAndTrack(statusMsg)
            return true
        }

        // 3. Otherwise queue live steering (and resume if paused)
        pendingSteeringNote = cleaned
        if (_isPaused.value) resumeRun()
        appendLog("steer", cleaned)
        OverlayBus.showSubtitle("Steer: $cleaned", COLOR_CYAN, 2600L, tag = "YOU")
        return true
    }

    fun trimOldestNonSystemTurns(keepRecentTurns: Int = 4): Int {
        var removedCount = 0
        synchronized(historyLock) {
            val nonSystem = conversationHistory.filter { it.role != "system" }
            val maxToKeep = (keepRecentTurns * 2).coerceAtLeast(2)
            if (nonSystem.size > maxToKeep) {
                removedCount = nonSystem.size - maxToKeep
                val kept = nonSystem.takeLast(maxToKeep)
                conversationHistory.clear()
                conversationHistory.addAll(kept)
            }
        }
        if (removedCount > 0) {
            appendLog("warn", "Trimmed $removedCount old turns under memory pressure")
            _chatItems.update { items ->
                val trimmed = if (items.size > keepRecentTurns * 2) items.takeLast(keepRecentTurns * 2) else items
                trimmed + ChatDisplayItem(
                    role = ChatRole.SYSTEM_NOTICE,
                    text = "Memory pressure trim: pruned $removedCount oldest message(s) to keep local NPU weights resident."
                )
            }
        }
        return removedCount
    }

    suspend fun runUserTurn(userPrompt: String, fromVoice: Boolean = false) {
        val cleanedPrompt = userPrompt.trim()
        if (cleanedPrompt.isEmpty()) return
        if (fromVoice && TalkRouter.isUnfinished(cleanedPrompt)) return
        if (fromVoice && (System.currentTimeMillis() - lastSpokenAtMs) < 4_000L && TalkRouter.isEcho(cleanedPrompt, lastSpokenReply)) return

        // Mid-task talk or live steering if already running!
        if (_isRunning.value) {
            steerLive(cleanedPrompt)
            return
        }

        // Instant 0ms "clear the drawings"
        if (TalkRouter.isClearMarks(cleanedPrompt)) {
            OverlayBus.clearAnnotations()
            val msg = "Cleared the drawings."
            _lastReplyText.value = msg
            _lastStatusLine.value = msg
            _chatItems.update {
                it + ChatDisplayItem(role = ChatRole.USER, text = cleanedPrompt) +
                    ChatDisplayItem(role = ChatRole.ASSISTANT, text = msg)
            }
            appendLog("done", msg)
            speakAndTrack(msg)
            return
        }

        cancelRequested = false
        pendingSteeringNote = null
        _isPaused.value = false
        _pauseReason.value = ""
        _isRunning.value = true
        _currentStep.value = 0
        _stepHistory.value = emptyList()
        _lastStatusLine.value = ""
        val activeAsked = pendingAskGoalAndQuestion.also {
            pendingAskGoalAndQuestion = null
            _askingQuestion.value = null
        }
        val turnStartMs = System.currentTimeMillis()
        var recordedTtfa = false

        memory?.pushCommand(cleanedPrompt)
        appendLog("user", cleanedPrompt)
        OverlayBus.setHudState(HudState.THINKING, cleanedPrompt.take(56))

        _chatItems.update { it + ChatDisplayItem(role = ChatRole.USER, text = cleanedPrompt) }
        synchronized(historyLock) {
            conversationHistory.add(InferenceMessage("user", cleanedPrompt))
        }

        try {
            val freshSnap = FreefallAccessibilityService.current()?.captureUiSnapshot()
                ?: FreefallAccessibilityService.lastSnapshot.value

            // 1. Freefall PC Guide Mode ("where do I..." / "how do I...") — NEVER clicks anything!
            val isGuideMode = activeAsked == null && TalkRouter.isGuideQuestion(cleanedPrompt)
            if (isGuideMode && freshSnap != null) {
                val instantTarget = TalkRouter.namedControl(cleanedPrompt, freshSnap.elements)
                if (instantTarget != null) {
                    onAutoSummonOverlay()
                    OverlayBus.addAnnotation("circle", instantTarget.bounds, instantTarget.label, null)
                    val msg = "It's right here — \"${instantTarget.label}\"."
                    recordStepItem("Pointed to \"${instantTarget.label}\"", turnStartMs, true)
                    finishWithReply(msg)
                    return
                }
            }

            val hasPriorReply = _lastReplyText.value.isNotBlank()
            val isPureTalk = activeAsked == null && !isGuideMode && TalkRouter.isPureTalk(cleanedPrompt, hasPriorReply)
            val isVague = activeAsked == null && !isGuideMode && !isPureTalk && TalkRouter.isVague(cleanedPrompt) && !hasPriorReply

            // 2. Tier-0 Freefall Direct Fast-Path (<80 ms) — skipped on pure questions & guide mode!
            if (!isPureTalk && !isGuideMode && activeAsked == null) {
                val directPlan = AndroidDirectExecutor.resolve(
                    prompt = cleanedPrompt,
                    lastFoundMatches = toolRegistry.lastFoundMatches,
                    liveSnapshot = freshSnap
                )
                if (directPlan != null) {
                    _currentStep.value = 1
                    _performance.update { it.copy(activeTier = "OS") }
                    val parsed = ParsedToolCall(
                        name = directPlan.toolName,
                        arguments = directPlan.arguments,
                        rawJson = directPlan.arguments.toString(),
                        preambleText = ""
                    )
                    val outcome = executeGatedToolCall(
                        parsedCall = parsed,
                        step = 1,
                        turnStartMs = turnStartMs,
                        recordedTtfa = false,
                        beforeSnap = freshSnap
                    )
                    val reply = if (outcome.rejected) {
                        "Cancelled."
                    } else {
                        directPlan.spokenReplyTemplate(outcome.summary, outcome.success)
                    }
                    finishWithReply(reply, ok = outcome.success)
                    return
                }
            }

            // 3. Optional 1-Shot Adaptive Planner (skipped for pure talk & guide mode)
            val planSteps = if (!isPureTalk && !isGuideMode) {
                FreefallPlanner.buildPlan(
                    goal = cleanedPrompt,
                    mode = _plannerMode.value,
                    activeApp = freshSnap?.packageName.orEmpty(),
                    engine = engineProvider()
                )
            } else emptyList()
            if (planSteps.isNotEmpty()) {
                appendLog("think", "Plan: ${planSteps.joinToString(" → ")}")
            }

            var step = 1
            val preset = _speedPreset.value
            val maxSteps = if (isPureTalk) 3 else preset.maxSteps
            val recentStepActions = mutableListOf<String>()
            val actionRecords = mutableListOf<ActionRecord>()
            val avoidKeys = mutableMapOf<Pair<String, String>, String>()
            val recentActionSigs = mutableListOf<String>()
            var prevTapCheck: Triple<Pair<String, String>, Pair<String, Set<String>>, Set<String>>? = null
            var lastActionSummary = ""
            var verifyRetries = 0
            var claimRetries = 0

            while (step <= maxSteps && !cancelRequested) {
                awaitIfPaused()
                if (cancelRequested) break

                _currentStep.value = step
                val tier = if (isPureTalk) "CHAT" else if (FreefallAccessibilityService.isConnected.value) "UIA" else "NPU"
                _performance.update { it.copy(activeTier = tier) }
                OverlayBus.setHudState(HudState.THINKING, if (isPureTalk) "Thinking…" else "Step $step")

                val stepSnap = if (step == 1) {
                    freshSnap
                } else {
                    FreefallAccessibilityService.current()?.captureUiSnapshot()
                        ?: FreefallAccessibilityService.lastSnapshot.value
                }

                // Zero-effect click self-healing (Freefall PC loop.py)
                val pendingCheck = prevTapCheck
                prevTapCheck = null
                if (pendingCheck != null && stepSnap != null) {
                    val (clickedKey, prevPkgAndNames, prevTexts) = pendingCheck
                    val unchanged = stepSnap.packageName == prevPkgAndNames.first &&
                        stepSnap.interactiveSignatureSet() == prevPkgAndNames.second &&
                        stepSnap.visibleTextSet() == prevTexts
                    if (unchanged) {
                        avoidKeys[clickedKey] = "NO EFFECT — DO NOT CLICK AGAIN"
                        recentStepActions.add(
                            "WARNING: Previous tap on '${clickedKey.second}' had NO UI effect. Dismiss any dialog, scroll, or pick another target."
                        )
                        appendLog("warn", "No change after tapping '${clickedKey.second}'")
                    } else {
                        avoidKeys.entries.removeAll { it.value.contains("NO EFFECT") }
                    }
                }

                val steerNow = pendingSteeringNote.also { pendingSteeringNote = null }
                val promptMessages = buildPromptMessages(
                    goal = cleanedPrompt,
                    stepNum = step,
                    planSteps = planSteps,
                    steeringNote = steerNow,
                    recentActions = recentStepActions,
                    liveSnap = stepSnap,
                    avoidKeys = avoidKeys,
                    isQuestion = isPureTalk,
                    isGuide = isGuideMode,
                    isVague = isVague,
                    asked = activeAsked
                )
                val assistantBubbleId = UUID.randomUUID().toString()
                _chatItems.update {
                    it + ChatDisplayItem(
                        id = assistantBubbleId,
                        role = ChatRole.ASSISTANT,
                        text = "",
                        isStreaming = true
                    )
                }

                val rawBuffer = StringBuilder()
                var streamError: String? = null

                engineProvider().generateStream(
                    messages = promptMessages,
                    params = GenerationParams(
                        maxTokens = 384,
                        temperature = if (isPureTalk) 0.25f else 0.10f,
                        topP = 0.9f,
                        topK = 40,
                        stopWords = emptyList(),
                        enableThinking = false
                    )
                ).collect { event ->
                    when (event) {
                        is EngineStreamEvent.Token -> {
                            rawBuffer.append(event.text)
                            val display = ToolCallParser.stripToolTagForDisplay(rawBuffer.toString())
                            updateBubble(assistantBubbleId, display, streaming = true)
                        }
                        is EngineStreamEvent.Error -> streamError = event.message
                        is EngineStreamEvent.Completed -> Unit
                    }
                }

                if (streamError != null) {
                    updateBubble(assistantBubbleId, "Engine error: $streamError", streaming = false)
                    _lastStatusLine.value = "Engine error: $streamError"
                    appendLog("error", streamError)
                    OverlayBus.showSubtitle("Engine error: $streamError", COLOR_AMBER, tag = "WARN")
                    break
                }

                val rawText = rawBuffer.toString().trim()
                val parsedCalls = ToolCallParser.parseAll(rawText)
                    .map { normalizeSmallModelCall(it) }

                // Plain text reply (no JSON ops emitted)
                if (parsedCalls.isEmpty()) {
                    val finalText = rawText.ifBlank { "(No response)" }
                    if (!isPureTalk && actionRecords.isEmpty() && TalkRouter.claimsAction(finalText) && claimRetries < 1) {
                        claimRetries++
                        _chatItems.update { list -> list.filterNot { it.id == assistantBubbleId } }
                        recentStepActions.add("WARNING: Do NOT claim you did an action without actually emitting the tool op! Emit the real action now.")
                        step++
                        continue
                    }
                    updateBubble(assistantBubbleId, finalText, streaming = false)
                    recordAssistantAndFinish(finalText)
                    break
                }

                val firstPreamble = parsedCalls.first().preambleText
                if (firstPreamble.isNotBlank()) {
                    updateBubble(assistantBubbleId, firstPreamble, streaming = false)
                } else {
                    _chatItems.update { list -> list.filterNot { it.id == assistantBubbleId } }
                }

                val normalizedToolTurn = buildString {
                    if (firstPreamble.isNotBlank()) appendLine(firstPreamble)
                    parsedCalls.forEach { call ->
                        append(ToolCallParser.OPEN_TAG)
                        append(call.rawJson)
                        append(ToolCallParser.CLOSE_TAG)
                    }
                }
                synchronized(historyLock) {
                    conversationHistory.add(InferenceMessage("assistant", normalizedToolTurn))
                }

                val observations = mutableListOf<String>()
                var hitDoneOp = false
                var hitTerminalReply: String? = null
                var hitAskQuestion: String? = null
                var doneSummaryOverride = ""
                var performedCrossAppAction = false

                for (parsedCall in parsedCalls.take(4)) {
                    awaitIfPaused()
                    if (cancelRequested) break
                    val opLow = parsedCall.name.lowercase(Locale.US)

                    if (opLow == "done") {
                        doneSummaryOverride = (parsedCall.arguments["summary"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        hitDoneOp = true
                        break
                    }
                    if (opLow == "think") {
                        val thought = (parsedCall.arguments["thought"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        if (thought.isNotBlank()) appendLog("think", thought)
                        continue
                    }
                    if (opLow == "reply") {
                        val txt = (parsedCall.arguments["text"] as? JsonPrimitive)?.contentOrNull.orEmpty().trim()
                        if (txt.isNotBlank()) {
                            if (!isPureTalk && !isGuideMode && actionRecords.isEmpty() && TalkRouter.claimsAction(txt) && claimRetries < 1) {
                                claimRetries++
                                recentStepActions.add("WARNING: You claimed an action was done without running any op. Run the real op first.")
                                break
                            }
                            if (webLookupEnabledProvider() && TalkRouter.offersToSearch(txt) && step == 1) {
                                recentStepActions.add("WARNING: Do not offer to search — emit {\"op\":\"lookup\",\"query\":\"...\"} now to get the real answer.")
                                break
                            }
                            hitTerminalReply = txt
                            break
                        }
                        continue
                    }
                    if (opLow == "ask") {
                        val q = (parsedCall.arguments["question"] as? JsonPrimitive)?.contentOrNull.orEmpty().trim()
                        if (q.isNotBlank()) {
                            hitAskQuestion = q
                            break
                        }
                        continue
                    }
                    if (opLow == "remember") {
                        val k = (parsedCall.arguments["key"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        val v = (parsedCall.arguments["value"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        if (k.isNotBlank() && v.isNotBlank()) {
                            memory?.remember(k, v)
                            recentStepActions.add("Remembered: $k = $v")
                            recordStepItem("Remembered $k", turnStartMs, true)
                            appendLog("action", "Remembered $k: $v")
                        }
                        continue
                    }
                    if (opLow == "lookup") {
                        val q = (parsedCall.arguments["query"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        if (!webLookupEnabledProvider()) {
                            recentStepActions.add("Web lookup is turned off in Settings. Tell the user briefly.")
                            continue
                        }
                        _lastStatusLine.value = "Looking up \"$q\"…"
                        OverlayBus.setHudState(HudState.THINKING, "Looking up \"$q\"…")
                        val lookupStart = System.currentTimeMillis()
                        val res = WebLookupEngine.lookUp(q, homeLocationProvider())
                        recordStepItem("Looked up \"$q\"", turnStartMs, res.ok)
                        if (res.ask.isNotBlank()) {
                            hitAskQuestion = res.ask
                            break
                        }
                        val srcNote = if (res.source.isNotBlank()) " (source: ${res.source})" else ""
                        recentStepActions.add("WEB_LOOKUP$srcNote (${System.currentTimeMillis() - lookupStart}ms):\n${res.text}")
                        appendLog(if (res.ok) "action" else "warn", "Web lookup '$q'${srcNote}")
                        break
                    }

                    // Pure question mode: clicking/typing/launching is OFF!
                    if (isPureTalk) {
                        recentStepActions.add("Blocked '$opLow': user asked a question — emit {\"op\":\"reply\",\"text\":\"...\"} (or lookup) without touching the screen.")
                        break
                    }
                    // Guide mode: ONLY annotate, scroll, reply, done allowed — NEVER click or type!
                    if (isGuideMode && opLow !in setOf("annotate_screen", "annotate", "scroll_screen", "inspect_screen", "wait")) {
                        recentStepActions.add("GUIDE MODE: Do NOT click or type! Emit annotate on the control and reply.")
                        break
                    }

                    // Verbatim GOAL paste guard
                    if (opLow == "type_id") {
                        val typedTxt = (parsedCall.arguments["text"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                        if (typedTxt.length >= 48 && typedTxt.equals(cleanedPrompt, ignoreCase = true)) {
                            recentStepActions.add("WARNING: Do NOT paste the full GOAL sentence into an input box! Extract ONLY the short value to type.")
                            appendLog("warn", "Blocked verbatim GOAL paste")
                            break
                        }
                    }

                    // Duplicate-loop guard
                    val sig = "$opLow:${parsedCall.arguments}@${stepSnap?.packageName.orEmpty()}"
                    if (recentActionSigs.takeLast(2).count { it == sig } >= 2) {
                        recentStepActions.add("SKIPPED duplicate action ${parsedCall.name} — try a different target, scroll, or emit done.")
                        appendLog("warn", "Blocked duplicate loop: ${parsedCall.name}")
                        break
                    }
                    recentActionSigs.add(sig)

                    val targetBefore = when (opLow) {
                        "tap_id", "type_id" -> parsedCall.arguments["id"]?.toString()?.toIntOrNull()?.let { stepSnap?.getById(it) }
                        "tap_text" -> (parsedCall.arguments["text"] as? JsonPrimitive)?.contentOrNull?.let { stepSnap?.findByLabel(it) }
                        else -> null
                    }
                    val textsBefore = stepSnap?.visibleTextSet().orEmpty()

                    val outcome = executeGatedToolCall(
                        parsedCall = parsedCall,
                        step = step,
                        turnStartMs = turnStartMs,
                        recordedTtfa = recordedTtfa,
                        beforeSnap = stepSnap
                    )
                    if (!recordedTtfa && !outcome.rejected) recordedTtfa = true
                    observations.add(outcome.observationXml)
                    lastActionSummary = outcome.summary
                    recentStepActions.add(
                        "Step $step: ${parsedCall.name} -> ${if (outcome.success) "OK" else "ERR"}: ${outcome.summary}"
                    )
                    actionRecords.add(
                        ActionRecord(
                            op = opLow,
                            ok = outcome.success,
                            note = outcome.summary,
                            role = targetBefore?.role.orEmpty(),
                            name = targetBefore?.label.orEmpty(),
                            text = (parsedCall.arguments["text"] as? JsonPrimitive)?.contentOrNull
                                ?: (parsedCall.arguments["app_name"] as? JsonPrimitive)?.contentOrNull
                                ?: (parsedCall.arguments["section"] as? JsonPrimitive)?.contentOrNull
                                ?: "",
                            submits = (parsedCall.arguments["enter"] as? JsonPrimitive)?.contentOrNull?.toBooleanStrictOrNull() == true,
                            isPassword = targetBefore?.isPassword == true,
                            checkedBefore = targetBefore?.checked,
                            textsBefore = textsBefore
                        )
                    )

                    if (opLow in CROSS_APP_TOOLS && outcome.success) {
                        performedCrossAppAction = true
                    }

                    if (outcome.success && stepSnap != null && opLow in setOf("tap_id", "tap_text") && targetBefore != null) {
                        prevTapCheck = Triple(
                            targetBefore.role to targetBefore.label.lowercase(Locale.US),
                            stepSnap.packageName to stepSnap.interactiveSignatureSet(),
                            textsBefore
                        )
                    }

                    if (outcome.rejected || !outcome.success) break
                    if (opLow in NAV_BATCH_STOP_TOOLS) break
                }

                if (hitAskQuestion != null) {
                    pendingAskGoalAndQuestion = cleanedPrompt to hitAskQuestion
                    _askingQuestion.value = hitAskQuestion
                    finishWithReply(hitAskQuestion)
                    break
                }

                if (hitTerminalReply != null) {
                    finishWithReply(hitTerminalReply)
                    break
                }

                if (hitDoneOp) {
                    // 1:1 Freefall PC post-task verification (verify.py)
                    val postSnap = FreefallAccessibilityService.current()?.captureUiSnapshot()
                        ?: FreefallAccessibilityService.lastSnapshot.value
                    val verdict = CompletionVerifier.verify(cleanedPrompt, actionRecords, postSnap)
                    if (verdict.status == VerificationStatus.CONTRADICTED && verifyRetries < 1 && step < maxSteps) {
                        verifyRetries++
                        recentStepActions.add("VERIFICATION FAILED: ${verdict.problem}. Fix this before emitting done.")
                        appendLog("warn", "Verification contradicted: ${verdict.problem}")
                        step++
                        continue
                    }

                    val summary = when (verdict.status) {
                        VerificationStatus.CONFIRMED -> doneSummaryOverride
                            .ifBlank { firstPreamble }
                            .ifBlank { verdict.evidence.firstOrNull().orEmpty() }
                            .ifBlank { lastActionSummary.ifBlank { "Done." } }
                        VerificationStatus.UNCONFIRMED -> doneSummaryOverride
                            .ifBlank { firstPreamble }
                            .ifBlank {
                                if (actionRecords.isNotEmpty()) "Finished, but nothing on screen confirms it"
                                else "Done."
                            }
                        VerificationStatus.CONTRADICTED -> verdict.problem.ifBlank { "Could not confirm the task completed." }
                    }
                    if (firstPreamble.isBlank()) {
                        _chatItems.update { it + ChatDisplayItem(role = ChatRole.ASSISTANT, text = summary) }
                    }
                    recordAssistantAndFinish(summary, ok = verdict.status != VerificationStatus.CONTRADICTED)
                    break
                }

                if (observations.isNotEmpty()) {
                    synchronized(historyLock) {
                        conversationHistory.add(InferenceMessage("user", observations.joinToString("\n")))
                    }
                }

                if (performedCrossAppAction && !cancelRequested) {
                    delay(preset.settleDelayMs)
                }

                step++
            }

            if (_currentStep.value >= maxSteps && !cancelRequested && _lastReplyText.value.isBlank()) {
                appendLog("warn", "Reached max step limit ($maxSteps)")
                _chatItems.update {
                    it + ChatDisplayItem(
                        role = ChatRole.SYSTEM_NOTICE,
                        text = "Reached max step limit ($maxSteps steps) for this turn."
                    )
                }
            }
        } finally {
            _pendingApproval.value = null
            approvalDeferred = null
            _isPaused.value = false
            _pauseReason.value = ""
            resumeDeferred = null
            _isRunning.value = false
            OverlayBus.setConfirmBanner(null)
            if (OverlayBus.state.value.hudState != HudState.PAUSED) {
                OverlayBus.setHudState(HudState.IDLE, _lastStatusLine.value.ifBlank { "Ask Freefall" })
            }
            onTurnFinished()
        }
    }

    private suspend fun awaitIfPaused() {
        while (_isPaused.value && !cancelRequested) {
            val gate = resumeDeferred ?: CompletableDeferred<Unit>().also { resumeDeferred = it }
            gate.await()
        }
    }

    private fun emitAssistantOnly(text: String) {
        _chatItems.update { it + ChatDisplayItem(role = ChatRole.ASSISTANT, text = text, isStreaming = false) }
        OverlayBus.showSubtitle(text, COLOR_CYAN, 3600L, tag = "FREEFALL")
    }

    private fun finishWithReply(reply: String, ok: Boolean = true) {
        _chatItems.update { it + ChatDisplayItem(role = ChatRole.ASSISTANT, text = reply, isStreaming = false) }
        recordAssistantAndFinish(reply, ok)
    }

    private fun recordAssistantAndFinish(reply: String, ok: Boolean = true) {
        synchronized(historyLock) {
            conversationHistory.add(InferenceMessage("assistant", reply))
        }
        _lastReplyText.value = reply
        _lastStatusLine.value = reply
        appendLog(if (ok) "done" else "warn", reply)
        OverlayBus.setHudState(HudState.IDLE, reply.take(72))
        OverlayBus.showSubtitle(reply, if (ok) COLOR_CYAN else COLOR_AMBER, 3800L, tag = "FREEFALL")
        speakAndTrack(reply)
    }

    private fun speakAndTrack(text: String) {
        lastSpokenReply = text
        lastSpokenAtMs = System.currentTimeMillis()
        onSpeakReply(text)
    }

    private fun recordStepItem(rawLabel: String, turnStartMs: Long, ok: Boolean) {
        val elapsedSec = ((System.currentTimeMillis() - turnStartMs).coerceAtLeast(100L) / 1000f)
        val clean = TalkRouter.plainStep(rawLabel).take(72)
        _lastStatusLine.value = clean
        _stepHistory.update { (it + StepHistoryItem(label = clean, elapsedSec = elapsedSec, ok = ok)).takeLast(20) }
    }

    private data class GatedExecutionOutcome(
        val success: Boolean,
        val rejected: Boolean,
        val summary: String,
        val observationXml: String
    )

    private suspend fun executeGatedToolCall(
        parsedCall: ParsedToolCall,
        step: Int,
        turnStartMs: Long,
        recordedTtfa: Boolean,
        beforeSnap: AndroidUiSnapshot? = null
    ): GatedExecutionOutcome {
        val descriptor = toolRegistry.descriptorFor(parsedCall.name)
        val category = descriptor?.category ?: ToolCategory.DESTRUCTIVE_MUTATION
        val snapNow = beforeSnap ?: FreefallAccessibilityService.lastSnapshot.value

        val risk = SafetyClassifier.assess(
            toolName = parsedCall.name,
            args = parsedCall.arguments,
            uiSnapshot = snapNow
        )

        val policyNeedsApproval = toolRegistry.requiresApproval(
            toolName = parsedCall.name,
            mode = _approvalMode.value
        )
        val needsApproval = policyNeedsApproval || risk.requiresConfirm

        if (risk.requiresConfirm) {
            _performance.update { it.copy(guardsTriggered = it.guardsTriggered + 1) }
        }

        val traceId = UUID.randomUUID().toString()
        val initialTrace = ToolTraceEntry(
            id = traceId,
            stepNumber = step,
            toolName = parsedCall.name,
            category = category,
            argumentsJson = parsedCall.rawJson,
            status = if (needsApproval) TraceStatus.PENDING_APPROVAL else TraceStatus.EXECUTING,
            riskCategory = risk.category,
            riskReason = risk.reason
        )
        _traceEntries.update { listOf(initialTrace) + it }

        val approved = if (needsApproval) {
            val deferred = CompletableDeferred<Boolean>()
            approvalDeferred = deferred
            val tag = risk.category.bannerTag.ifBlank { "APPROVAL" }
            val reason = risk.reason.ifBlank { "Confirm ${TalkRouter.plainStep(parsedCall.name)}" }
            val plainAct = risk.plainAction.ifBlank { TalkRouter.plainStep("${parsedCall.name} ${parsedCall.arguments}") }
            val verb = risk.category.confirmVerb
            appendLog("warn", "[$tag] $reason")
            _pendingApproval.value = PendingToolApproval(
                traceId = traceId,
                stepNumber = step,
                toolName = parsedCall.name,
                category = category,
                argumentsJson = parsedCall.rawJson,
                riskCategory = risk.category,
                riskReason = reason,
                plainAction = plainAct,
                confirmVerb = verb
            )
            OverlayBus.setConfirmBanner(
                ConfirmBannerState(
                    tag = tag,
                    toolName = parsedCall.name,
                    summary = reason,
                    targetRect = risk.targetRect,
                    plainAction = plainAct,
                    confirmVerb = verb
                )
            )
            deferred.await()
        } else {
            true
        }

        if (!approved) {
            updateTrace(traceId) {
                it.copy(
                    status = TraceStatus.REJECTED,
                    resultSummary = "Cancelled",
                    outputJson = """{"status":"rejected_by_user"}"""
                )
            }
            appendLog("warn", "Cancelled ${parsedCall.name}")
            _chatItems.update {
                it + ChatDisplayItem(
                    role = ChatRole.TOOL_EVENT,
                    text = "Cancelled",
                    toolName = parsedCall.name,
                    toolSuccess = false
                )
            }
            return GatedExecutionOutcome(
                success = false,
                rejected = true,
                summary = "Cancelled",
                observationXml = "<tool_result name=\"${parsedCall.name}\">{\"status\":\"rejected_by_user\",\"message\":\"User declined this action.\"}</tool_result>"
            )
        }

        // Stale-target guard: re-verify the screen didn't shift while waiting for user approval!
        if (needsApproval && risk.requiresConfirm && snapNow != null) {
            val afterSnap = FreefallAccessibilityService.current()?.captureUiSnapshot()
            if (afterSnap != null && !SafetyClassifier.approvedTargetUnchanged(snapNow, afterSnap, parsedCall.name, parsedCall.arguments, risk.category)) {
                val msg = "The screen changed while waiting — cancelled for safety."
                appendLog("warn", msg)
                updateTrace(traceId) { it.copy(status = TraceStatus.REJECTED, resultSummary = msg) }
                return GatedExecutionOutcome(
                    success = false,
                    rejected = true,
                    summary = msg,
                    observationXml = "<tool_result name=\"${parsedCall.name}\">{\"status\":\"screen_changed\",\"message\":\"$msg\"}</tool_result>"
                )
            }
        }

        if (parsedCall.name.lowercase() in CROSS_APP_TOOLS) {
            onAutoSummonOverlay()
        }

        val plainStepPreview = risk.plainAction.ifBlank { TalkRouter.plainStep(parsedCall.name) }
        _lastStatusLine.value = plainStepPreview
        OverlayBus.setHudState(HudState.ACTING, plainStepPreview)
        updateTrace(traceId) { it.copy(status = TraceStatus.EXECUTING) }
        val startMs = System.currentTimeMillis()
        if (!recordedTtfa) {
            _performance.update { it.copy(lastTurnTtfaMs = (startMs - turnStartMs).coerceAtLeast(1L)) }
        }

        val execResult = toolRegistry.execute(parsedCall.name, parsedCall.arguments)
        val elapsedMs = System.currentTimeMillis() - startMs
        recordActionMetric()
        recordStepItem(execResult.humanSummary, turnStartMs, execResult.success)

        appendLog(if (execResult.success) "action" else "error", "${TalkRouter.plainStep(execResult.humanSummary)} (${elapsedMs}ms)")

        updateTrace(traceId) {
            it.copy(
                status = if (execResult.success) TraceStatus.SUCCEEDED else TraceStatus.FAILED,
                resultSummary = TalkRouter.plainStep(execResult.humanSummary),
                outputJson = execResult.outputJson,
                durationMs = elapsedMs,
                transactionId = execResult.transactionId
            )
        }

        _chatItems.update {
            it + ChatDisplayItem(
                role = ChatRole.TOOL_EVENT,
                text = TalkRouter.plainStep(execResult.humanSummary),
                toolName = parsedCall.name,
                toolSuccess = execResult.success,
                toolDurationMs = elapsedMs
            )
        }

        if (execResult.success && category != ToolCategory.READ_ONLY) {
            onWorkspaceMutated()
        }

        return GatedExecutionOutcome(
            success = execResult.success,
            rejected = false,
            summary = TalkRouter.plainStep(execResult.humanSummary),
            observationXml = "<tool_result name=\"${parsedCall.name}\">${execResult.outputJson}</tool_result>"
        )
    }

    private fun recordActionMetric() {
        val now = System.currentTimeMillis()
        recentActionTimestamps.add(now)
        val cutoff = now - 60_000L
        recentActionTimestamps.removeAll { it < cutoff }
        val apm = recentActionTimestamps.size.toDouble()
        _performance.update {
            it.copy(
                totalActionsExecuted = it.totalActionsExecuted + 1,
                actionsPerMinute = apm
            )
        }
    }

    private fun buildPromptMessages(
        goal: String,
        stepNum: Int,
        planSteps: List<String>,
        steeringNote: String?,
        recentActions: List<String>,
        liveSnap: AndroidUiSnapshot?,
        avoidKeys: Map<Pair<String, String>, String>,
        isQuestion: Boolean = false,
        isGuide: Boolean = false,
        isVague: Boolean = false,
        asked: Pair<String, String>? = null
    ): List<InferenceMessage> {
        val userStanding = userInstructionsProvider().trim()
        val systemPrompt = buildString {
            appendLine(harnessRulesProvider().trim())
            if (userStanding.isNotBlank()) {
                appendLine()
                appendLine("USER_INSTRUCTIONS:")
                appendLine(userStanding)
            }
            appendLine()
            appendLine(toolRegistry.buildPromptToolSpec().trim())
        }

        val stepMessage = buildString {
            appendLine("GOAL: $goal")
            appendLine("STEP: $stepNum")
            appendLine("NOW: ${synchronized(nowFormat) { nowFormat.format(Date()) }}")
            appendLine("STORAGE: ${workspaceLabelProvider()}")
            val notes = memory?.relevantNotes(goal).orEmpty()
            if (notes.isNotEmpty()) {
                appendLine("USER_MEMORY:")
                notes.forEach { appendLine("  - $it") }
            }
            if (planSteps.isNotEmpty()) {
                appendLine("PLAN_CHECKLIST:")
                planSteps.forEachIndexed { idx, s -> appendLine("  ${idx + 1}. $s") }
            }
            if (!steeringNote.isNullOrBlank()) {
                appendLine("USER_LIVE_STEERING (HIGHEST PRIORITY): $steeringNote")
            }
            val recentFound = toolRegistry.lastFoundMatches.take(4)
            if (recentFound.isNotEmpty()) {
                appendLine("LAST_FOUND_PHONE_PATHS:")
                recentFound.forEach { m ->
                    appendLine("  - [${if (m.isDirectory) "folder" else "file"}] /${m.relativePath} (${m.absolutePath})")
                }
            }
            if (recentActions.isNotEmpty()) {
                appendLine("RECENT_ACTIONS:")
                recentActions.takeLast(8).forEach { appendLine("  - $it") }
            }
            val priorChat = synchronized(historyLock) {
                conversationHistory
                    .dropLast(1)
                    .filterNot { it.content.startsWith("<tool_result") || it.content.startsWith("<tool_call>") }
                    .takeLast(4)
            }
            if (priorChat.isNotEmpty()) {
                appendLine("CONVERSATION (oldest first):")
                priorChat.forEach { msg ->
                    appendLine("  - ${msg.role}: ${msg.content.replace("\n", " ").take(140)}")
                }
            }

            if (isQuestion && !isGuide) {
                appendLine(
                    "QUESTION: GOAL is a question, so answer it in words with one {\"op\":\"reply\",\"text\":\"...\"}. " +
                        "Tapping and typing are OFF. Use what you know, NOW for date/time, CONVERSATION for earlier turns, " +
                        "VISIBLE_TEXT/ELEMENTS if about the screen, or {\"op\":\"lookup\",\"query\":\"...\"} for live facts."
                )
            }
            if (isVague) {
                appendLine("UNCLEAR: GOAL does not say which item. Unless exactly one thing fits, emit one {\"op\":\"ask\",\"question\":\"...\"} naming the choices.")
            }
            if (isGuide) {
                appendLine(
                    "GUIDE MODE: The user wants to be shown, not have it done. Do NOT tap or type anything. " +
                        "Emit {\"op\":\"annotate\",\"id\":N,\"shape\":\"circle\",\"text\":\"short label\"} on the exact control, " +
                        "then {\"op\":\"reply\",\"text\":\"1-2 short sentences\"}."
                )
            }
            if (asked != null) {
                appendLine(
                    "YOU ASKED THE USER: \"${asked.second}\" before doing \"${asked.first}\". " +
                        "The user answered: \"$goal\". Proceed with \"${asked.first}\" using that answer without asking again."
                )
            }

            val lowGoal = goal.lowercase(Locale.US)
            val isPureFileOrAlarmTask = !isQuestion && !isGuide && Regex(
                """\b(create\s+a?\s*folder|move\s+.+\s+into|copy\s+.+\s+to|rename\s+|delete\s+(?:the\s+)?file|read\s+.+\.(txt|md|json|csv)|write\s+a?\s*file|set\s+(?:an?\s+)?alarm|wake\s+me\s+up|find\s+.+\s+folder|look\s+for\s+.+\s+folder)\b"""
            ).containsMatchIn(lowGoal) && !Regex("""\b(tap|click|press|scroll|swipe|screen|button|app)\b""").containsMatchIn(lowGoal)

            if (FreefallAccessibilityService.isConnected.value && liveSnap != null && !isPureFileOrAlarmTask) {
                appendLine()
                appendLine(liveSnap.toCompactPromptText(maxElements = 55, avoidKeys = avoidKeys).trim())
            } else if (!isPureFileOrAlarmTask && !isQuestion) {
                appendLine("CROSS_APP_UIA: STANDBY (use open_app, open_settings, open_url, find_on_phone, open_folder, set_alarm, or workspace file tools)")
            }

            if (!isQuestion && !isGuide) {
                if (Regex("""\b(folder|roms?|downloads?|pdfs?|photos?|files?)\b""").containsMatchIn(lowGoal) &&
                    Regex("""\b(find|look\s+for|locate|search|where)\b""").containsMatchIn(lowGoal)
                ) {
                    appendLine("""TIP: Search phone storage directly with {"op":"find_on_phone","query":"<name>","folders_only":true} — do NOT type into an unrelated app search bar.""")
                }
                if (Regex("""\b(alarm|wake\s+me)\b""").containsMatchIn(lowGoal)) {
                    appendLine("""TIP: Set alarms directly with {"op":"set_alarm","hour":0..23,"minute":0..59,"message":"..."} — do NOT call open_settings.""")
                }
                if (Regex("""\b(create\s+a?\s*folder|move\s+.+\s+into|rename|organize|write\s+a?\s*file|read\s+.+\.(txt|md|json))\b""").containsMatchIn(lowGoal)) {
                    appendLine("""TIP: Use workspace file ops (create_folder, move_file, copy_file, rename_file, read_file, write_file) directly — do NOT call open_settings.""")
                }
                if (lowGoal.contains("youtube") && Regex("""\b(play|watch|search|video|latest|newest)\b""").containsMatchIn(lowGoal)) {
                    appendLine("""TIP: Fastest YouTube path: {"op":"open_url","url":"https://www.youtube.com/results?search_query=<topic>"} then tap_id the matching video.""")
                }
                if (liveSnap != null && !isPureFileOrAlarmTask) {
                    val modalBtn = liveSnap.elements.firstOrNull { el ->
                        el.role in setOf("btn", "item") &&
                            Regex("""\b(accept|allow|agree|got\s+it|dismiss|close|skip|continue|not\s+now|no\s+thanks)\b""", RegexOption.IGNORE_CASE)
                                .containsMatchIn(el.label)
                    }
                    if (modalBtn != null && avoidKeys.isNotEmpty()) {
                        appendLine("""TIP: A popup/dialog is blocking the screen. Tap #${modalBtn.id} "${modalBtn.label}" FIRST — do NOT use any control marked *NO EFFECT*.""")
                    }
                }
            }

            val lastObs = synchronized(historyLock) {
                conversationHistory.lastOrNull()?.takeIf { it.content.startsWith("<tool_result") }?.content
            }
            if (!lastObs.isNullOrBlank()) {
                appendLine()
                appendLine("LAST_TOOL_RESULT:")
                appendLine(lastObs.take(1_400))
            }
            appendLine()
            append("Emit next JSONL action(s) now:")
        }
        return listOf(
            InferenceMessage("system", systemPrompt),
            InferenceMessage("user", stepMessage)
        )
    }

    private fun normalizeSmallModelCall(call: ParsedToolCall): ParsedToolCall {
        val low = call.name.trim().lowercase(Locale.US)
        val args = call.arguments
        return when {
            low == "click" && args.containsKey("id") && !args.containsKey("x") ->
                call.copy(name = "tap_id")
            low == "click_id" -> call.copy(name = "tap_id")
            low == "click_text" -> call.copy(name = "tap_text")
            low == "type" && args.containsKey("id") -> call.copy(name = "type_id")
            low == "scroll" -> call.copy(name = "scroll_screen")
            low == "drag" -> call.copy(name = "drag_screen")
            low == "annotate" -> call.copy(name = "annotate_screen")
            low == "back" || low == "go_back" -> call.copy(
                name = "press_nav",
                arguments = buildJsonObject { put("action", JsonPrimitive("back")) }
            )
            low == "home" || low == "go_home" -> call.copy(
                name = "press_nav",
                arguments = buildJsonObject { put("action", JsonPrimitive("home")) }
            )
            else -> call
        }
    }

    private fun updateBubble(id: String, text: String, streaming: Boolean) {
        _chatItems.update { items ->
            items.map { item ->
                if (item.id == id) item.copy(text = text, isStreaming = streaming) else item
            }
        }
    }

    private fun updateTrace(id: String, transform: (ToolTraceEntry) -> ToolTraceEntry) {
        _traceEntries.update { list ->
            list.map { if (it.id == id) transform(it) else it }
        }
    }

    companion object {
        const val MAX_STEPS = 8
        private val CROSS_APP_TOOLS = setOf(
            "open_app", "open_settings", "open_url", "tap_id", "click_id", "tap_text", "click_text",
            "tap_xy", "click", "type_id", "type", "scroll_screen", "scroll", "drag_screen", "drag",
            "press_nav", "annotate_screen", "annotate"
        )
        private val NAV_BATCH_STOP_TOOLS = setOf(
            "open_app", "open_settings", "open_url", "open_folder", "open_file",
            "tap_id", "tap_text", "tap_xy", "press_nav", "scroll_screen"
        )
    }
}
