package com.foldharness.app.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.windowsizeclass.WindowSizeClass
import androidx.compose.material3.windowsizeclass.WindowWidthSizeClass
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.foldharness.app.ui.components.ChatPane
import com.foldharness.app.ui.components.FreefallSettingsPane
import com.foldharness.app.ui.components.HarnessRulesDialog
import com.foldharness.app.ui.components.ModelOverCapWarningDialog
import com.foldharness.app.ui.components.ModelTelemetryPane
import com.foldharness.app.ui.components.ScreenAndGauntletPane
import com.foldharness.app.ui.components.WorkspacePane
import com.foldharness.app.ui.theme.FreefallAccent
import com.foldharness.app.ui.theme.FreefallBg
import com.foldharness.app.ui.theme.FreefallLine
import com.foldharness.app.ui.theme.FreefallSecondary
import com.foldharness.app.ui.theme.FreefallSurface
import com.foldharness.app.ui.theme.FreefallText
import com.foldharness.app.voice.VoiceInputMode

/**
 * 1:1 Freefall Mobile Adaptive Screen for Samsung Galaxy Z Fold 8 Ultra:
 *  - Cover screen (Compact/Medium): Full-canvas Freefall One-Bar (`bar_dark.png`) + clean top-right
 *    Float / Settings controls opening Freefall Settings (`settings_dark.png`), NPU Telemetry, and Files/Undo.
 *  - Unfolded 8-inch display (Expanded): Crisp 2-pane split — Left: Freefall One-Bar + Conversation &
 *    Surfaced Folders; Right: Tabbed Freefall Settings, NPU/Models Telemetry, Files & Undo, and Live Screen.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FoldHarnessScreen(
    windowSizeClass: WindowSizeClass,
    viewModel: HarnessViewModel,
    onPickSafFolder: () -> Unit,
    onPickLocalGguf: () -> Unit,
    onRequestAllFilesPermission: () -> Unit,
    onRequestMicPermission: () -> Unit,
    onRequestOverlayPermission: () -> Unit,
    onOpenAccessibilitySettings: () -> Unit,
    onMoveToBackground: () -> Unit = {}
) {
    val engineStatus by viewModel.engineStatus.collectAsStateWithLifecycle()
    val metrics by viewModel.profilingMetrics.collectAsStateWithLifecycle()
    val computeUtil by viewModel.computeUtilization.collectAsStateWithLifecycle()
    val hardwareInfo by viewModel.hardwareInfo.collectAsStateWithLifecycle()
    val memoryPressure by viewModel.memoryPressure.collectAsStateWithLifecycle()
    val chatItems by viewModel.chatItems.collectAsStateWithLifecycle()
    val stepHistory by viewModel.stepHistory.collectAsStateWithLifecycle()
    val pendingApproval by viewModel.pendingApproval.collectAsStateWithLifecycle()
    val isRunning by viewModel.isAgentRunning.collectAsStateWithLifecycle()
    val isPaused by viewModel.isPaused.collectAsStateWithLifecycle()
    val pauseReason by viewModel.pauseReason.collectAsStateWithLifecycle()
    val lastStatusLine by viewModel.lastStatusLine.collectAsStateWithLifecycle()
    val askingQuestion by viewModel.askingQuestion.collectAsStateWithLifecycle()
    val currentStep by viewModel.currentStep.collectAsStateWithLifecycle()
    val approvalMode by viewModel.approvalMode.collectAsStateWithLifecycle()
    val speedPreset by viewModel.speedPreset.collectAsStateWithLifecycle()
    val plannerMode by viewModel.plannerMode.collectAsStateWithLifecycle()
    val actionLog by viewModel.actionLog.collectAsStateWithLifecycle()
    val harnessPerformance by viewModel.harnessPerformance.collectAsStateWithLifecycle()
    val voiceState by viewModel.voiceState.collectAsStateWithLifecycle()
    val overlaySnap by viewModel.overlaySnapshot.collectAsStateWithLifecycle()
    val a11yConnected by viewModel.a11yConnected.collectAsStateWithLifecycle()
    val liveUiSnapshot by viewModel.liveUiSnapshot.collectAsStateWithLifecycle()
    val surfacedFolder by viewModel.surfacedFolder.collectAsStateWithLifecycle()
    val remoteBrainConfig by viewModel.remoteBrainConfig.collectAsStateWithLifecycle()
    val gauntletReport by viewModel.gauntletReport.collectAsStateWithLifecycle()
    val workspaceEntries by viewModel.workspaceEntries.collectAsStateWithLifecycle()
    val workspaceLabel by viewModel.workspaceLabel.collectAsStateWithLifecycle()
    val workspaceModeLabel by viewModel.workspaceModeLabel.collectAsStateWithLifecycle()
    val transactions by viewModel.transactions.collectAsStateWithLifecycle()
    val modelConfig by viewModel.modelConfig.collectAsStateWithLifecycle()
    val harnessRules by viewModel.harnessRules.collectAsStateWithLifecycle()
    val userInstructions by viewModel.userInstructions.collectAsStateWithLifecycle()
    val webLookupEnabled by viewModel.webLookupEnabled.collectAsStateWithLifecycle()
    val soundsEnabled by viewModel.soundsEnabled.collectAsStateWithLifecycle()
    val useAllFilesMode by viewModel.useAllFilesMode.collectAsStateWithLifecycle()
    val allFilesGranted by viewModel.allFilesGranted.collectAsStateWithLifecycle()
    val overlayPermissionGranted by viewModel.overlayPermissionGranted.collectAsStateWithLifecycle()
    val micPermissionGranted by viewModel.micPermissionGranted.collectAsStateWithLifecycle()

    val isExpanded = windowSizeClass.widthSizeClass == WindowWidthSizeClass.Expanded
    var selectedSettingsTab by rememberSaveable { mutableIntStateOf(0) }
    var showSettingsSheet by rememberSaveable { mutableStateOf(false) }
    var showRulesDialog by rememberSaveable { mutableStateOf(false) }

    val snackbarHostState = remember { SnackbarHostState() }
    LaunchedEffect(modelConfig.snackbarMessage) {
        modelConfig.snackbarMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.consumeSnackbar()
        }
    }

    val activeModelTitle = if (remoteBrainConfig.enabled) {
        remoteBrainConfig.modelId.substringAfterLast('/').ifBlank { "PC Bridge" }
    } else {
        "Qwen3 4B"
    }
    val liveSpeed = if (computeUtil.liveTokensPerSec > 0.0) computeUtil.liveTokensPerSec else metrics.decodeTokPerSec

    val renderRightTabs: @Composable (Modifier) -> Unit = { paneMod ->
        Column(
            modifier = paneMod
                .fillMaxSize()
                .background(FreefallSurface)
        ) {
            PrimaryTabRow(
                selectedTabIndex = selectedSettingsTab,
                containerColor = FreefallSurface,
                contentColor = FreefallAccent
            ) {
                Tab(
                    selected = selectedSettingsTab == 0,
                    onClick = { selectedSettingsTab = 0 },
                    text = { Text("Settings", style = MaterialTheme.typography.labelMedium) },
                    icon = { Icon(Icons.Default.Tune, contentDescription = null, modifier = Modifier.size(16.dp)) }
                )
                Tab(
                    selected = selectedSettingsTab == 1,
                    onClick = { selectedSettingsTab = 1 },
                    text = { Text("NPU", style = MaterialTheme.typography.labelMedium) },
                    icon = { Icon(Icons.Default.Memory, contentDescription = null, modifier = Modifier.size(16.dp)) }
                )
                Tab(
                    selected = selectedSettingsTab == 2,
                    onClick = { selectedSettingsTab = 2 },
                    text = { Text("Files", style = MaterialTheme.typography.labelMedium) },
                    icon = { Icon(Icons.Default.Folder, contentDescription = null, modifier = Modifier.size(16.dp)) }
                )
                Tab(
                    selected = selectedSettingsTab == 3,
                    onClick = { selectedSettingsTab = 3 },
                    text = { Text("Screen", style = MaterialTheme.typography.labelMedium) },
                    icon = { Icon(Icons.Default.Visibility, contentDescription = null, modifier = Modifier.size(16.dp)) }
                )
            }
            when (selectedSettingsTab) {
                0 -> FreefallSettingsPane(
                    speedPreset = speedPreset,
                    onSelectSpeed = viewModel::setSpeedPreset,
                    keepListening = voiceState.voiceMode == VoiceInputMode.HANDS_FREE,
                    onToggleKeepListening = { viewModel.toggleVoiceMode(onRequestMicPermission) },
                    spokenReplies = voiceState.ttsEnabled,
                    onToggleSpokenReplies = viewModel::setTtsEnabled,
                    soundsEnabled = soundsEnabled,
                    onToggleSounds = viewModel::setSoundsEnabled,
                    webLookupEnabled = webLookupEnabled,
                    onToggleWebLookup = viewModel::setWebLookupEnabled,
                    userInstructions = userInstructions,
                    onUpdateUserInstructions = viewModel::updateUserInstructions,
                    activeModelTitle = activeModelTitle,
                    remoteBrainConfig = remoteBrainConfig,
                    plannerMode = plannerMode,
                    onTogglePlanFirst = viewModel::setPlannerEnabled,
                    a11yConnected = a11yConnected,
                    overlayGranted = overlayPermissionGranted,
                    overlayRunning = overlaySnap.isOverlayServiceRunning,
                    allFilesGranted = allFilesGranted,
                    micGranted = micPermissionGranted,
                    onOpenAccessibilitySettings = onOpenAccessibilitySettings,
                    onToggleFloatingBar = { viewModel.toggleFloatingOverlay(onRequestOverlayPermission) },
                    onRequestAllFiles = onRequestAllFilesPermission,
                    onRequestMic = onRequestMicPermission,
                    onOpenAdvancedNpu = { selectedSettingsTab = 1 },
                    onOpenWorkspaceAndUndo = { selectedSettingsTab = 2 },
                    onEditSystemRules = { showRulesDialog = true },
                    modifier = Modifier.weight(1f)
                )
                1 -> ModelTelemetryPane(
                    engineStatus = engineStatus,
                    metrics = metrics,
                    computeUtilization = computeUtil,
                    hardwareInfo = hardwareInfo,
                    memoryPressure = memoryPressure,
                    configState = modelConfig,
                    onSelectRuntime = viewModel::setRuntime,
                    onSelectComputeUnit = viewModel::setComputeUnit,
                    onChangeContextLength = viewModel::setContextLength,
                    onPullPreset = viewModel::pullPreset,
                    onSelectPreset = viewModel::selectPreset,
                    onSelectDownloaded = viewModel::selectDownloadedModel,
                    onLoadSelected = viewModel::loadSelectedModel,
                    onUnloadModel = viewModel::unloadModel,
                    onImportLocalGguf = onPickLocalGguf,
                    onRemoveModel = viewModel::removeDownloadedModel,
                    onRefreshTelemetry = viewModel::refreshTelemetry,
                    onDismissMemoryWarning = viewModel::clearMemoryPressureWarning,
                    remoteBrainConfig = remoteBrainConfig,
                    onUpdateRemoteBrainConfig = viewModel::updateRemoteBrainConfig,
                    modifier = Modifier.weight(1f)
                )
                2 -> WorkspacePane(
                    workspaceLabel = workspaceLabel,
                    workspaceModeLabel = workspaceModeLabel,
                    entries = workspaceEntries,
                    transactions = transactions,
                    useAllFilesMode = useAllFilesMode,
                    allFilesGranted = allFilesGranted,
                    onPickSafFolder = onPickSafFolder,
                    onToggleAllFiles = viewModel::setAllFilesMode,
                    onRequestAllFilesPermission = onRequestAllFilesPermission,
                    onRefresh = viewModel::refreshWorkspace,
                    onUndoTransaction = viewModel::undoTransaction,
                    modifier = Modifier.weight(1f)
                )
                else -> ScreenAndGauntletPane(
                    a11yConnected = a11yConnected,
                    overlayPermissionGranted = overlayPermissionGranted,
                    overlayServiceRunning = overlaySnap.isOverlayServiceRunning,
                    micPermissionGranted = micPermissionGranted,
                    allFilesGranted = allFilesGranted,
                    liveUiSnapshot = liveUiSnapshot,
                    performance = harnessPerformance,
                    gauntletReport = gauntletReport,
                    onOpenAccessibilitySettings = onOpenAccessibilitySettings,
                    onToggleOverlay = { viewModel.toggleFloatingOverlay(onRequestOverlayPermission) },
                    onRequestMicPermission = onRequestMicPermission,
                    onRequestAllFilesPermission = onRequestAllFilesPermission,
                    onCaptureScreenNow = viewModel::captureLiveScreenNow,
                    onRunGauntlet = viewModel::runFreefallGauntlet,
                    modifier = Modifier.weight(1f)
                )
            }
        }
    }

    Scaffold(
        containerColor = FreefallBg,
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { innerPadding ->
        Row(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .windowInsetsPadding(WindowInsets.statusBars)
        ) {
            // Left (or full-width on cover screen) Freefall One-Bar & Conversation Canvas
            Box(
                modifier = Modifier
                    .weight(if (isExpanded) 0.54f else 1f)
                    .fillMaxHeight()
            ) {
                ChatPane(
                    chatItems = chatItems,
                    pendingApproval = pendingApproval,
                    engineStatus = engineStatus,
                    bootstrapState = modelConfig.bootstrap,
                    isRunning = isRunning,
                    currentStep = currentStep,
                    approvalMode = approvalMode,
                    workspaceLabel = workspaceLabel,
                    workspaceModeLabel = workspaceModeLabel,
                    onSelectApprovalMode = viewModel::setApprovalMode,
                    onApproveTool = viewModel::approveTool,
                    onSendPrompt = viewModel::sendPrompt,
                    onStopRun = viewModel::stopAgentRun,
                    onClearChat = viewModel::clearChatSession,
                    onRetryBootstrap = viewModel::retryZeroSetupBootstrap,
                    onConnectStorageClick = {
                        selectedSettingsTab = 2
                        if (!isExpanded) showSettingsSheet = true
                    },
                    voiceState = voiceState,
                    fftBands = overlaySnap.fftBands,
                    hudState = overlaySnap.hudState,
                    voiceEnergy = overlaySnap.voiceEnergy,
                    statusDetail = overlaySnap.statusDetail,
                    subtitleToast = overlaySnap.subtitle,
                    speedPreset = speedPreset,
                    plannerMode = plannerMode,
                    actionLog = actionLog,
                    performance = harnessPerformance,
                    liveTokensPerSec = liveSpeed,
                    activeModelShortName = activeModelTitle,
                    onCycleSpeedPreset = viewModel::cycleSpeedPreset,
                    onCyclePlannerMode = viewModel::cyclePlannerMode,
                    onOpenModelSettings = {
                        selectedSettingsTab = 0
                        if (!isExpanded) showSettingsSheet = true
                    },
                    onMinimizeToOverlay = {
                        if (overlayPermissionGranted) {
                            if (!overlaySnap.isOverlayServiceRunning) {
                                viewModel.toggleFloatingOverlay(onRequestOverlayPermission)
                            }
                            onMoveToBackground()
                        } else {
                            onRequestOverlayPermission()
                        }
                    },
                    onToggleVoice = { viewModel.toggleVoiceListening(onRequestMicPermission) },
                    onToggleVoiceMode = { viewModel.toggleVoiceMode(onRequestMicPermission) },
                    onToggleTts = viewModel::toggleTts,
                    surfacedFolder = surfacedFolder,
                    onOpenSubfolder = viewModel::openSubfolderInSurface,
                    onOpenSurfacedFile = viewModel::openSurfacedFileExternally,
                    onOpenInSystemFiles = viewModel::openSurfacedFolderInFilesApp,
                    onDismissSurfacedFolder = viewModel::dismissSurfacedFolder,
                    allFilesGranted = allFilesGranted,
                    a11yConnected = a11yConnected,
                    overlayPermissionGranted = overlayPermissionGranted,
                    micPermissionGranted = micPermissionGranted,
                    onRequestAllFilesPermission = onRequestAllFilesPermission,
                    onOpenAccessibilitySettings = onOpenAccessibilitySettings,
                    onToggleOverlay = { viewModel.toggleFloatingOverlay(onRequestOverlayPermission) },
                    onRequestMicPermission = onRequestMicPermission,
                    stepHistory = stepHistory,
                    isPaused = isPaused,
                    pauseReason = pauseReason,
                    askingQuestion = askingQuestion,
                    lastStatusLine = lastStatusLine,
                    onContinueRun = viewModel::resumeAgentRun,
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(top = 40.dp)
                )

                // Clean, subtle top-right Float & Settings controls
                Row(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(horizontal = 14.dp, vertical = 6.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    val hudLive = overlaySnap.isOverlayServiceRunning
                    Surface(
                        color = FreefallSurface,
                        border = BorderStroke(1.dp, if (hudLive) FreefallAccent.copy(alpha = 0.55f) else FreefallLine),
                        shape = RoundedCornerShape(999.dp),
                        modifier = Modifier.clickable {
                            if (overlayPermissionGranted) {
                                viewModel.toggleFloatingOverlay(onRequestOverlayPermission)
                                if (!hudLive) onMoveToBackground()
                            } else {
                                onRequestOverlayPermission()
                            }
                        }
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp)
                        ) {
                            Icon(
                                Icons.Default.Layers,
                                contentDescription = "Float bar",
                                tint = if (hudLive) FreefallAccent else FreefallSecondary,
                                modifier = Modifier.size(14.dp)
                            )
                            Text(
                                text = if (hudLive) "Floating" else "Float",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (hudLive) FreefallAccent else FreefallText
                            )
                        }
                    }

                    if (!isExpanded) {
                        Surface(
                            color = FreefallSurface,
                            border = BorderStroke(1.dp, FreefallLine),
                            shape = RoundedCornerShape(999.dp),
                            modifier = Modifier.clickable {
                                selectedSettingsTab = 0
                                showSettingsSheet = true
                            }
                        ) {
                            Icon(
                                imageVector = Icons.Default.Settings,
                                contentDescription = "Settings",
                                tint = FreefallSecondary,
                                modifier = Modifier
                                    .padding(7.dp)
                                    .size(16.dp)
                            )
                        }
                    }
                }
            }

            // Right pane on Z Fold 8 Ultra Unfolded 8-inch display
            if (isExpanded) {
                Box(
                    modifier = Modifier
                        .fillMaxHeight()
                        .width(1.dp)
                        .background(FreefallLine)
                )
                renderRightTabs(
                    Modifier
                        .weight(0.46f)
                        .fillMaxHeight()
                )
            }
        }
    }

    if (showSettingsSheet && !isExpanded) {
        val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        ModalBottomSheet(
            onDismissRequest = { showSettingsSheet = false },
            sheetState = sheetState,
            containerColor = FreefallSurface
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(600.dp)
            ) {
                renderRightTabs(Modifier.fillMaxSize())
            }
        }
    }

    if (showRulesDialog) {
        HarnessRulesDialog(
            initialRules = harnessRules,
            onDismiss = { showRulesDialog = false },
            onSave = { updated ->
                viewModel.saveHarnessRules(updated)
                showRulesDialog = false
            },
            onResetDefault = {
                viewModel.resetHarnessRules()
                showRulesDialog = false
            }
        )
    }

    modelConfig.overCapRequest?.let { req ->
        ModelOverCapWarningDialog(
            request = req,
            onConfirmLoadAnyway = viewModel::confirmOverCapOverride,
            onDismiss = viewModel::dismissOverCapDialog
        )
    }
}
