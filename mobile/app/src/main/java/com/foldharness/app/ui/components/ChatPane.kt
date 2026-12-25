package com.foldharness.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.foldharness.app.harness.ActionLogEntry
import com.foldharness.app.harness.ChatDisplayItem
import com.foldharness.app.harness.ChatRole
import com.foldharness.app.harness.HarnessPerformanceMetrics
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.PlannerMode
import com.foldharness.app.harness.SpeedPreset
import com.foldharness.app.harness.StepHistoryItem
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.overlay.HudState
import com.foldharness.app.overlay.SubtitleToast
import com.foldharness.app.tools.ApprovalMode
import com.foldharness.app.tools.SurfacedFolderState
import com.foldharness.app.ui.BootstrapUiState
import com.foldharness.app.ui.theme.FreefallAccent
import com.foldharness.app.ui.theme.FreefallBg
import com.foldharness.app.ui.theme.FreefallLine
import com.foldharness.app.ui.theme.FreefallMuted
import com.foldharness.app.ui.theme.FreefallRaised
import com.foldharness.app.ui.theme.FreefallSecondary
import com.foldharness.app.ui.theme.FreefallSurface
import com.foldharness.app.ui.theme.FreefallText
import com.foldharness.app.ui.theme.FreefallWarn
import com.foldharness.app.voice.VoiceUiState

/**
 * 1:1 Freefall Mobile primary conversation & unified One-Bar canvas (`bar_dark.png`):
 *  - Calm matte dark backdrop (#0E0F11) with clean conversational messages & SurfacedFolderCard
 *  - Subtle setup strip ONLY when phone control permissions are still missing
 *  - Bottom-anchored [FreefallOneBar] with smooth `navigationBarsPadding().imePadding()` lift above keyboard
 */
@Composable
fun ChatPane(
    chatItems: List<ChatDisplayItem>,
    pendingApproval: PendingToolApproval?,
    engineStatus: EngineStatus,
    bootstrapState: BootstrapUiState,
    isRunning: Boolean,
    currentStep: Int,
    approvalMode: ApprovalMode,
    workspaceLabel: String,
    workspaceModeLabel: String,
    onSelectApprovalMode: (ApprovalMode) -> Unit,
    onApproveTool: (Boolean) -> Unit,
    onSendPrompt: (String) -> Unit,
    onStopRun: () -> Unit,
    onClearChat: () -> Unit,
    onRetryBootstrap: () -> Unit,
    onConnectStorageClick: () -> Unit,
    voiceState: VoiceUiState = VoiceUiState(),
    fftBands: List<Float> = List(32) { 0f },
    hudState: HudState = HudState.IDLE,
    voiceEnergy: Float = 0f,
    statusDetail: String = "",
    subtitleToast: SubtitleToast? = null,
    speedPreset: SpeedPreset = SpeedPreset.TURBO,
    plannerMode: PlannerMode = PlannerMode.AUTO,
    actionLog: List<ActionLogEntry> = emptyList(),
    performance: HarnessPerformanceMetrics = HarnessPerformanceMetrics(),
    liveTokensPerSec: Double = 0.0,
    activeModelShortName: String = "Qwen3 4B",
    onCycleSpeedPreset: () -> Unit = {},
    onCyclePlannerMode: () -> Unit = {},
    onOpenModelSettings: () -> Unit = {},
    onMinimizeToOverlay: () -> Unit = {},
    onToggleVoice: () -> Unit = {},
    onToggleVoiceMode: () -> Unit = {},
    onToggleTts: () -> Unit = {},
    surfacedFolder: SurfacedFolderState? = null,
    onOpenSubfolder: (String) -> Unit = {},
    onOpenSurfacedFile: (String) -> Unit = {},
    onOpenInSystemFiles: (String) -> Unit = {},
    onDismissSurfacedFolder: () -> Unit = {},
    allFilesGranted: Boolean = true,
    a11yConnected: Boolean = true,
    overlayPermissionGranted: Boolean = true,
    micPermissionGranted: Boolean = true,
    onRequestAllFilesPermission: () -> Unit = {},
    onOpenAccessibilitySettings: () -> Unit = {},
    onToggleOverlay: () -> Unit = {},
    onRequestMicPermission: () -> Unit = {},
    defaultLogVisible: Boolean = false,
    stepHistory: List<StepHistoryItem> = emptyList(),
    isPaused: Boolean = false,
    pauseReason: String = "",
    askingQuestion: String? = null,
    lastStatusLine: String = "",
    onContinueRun: () -> Unit = {},
    modifier: Modifier = Modifier
) {
    var inputText by rememberSaveable { mutableStateOf("") }
    val listState = rememberLazyListState()

    val submitCurrent: () -> Unit = {
        val cleaned = inputText.trim()
        if (cleaned.isNotEmpty()) {
            onSendPrompt(cleaned)
            inputText = ""
        }
    }

    LaunchedEffect(chatItems.size) {
        if (chatItems.isNotEmpty()) {
            listState.animateScrollToItem(chatItems.lastIndex)
        }
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(FreefallBg)
            .navigationBarsPadding()
            .imePadding()
            .padding(horizontal = 14.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        // Subtle one-tap setup strip ONLY if any core phone-control permission is missing
        val missingAny = !a11yConnected || !allFilesGranted || !overlayPermissionGranted
        if (missingAny) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                if (!a11yConnected) {
                    SetupPill("Enable screen control", FreefallWarn, onOpenAccessibilitySettings)
                }
                if (!allFilesGranted) {
                    SetupPill("Allow all files", FreefallAccent, onRequestAllFilesPermission)
                }
                if (!overlayPermissionGranted) {
                    SetupPill("Allow floating bar", FreefallAccent, onToggleOverlay)
                }
            }
        }

        // Main conversation + SurfacedFolderCard area
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
        ) {
            if (chatItems.isEmpty() && surfacedFolder == null) {
                // Clean, calm Freefall empty state (zero visual noise)
                Column(
                    modifier = Modifier
                        .align(Alignment.Center)
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    FreefallMarkIcon(color = FreefallAccent, size = 34.dp)
                    Text(
                        text = "Freefall",
                        style = MaterialTheme.typography.titleLarge,
                        color = FreefallText
                    )
                    Text(
                        text = "Say it or type it — on-device with $activeModelShortName.",
                        style = MaterialTheme.typography.bodySmall,
                        color = FreefallSecondary
                    )
                    Spacer(Modifier.height(6.dp))
                    Column(
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        val quickPrompts = listOf(
                            "Look for my ROMs folder",
                            "Open Wi-Fi settings",
                            "Where do I turn on dark mode?",
                            "What can you do?"
                        )
                        quickPrompts.chunked(2).forEach { pair ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                pair.forEach { sample ->
                                    Surface(
                                        color = FreefallSurface,
                                        border = BorderStroke(1.dp, FreefallLine),
                                        shape = RoundedCornerShape(12.dp),
                                        modifier = Modifier
                                            .weight(1f)
                                            .clickable { onSendPrompt(sample) }
                                    ) {
                                        Text(
                                            text = sample,
                                            style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.5.sp),
                                            color = FreefallSecondary,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp)
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            } else {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(vertical = 4.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (surfacedFolder != null) {
                        item(key = "surfaced_folder") {
                            SurfacedFolderCard(
                                folder = surfacedFolder,
                                onOpenSubfolder = onOpenSubfolder,
                                onOpenFile = onOpenSurfacedFile,
                                onOpenInSystemFiles = onOpenInSystemFiles,
                                onDismiss = onDismissSurfacedFolder
                            )
                        }
                    }
                    items(
                        items = chatItems.filter { it.role != ChatRole.TOOL_EVENT || it.toolSuccess == false },
                        key = { it.id }
                    ) { item ->
                        FreefallMessageRow(item = item)
                    }
                }
            }
        }

        // Exact 1:1 Freefall PC Unified Bar (`bar_dark.png`) anchored cleanly above IME keyboard
        FreefallOneBar(
            inputText = inputText,
            onInputChange = { inputText = it },
            onSubmit = submitCurrent,
            onStop = onStopRun,
            onContinue = onContinueRun,
            onToggleVoice = onToggleVoice,
            onOpenSettings = onOpenModelSettings,
            onClearOrClose = {
                if (inputText.isNotEmpty()) {
                    inputText = ""
                } else {
                    onClearChat()
                }
            },
            onApproveTool = onApproveTool,
            onRetryBootstrap = onRetryBootstrap,
            hudState = hudState,
            isRunning = isRunning,
            isPaused = isPaused,
            pauseReason = pauseReason,
            isListening = voiceState.isListening,
            partialTranscript = voiceState.partialTranscript,
            voiceEnergy = voiceEnergy,
            fftBands = fftBands,
            askingQuestion = askingQuestion,
            statusLine = lastStatusLine.ifBlank {
                if (statusDetail != "Ask Freefall") statusDetail else ""
            },
            stepHistory = stepHistory,
            pendingApproval = pendingApproval,
            engineStatus = engineStatus,
            bootstrapState = bootstrapState,
            modifier = Modifier.testTag("chat_composer_bar")
        )
    }
}

@Composable
private fun FreefallMessageRow(item: ChatDisplayItem) {
    when (item.role) {
        ChatRole.USER -> {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End
            ) {
                Surface(
                    color = FreefallRaised,
                    border = BorderStroke(1.dp, FreefallLine),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Text(
                        text = item.text,
                        style = MaterialTheme.typography.bodyMedium,
                        color = FreefallText,
                        modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp)
                    )
                }
            }
        }
        ChatRole.ASSISTANT -> {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.Start
            ) {
                Surface(
                    color = FreefallSurface,
                    border = BorderStroke(1.dp, FreefallLine),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Text(
                        text = item.text.ifBlank { if (item.isStreaming) "…" else "" },
                        style = MaterialTheme.typography.bodyMedium,
                        color = FreefallText,
                        modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp)
                    )
                }
            }
        }
        ChatRole.TOOL_EVENT, ChatRole.SYSTEM_NOTICE -> {
            Text(
                text = item.text,
                style = MaterialTheme.typography.labelSmall,
                color = if (item.toolSuccess == false) FreefallWarn else FreefallMuted,
                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
            )
        }
    }
}

@Composable
private fun SetupPill(
    label: String,
    accent: Color,
    onClick: () -> Unit
) {
    Surface(
        color = FreefallSurface,
        border = BorderStroke(1.dp, accent.copy(alpha = 0.5f)),
        shape = RoundedCornerShape(999.dp),
        modifier = Modifier.clickable { onClick() }
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
            color = accent,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
        )
    }
}
