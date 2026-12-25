package com.foldharness.app.ui

import android.app.Application
import android.net.Uri
import android.provider.OpenableColumns
import android.provider.Settings
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.foldharness.app.FoldHarnessApp
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.FreefallAccessibilityService
import com.foldharness.app.data.TransactionEntity
import com.foldharness.app.harness.ChatDisplayItem
import com.foldharness.app.harness.FreefallGauntlet
import com.foldharness.app.harness.GauntletSuiteReport
import com.foldharness.app.harness.HarnessPerformanceMetrics
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.ToolTraceEntry
import com.foldharness.app.inference.BootstrapEvent
import com.foldharness.app.inference.BundledModelBootstrapper
import com.foldharness.app.inference.ComputeUnit
import com.foldharness.app.inference.ComputeUtilizationSnapshot
import com.foldharness.app.inference.DeviceHardwareInfo
import com.foldharness.app.inference.DownloadProgressEvent
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.GenieRuntime
import com.foldharness.app.inference.HardwareTelemetry
import com.foldharness.app.inference.MemoryGuardrails
import com.foldharness.app.inference.MemoryPressureState
import com.foldharness.app.inference.ModelCatalog
import com.foldharness.app.inference.ModelLoadSpec
import com.foldharness.app.inference.ModelPreset
import com.foldharness.app.inference.ModelPullRequest
import com.foldharness.app.inference.ModelSizeCapExceededException
import com.foldharness.app.inference.ProfilingMetrics
import com.foldharness.app.overlay.FreefallOverlayService
import com.foldharness.app.overlay.OverlayBus
import com.foldharness.app.overlay.OverlaySnapshot
import com.foldharness.app.tools.ApprovalMode
import com.foldharness.app.tools.WorkspaceEntry
import com.foldharness.app.voice.VoiceUiState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.io.File

data class OverCapConfirmationRequest(
    val modelName: String,
    val weightSizeBytes: Long,
    val pendingLoadSpec: ModelLoadSpec? = null,
    val pendingLocalImportPath: String? = null,
    val pendingLocalDisplayName: String? = null
)

data class BootstrapUiState(
    val isActive: Boolean = false,
    val stageLabel: String = "",
    val detail: String = "",
    val progress: Float = 0f,
    val bundledModelPresent: Boolean = false,
    val errorMessage: String? = null
)

data class ModelConfigUiState(
    val selectedModelName: String = BundledModelBootstrapper.MODEL_KEY,
    val selectedRuntime: GenieRuntime = GenieRuntime.LLAMA_CPP,
    val selectedComputeUnit: ComputeUnit = ComputeUnit.NPU,
    val chipset: String = ModelCatalog.DEFAULT_CHIPSET,
    val contextLength: Int = MemoryGuardrails.DEFAULT_CONTEXT_LENGTH,
    val contextPolicy: MemoryGuardrails.ContextWindowPolicy =
        MemoryGuardrails.policyForWeightBytes(BundledModelBootstrapper.APPROX_BYTES),
    val downloadedModels: List<String> = emptyList(),
    val activePullModel: String? = null,
    val pullProgress: Float = 0f,
    val pullStatusText: String = "",
    val snackbarMessage: String? = null,
    val overCapRequest: OverCapConfirmationRequest? = null,
    val bootstrap: BootstrapUiState = BootstrapUiState()
)

class HarnessViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as FoldHarnessApp
    private val container = app.container

    val engineStatus: StateFlow<EngineStatus> = container.inferenceEngine.status
    val profilingMetrics: StateFlow<ProfilingMetrics> = container.inferenceEngine.lastMetrics
    val computeUtilization: StateFlow<ComputeUtilizationSnapshot> = container.acceleratorMonitor.snapshot
    val memoryPressure: StateFlow<MemoryPressureState> = container.memoryPressure

    val chatItems: StateFlow<List<ChatDisplayItem>> = container.harness.chatItems
    val traceEntries: StateFlow<List<ToolTraceEntry>> = container.harness.traceEntries
    val stepHistory: StateFlow<List<com.foldharness.app.harness.StepHistoryItem>> = container.harness.stepHistory
    val pendingApproval: StateFlow<PendingToolApproval?> = container.harness.pendingApproval
    val isAgentRunning: StateFlow<Boolean> = container.harness.isRunning
    val isPaused: StateFlow<Boolean> = container.harness.isPaused
    val pauseReason: StateFlow<String> = container.harness.pauseReason
    val lastStatusLine: StateFlow<String> = container.harness.lastStatusLine
    val lastReplyText: StateFlow<String> = container.harness.lastReplyText
    val askingQuestion: StateFlow<String?> = container.harness.askingQuestion
    val currentStep: StateFlow<Int> = container.harness.currentStep
    val autoApproveWorkspaceWrites: StateFlow<Boolean> = container.harness.autoApproveWorkspaceWrites
    val approvalMode: StateFlow<ApprovalMode> = container.harness.approvalMode
    val speedPreset: StateFlow<com.foldharness.app.harness.SpeedPreset> = container.harness.speedPreset
    val plannerMode: StateFlow<com.foldharness.app.harness.PlannerMode> = container.harness.plannerMode
    val actionLog: StateFlow<List<com.foldharness.app.harness.ActionLogEntry>> = container.harness.actionLog
    val harnessPerformance: StateFlow<HarnessPerformanceMetrics> = container.harness.performance

    val voiceState: StateFlow<VoiceUiState> = container.voiceEngine.state
    val overlaySnapshot: StateFlow<OverlaySnapshot> = OverlayBus.state
    val a11yConnected: StateFlow<Boolean> = FreefallAccessibilityService.isConnected
    val liveUiSnapshot: StateFlow<AndroidUiSnapshot?> = FreefallAccessibilityService.lastSnapshot
    val surfacedFolder: StateFlow<com.foldharness.app.tools.SurfacedFolderState?> = container.surfacedFolder
    val remoteBrainConfig: StateFlow<com.foldharness.app.inference.RemoteBrainConfig> = container.remoteBrainConfig

    val workspaceEntries: StateFlow<List<WorkspaceEntry>> = container.workspaceEntries
    val workspaceLabel: StateFlow<String> = container.workspaceLabel
    val workspaceModeLabel: StateFlow<String> = container.workspaceModeLabel

    val transactions: StateFlow<List<TransactionEntity>> = container.transactionDao
        .observeAll()
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    private val _hardwareInfo = MutableStateFlow(HardwareTelemetry.snapshot(application))
    val hardwareInfo: StateFlow<DeviceHardwareInfo> = _hardwareInfo.asStateFlow()

    private val _harnessRules = MutableStateFlow(container.prefs.harnessRules)
    val harnessRules: StateFlow<String> = _harnessRules.asStateFlow()

    private val _userInstructions = MutableStateFlow(container.prefs.userInstructions)
    val userInstructions: StateFlow<String> = _userInstructions.asStateFlow()

    private val _webLookupEnabled = MutableStateFlow(container.prefs.webLookupEnabled)
    val webLookupEnabled: StateFlow<Boolean> = _webLookupEnabled.asStateFlow()

    private val _soundsEnabled = MutableStateFlow(container.prefs.soundsEnabled)
    val soundsEnabled: StateFlow<Boolean> = _soundsEnabled.asStateFlow()

    private val _useAllFilesMode = MutableStateFlow(container.prefs.useAllFilesAccess)
    val useAllFilesMode: StateFlow<Boolean> = _useAllFilesMode.asStateFlow()

    private val _allFilesGranted = MutableStateFlow(container.isAllFilesPermissionGranted())
    val allFilesGranted: StateFlow<Boolean> = _allFilesGranted.asStateFlow()

    private val _overlayPermissionGranted = MutableStateFlow(Settings.canDrawOverlays(application))
    val overlayPermissionGranted: StateFlow<Boolean> = _overlayPermissionGranted.asStateFlow()

    private val _micPermissionGranted = MutableStateFlow(container.voiceEngine.hasRecordAudioPermission())
    val micPermissionGranted: StateFlow<Boolean> = _micPermissionGranted.asStateFlow()

    private val _gauntletReport = MutableStateFlow(GauntletSuiteReport())
    val gauntletReport: StateFlow<GauntletSuiteReport> = _gauntletReport.asStateFlow()

    private val _modelConfig = MutableStateFlow(
        ModelConfigUiState(
            selectedModelName = container.prefs.selectedModelName,
            selectedRuntime = container.prefs.selectedRuntime,
            selectedComputeUnit = container.prefs.selectedComputeUnit,
            chipset = container.prefs.chipset,
            contextLength = container.prefs.contextLength,
            bootstrap = BootstrapUiState(
                bundledModelPresent = BundledModelBootstrapper.hasBundledAsset(application)
            )
        )
    )
    val modelConfig: StateFlow<ModelConfigUiState> = _modelConfig.asStateFlow()

    private var activeRunJob: Job? = null
    private var activePullJob: Job? = null

    init {
        container.acceleratorMonitor.start(viewModelScope)
        viewModelScope.launch {
            if (container.inferenceEngine.status.value is EngineStatus.Ready) {
                refreshDownloadedModels()
                refreshContextPolicyForSelection()
                return@launch
            }
            runZeroSetupBootstrap()
        }
    }

    override fun onCleared() {
        container.acceleratorMonitor.stop()
        super.onCleared()
    }

    fun setApprovalMode(mode: ApprovalMode) {
        container.harness.setApprovalMode(mode)
    }

    fun setSpeedPreset(preset: com.foldharness.app.harness.SpeedPreset) {
        container.harness.setSpeedPreset(preset)
    }

    fun cycleSpeedPreset() {
        container.harness.setSpeedPreset(container.harness.speedPreset.value.next())
    }

    fun cyclePlannerMode() {
        container.harness.cyclePlannerMode()
    }

    fun setPlannerEnabled(enabled: Boolean) {
        container.harness.setPlannerEnabled(enabled)
    }

    fun setWebLookupEnabled(enabled: Boolean) {
        container.prefs.webLookupEnabled = enabled
        _webLookupEnabled.value = enabled
    }

    fun setSoundsEnabled(enabled: Boolean) {
        container.prefs.soundsEnabled = enabled
        _soundsEnabled.value = enabled
    }

    fun updateUserInstructions(text: String) {
        container.prefs.userInstructions = text
        _userInstructions.value = text
    }

    fun resumeAgentRun() {
        container.harness.resumeRun()
    }

    fun toggleVoiceMode(onNeedMicPermission: () -> Unit) {
        if (!container.voiceEngine.hasRecordAudioPermission()) {
            onNeedMicPermission()
            return
        }
        container.voiceEngine.toggleVoiceMode()
    }

    fun toggleVoiceListening(onNeedMicPermission: () -> Unit) {
        if (!container.voiceEngine.hasRecordAudioPermission()) {
            onNeedMicPermission()
            return
        }
        container.voiceEngine.toggleListening()
    }

    fun toggleTts() {
        setTtsEnabled(!container.voiceEngine.state.value.ttsEnabled)
    }

    fun setTtsEnabled(enabled: Boolean) {
        container.prefs.ttsEnabled = enabled
        container.voiceEngine.setTtsEnabled(enabled)
    }

    fun toggleFloatingOverlay(onNeedOverlayPermission: () -> Unit) {
        val granted = Settings.canDrawOverlays(app)
        _overlayPermissionGranted.value = granted
        if (!granted) {
            onNeedOverlayPermission()
            return
        }
        if (OverlayBus.state.value.isOverlayServiceRunning) {
            FreefallOverlayService.stop(app)
            postMessage("Floating Aurora HUD stopped")
        } else {
            FreefallOverlayService.start(app)
            postMessage("Floating Aurora HUD & Voice Pill launched!")
        }
    }

    fun captureLiveScreenNow() {
        val svc = FreefallAccessibilityService.current()
        if (svc == null) {
            postMessage("Enable Freefall Accessibility Service first.")
            return
        }
        viewModelScope.launch(Dispatchers.Default) {
            val snap = svc.captureUiSnapshot()
            postMessage("Captured ${snap.elements.size} UI elements in ${snap.packageName.substringAfterLast('.')}")
        }
    }

    fun runFreefallGauntlet() {
        if (_gauntletReport.value.isRunning) return
        _gauntletReport.update { it.copy(isRunning = true) }
        viewModelScope.launch(Dispatchers.IO) {
            val report = FreefallGauntlet.runAll(app.cacheDir)
            _gauntletReport.value = report
            postMessage("Gauntlet finished: ${report.passedCount}/${report.totalCount} scenarios passed!")
        }
    }

    fun openSubfolderInSurface(absolutePath: String) {
        if (!container.surfaceFolderPath(absolutePath)) {
            postMessage("Cannot open folder: $absolutePath")
        }
    }

    fun openSurfacedFileExternally(absolutePath: String) {
        container.openFileExternally(absolutePath)
            .onSuccess { postMessage(it) }
            .onFailure { postMessage("Could not open file: ${it.message}") }
    }

    fun openSurfacedFolderInFilesApp(absolutePath: String) {
        container.openSurfacedFolderExternally(absolutePath)
            .onSuccess { postMessage(it) }
            .onFailure { postMessage("Could not launch Files app: ${it.message}") }
    }

    fun dismissSurfacedFolder() {
        container.dismissSurfacedFolder()
    }

    fun updateRemoteBrainConfig(config: com.foldharness.app.inference.RemoteBrainConfig) {
        container.updateRemoteBrainConfig(config)
    }

    fun retryZeroSetupBootstrap() {
        viewModelScope.launch { runZeroSetupBootstrap() }
    }

    private suspend fun runZeroSetupBootstrap() {
        val hasAsset = BundledModelBootstrapper.hasBundledAsset(app)
        BundledModelBootstrapper.bootstrapAndLoad(
            context = app,
            engine = container.inferenceEngine,
            preferredComputeUnit = container.prefs.selectedComputeUnit,
            contextLength = container.prefs.contextLength
        ).collect { event ->
            when (event) {
                is BootstrapEvent.Stage -> {
                    _modelConfig.update {
                        it.copy(
                            bootstrap = BootstrapUiState(
                                isActive = true,
                                stageLabel = event.label,
                                detail = event.detail,
                                progress = event.progress,
                                bundledModelPresent = hasAsset
                            )
                        )
                    }
                }
                is BootstrapEvent.Ready -> {
                    container.prefs.selectedModelName = event.modelName
                    container.prefs.selectedRuntime = GenieRuntime.LLAMA_CPP
                    container.prefs.selectedComputeUnit = event.computeUnit
                    _modelConfig.update {
                        it.copy(
                            selectedModelName = event.modelName,
                            selectedRuntime = GenieRuntime.LLAMA_CPP,
                            selectedComputeUnit = event.computeUnit,
                            bootstrap = BootstrapUiState(
                                isActive = false,
                                progress = 1f,
                                bundledModelPresent = hasAsset
                            )
                        )
                    }
                    refreshDownloadedModels()
                    refreshContextPolicyForSelection()
                    refreshTelemetry()
                    postMessage("Zero-setup ready: Qwen3-4B Instruct Q4_0 loaded on ${event.computeUnit.label}!")
                }
                is BootstrapEvent.Failed -> {
                    _modelConfig.update {
                        it.copy(
                            bootstrap = BootstrapUiState(
                                isActive = false,
                                bundledModelPresent = hasAsset,
                                errorMessage = event.message
                            )
                        )
                    }
                    refreshDownloadedModels()
                }
                BootstrapEvent.NotBundled -> {
                    _modelConfig.update {
                        it.copy(bootstrap = BootstrapUiState(isActive = false, bundledModelPresent = false))
                    }
                    refreshDownloadedModels()
                    refreshContextPolicyForSelection()
                }
            }
        }
    }

    fun sendPrompt(prompt: String) {
        if (prompt.isBlank()) return
        container.voiceEngine.stopSpeaking()
        if (isAgentRunning.value) {
            viewModelScope.launch {
                container.harness.steerLive(prompt)
            }
            return
        }
        activeRunJob = viewModelScope.launch {
            container.harness.runUserTurn(prompt)
            refreshTelemetry()
        }
    }

    fun stopAgentRun() {
        viewModelScope.launch {
            container.voiceEngine.stopAll()
            container.harness.stopRun()
            activeRunJob?.cancel()
            activeRunJob = null
        }
    }

    fun approveTool(approved: Boolean) {
        container.harness.resolveApproval(approved)
    }

    fun setAutoApproveWorkspaceWrites(enabled: Boolean) {
        container.harness.setAutoApproveWorkspaceWrites(enabled)
    }

    fun clearChatSession() {
        container.harness.clearSession()
        viewModelScope.launch {
            container.inferenceEngine.resetContext()
        }
    }

    fun saveHarnessRules(updatedRules: String) {
        container.prefs.harnessRules = updatedRules
        _harnessRules.value = updatedRules
        postMessage("Saved Harness Rules (SOUL.md) on-device.")
    }

    fun resetHarnessRules() {
        _harnessRules.value = container.prefs.resetHarnessRules()
        postMessage("Restored default Harness Rules.")
    }

    fun onSafFolderSelected(uri: Uri) {
        container.setSafWorkspaceUri(uri)
        _useAllFilesMode.value = false
        postMessage("Workspace bound to SAF folder: ${container.workspaceLabel.value}")
    }

    fun setAllFilesMode(enabled: Boolean) {
        _allFilesGranted.value = container.isAllFilesPermissionGranted()
        if (enabled && !_allFilesGranted.value) {
            postMessage("Grant 'All files access' in Android Settings to enable sideload mode.")
            return
        }
        container.setUseAllFilesAccess(enabled)
        _useAllFilesMode.value = enabled
        postMessage(if (enabled) "Switched workspace to Shared Storage (/sdcard)" else "Switched back to SAF / Sandbox workspace")
    }

    fun refreshPermissionStates() {
        _allFilesGranted.value = container.isAllFilesPermissionGranted()
        _overlayPermissionGranted.value = Settings.canDrawOverlays(app)
        _micPermissionGranted.value = container.voiceEngine.hasRecordAudioPermission()
        container.refreshWorkspaceListing()
    }

    fun refreshAllFilesGrantState() = refreshPermissionStates()

    fun refreshWorkspace() {
        container.refreshWorkspaceListing()
    }

    fun undoTransaction(tx: TransactionEntity) {
        viewModelScope.launch(Dispatchers.IO) {
            val result = container.toolRegistry.executeUndo(tx)
            result.onSuccess { summary ->
                container.refreshWorkspaceListing()
                postMessage("Undo complete: $summary")
            }.onFailure { err ->
                postMessage("Undo failed: ${err.message}")
            }
        }
    }

    fun selectPreset(preset: ModelPreset) {
        container.prefs.selectedModelName = preset.modelName
        container.prefs.selectedRuntime = preset.runtime
        val unit = if (preset.runtime == GenieRuntime.QAIRT) ComputeUnit.NPU else _modelConfig.value.selectedComputeUnit
        container.prefs.selectedComputeUnit = unit

        val policy = MemoryGuardrails.policyForWeightBytes(preset.approxSizeBytes)
        val clampedCtx = policy.defaultTokens
        container.prefs.contextLength = clampedCtx

        _modelConfig.update {
            it.copy(
                selectedModelName = preset.modelName,
                selectedRuntime = preset.runtime,
                selectedComputeUnit = unit,
                chipset = preset.chipset ?: it.chipset,
                contextPolicy = policy,
                contextLength = clampedCtx
            )
        }
        viewModelScope.launch { refreshContextPolicyForSelection() }
    }

    fun selectDownloadedModel(modelName: String) {
        val guessedRuntime = if (modelName.startsWith("ai-hub-models/", ignoreCase = true)) {
            GenieRuntime.QAIRT
        } else {
            GenieRuntime.LLAMA_CPP
        }
        container.prefs.selectedModelName = modelName
        container.prefs.selectedRuntime = guessedRuntime
        _modelConfig.update {
            it.copy(
                selectedModelName = modelName,
                selectedRuntime = guessedRuntime,
                selectedComputeUnit = if (guessedRuntime == GenieRuntime.QAIRT) ComputeUnit.NPU else it.selectedComputeUnit
            )
        }
        viewModelScope.launch { refreshContextPolicyForSelection() }
    }

    fun setRuntime(runtime: GenieRuntime) {
        container.prefs.selectedRuntime = runtime
        val unit = if (runtime == GenieRuntime.QAIRT) ComputeUnit.NPU else _modelConfig.value.selectedComputeUnit
        container.prefs.selectedComputeUnit = unit
        _modelConfig.update { it.copy(selectedRuntime = runtime, selectedComputeUnit = unit) }
    }

    fun setComputeUnit(unit: ComputeUnit) {
        val effective = if (_modelConfig.value.selectedRuntime == GenieRuntime.QAIRT) ComputeUnit.NPU else unit
        container.prefs.selectedComputeUnit = effective
        _modelConfig.update { it.copy(selectedComputeUnit = effective) }
    }

    fun setContextLength(tokens: Int) {
        val policy = _modelConfig.value.contextPolicy
        val snapped = ((tokens + 512) / 1024) * 1024
        val clamped = policy.clamp(snapped)
        container.prefs.contextLength = clamped
        _modelConfig.update { it.copy(contextLength = clamped) }
    }

    fun pullPreset(preset: ModelPreset) {
        selectPreset(preset)
        activePullJob?.cancel()
        activePullJob = viewModelScope.launch {
            _modelConfig.update {
                it.copy(activePullModel = preset.modelName, pullProgress = 0f, pullStatusText = "Connecting...")
            }
            container.inferenceEngine.pullModel(
                ModelPullRequest(
                    modelName = preset.modelName,
                    runtime = preset.runtime,
                    hub = preset.hub,
                    precision = preset.precision,
                    chipset = preset.chipset ?: _modelConfig.value.chipset
                )
            ).collect { event ->
                when (event) {
                    is DownloadProgressEvent.Progress -> {
                        val dlMb = event.downloadedBytes / (1024L * 1024L)
                        val totMb = event.totalBytes / (1024L * 1024L)
                        _modelConfig.update {
                            it.copy(
                                pullProgress = event.fraction,
                                pullStatusText = "$dlMb / $totMb MB (${(event.fraction * 100).toInt()}%)"
                            )
                        }
                    }

                    is DownloadProgressEvent.Completed -> {
                        _modelConfig.update {
                            it.copy(activePullModel = null, pullProgress = 1f, pullStatusText = "Pulled ${event.modelName}")
                        }
                        refreshDownloadedModels()
                        refreshContextPolicyForSelection()
                        postMessage("Model ready on disk: ${event.modelName}")
                    }

                    is DownloadProgressEvent.Error -> {
                        _modelConfig.update {
                            it.copy(activePullModel = null, pullStatusText = "Error ${event.code}: ${event.message}")
                        }
                        postMessage("Pull failed: ${event.message}")
                    }
                }
            }
        }
    }

    fun onLocalGgufPicked(uri: Uri) {
        viewModelScope.launch(Dispatchers.IO) {
            val (displayName, fileSizeBytes) = queryUriMetadata(uri)
            val stagingDir = File(app.filesDir, "gguf_imports/${System.currentTimeMillis()}").apply { mkdirs() }
            val stagedFile = File(stagingDir, displayName)

            _modelConfig.update {
                it.copy(activePullModel = displayName, pullProgress = 0f, pullStatusText = "Staging local GGUF...")
            }

            runCatching {
                app.contentResolver.openInputStream(uri)?.use { input ->
                    stagedFile.outputStream().use { output -> input.copyTo(output) }
                } ?: error("Cannot read selected GGUF file")
            }.onFailure { err ->
                _modelConfig.update { it.copy(activePullModel = null, pullStatusText = "") }
                postMessage("Failed to stage GGUF: ${err.message}")
                return@launch
            }

            val actualBytes = stagedFile.length().takeIf { it > 0L } ?: fileSizeBytes
            val policy = MemoryGuardrails.policyForWeightBytes(actualBytes)
            if (policy.exceedsSafeCap) {
                _modelConfig.update {
                    it.copy(
                        activePullModel = null,
                        pullStatusText = "",
                        overCapRequest = OverCapConfirmationRequest(
                            modelName = displayName,
                            weightSizeBytes = actualBytes,
                            pendingLocalImportPath = stagedFile.absolutePath,
                            pendingLocalDisplayName = displayName
                        )
                    )
                }
            } else {
                runLocalGgufImport(stagedFile.absolutePath, displayName)
            }
        }
    }

    private fun runLocalGgufImport(stagedPath: String, displayName: String) {
        activePullJob?.cancel()
        activePullJob = viewModelScope.launch {
            container.inferenceEngine.importLocalGguf(stagedPath, displayName).collect { event ->
                when (event) {
                    is DownloadProgressEvent.Progress -> {
                        _modelConfig.update {
                            it.copy(
                                activePullModel = displayName,
                                pullProgress = event.fraction,
                                pullStatusText = "Importing via LOCALFS (${(event.fraction * 100).toInt()}%)"
                            )
                        }
                    }
                    is DownloadProgressEvent.Completed -> {
                        _modelConfig.update {
                            it.copy(
                                activePullModel = null,
                                pullProgress = 1f,
                                selectedModelName = event.modelName,
                                selectedRuntime = GenieRuntime.LLAMA_CPP,
                                pullStatusText = "Imported ${event.modelName}"
                            )
                        }
                        refreshDownloadedModels()
                        refreshContextPolicyForSelection()
                        postMessage("Imported local GGUF: ${event.modelName}")
                    }
                    is DownloadProgressEvent.Error -> {
                        _modelConfig.update {
                            it.copy(activePullModel = null, pullStatusText = "Import error: ${event.message}")
                        }
                        postMessage("LOCALFS import failed: ${event.message}")
                    }
                }
            }
        }
    }

    fun loadSelectedModel(allowOverCapOverride: Boolean = false) {
        val cfg = _modelConfig.value
        val spec = ModelLoadSpec(
            modelName = cfg.selectedModelName,
            runtime = cfg.selectedRuntime,
            computeUnit = if (cfg.selectedRuntime == GenieRuntime.QAIRT) ComputeUnit.NPU else cfg.selectedComputeUnit,
            contextLength = cfg.contextPolicy.clamp(cfg.contextLength),
            chipset = cfg.chipset,
            kvCacheQ8 = cfg.contextPolicy.enableQ8KvCache,
            allowOverCapOverride = allowOverCapOverride
        )

        viewModelScope.launch {
            val result = container.inferenceEngine.loadModel(spec)
            result.onSuccess {
                refreshTelemetry()
                postMessage("Loaded ${spec.modelName} on ${spec.computeUnit.label} (${spec.contextLength} ctx)")
            }.onFailure { err ->
                if (err is ModelSizeCapExceededException) {
                    _modelConfig.update {
                        it.copy(
                            overCapRequest = OverCapConfirmationRequest(
                                modelName = err.modelName,
                                weightSizeBytes = err.weightSizeBytes,
                                pendingLoadSpec = spec.copy(allowOverCapOverride = true)
                            )
                        )
                    }
                } else {
                    postMessage("Load error: ${err.message}")
                }
            }
        }
    }

    fun confirmOverCapOverride() {
        val req = _modelConfig.value.overCapRequest ?: return
        _modelConfig.update { it.copy(overCapRequest = null) }
        when {
            req.pendingLoadSpec != null -> {
                viewModelScope.launch {
                    val result = container.inferenceEngine.loadModel(req.pendingLoadSpec)
                    result.onSuccess {
                        refreshTelemetry()
                        postMessage("Override accepted — loaded ${req.modelName}")
                    }.onFailure { err ->
                        postMessage("Load failed: ${err.message}")
                    }
                }
            }

            req.pendingLocalImportPath != null && req.pendingLocalDisplayName != null -> {
                runLocalGgufImport(req.pendingLocalImportPath, req.pendingLocalDisplayName)
            }
        }
    }

    fun dismissOverCapDialog() {
        _modelConfig.update { it.copy(overCapRequest = null) }
    }

    fun unloadModel() {
        viewModelScope.launch {
            container.inferenceEngine.unloadModel()
            refreshTelemetry()
            postMessage("Model unloaded from RAM.")
        }
    }

    fun removeDownloadedModel(modelName: String) {
        viewModelScope.launch {
            val ok = container.inferenceEngine.removeModel(modelName)
            refreshDownloadedModels()
            postMessage(if (ok) "Removed $modelName from cache." else "Could not remove $modelName.")
        }
    }

    fun refreshTelemetry() {
        _hardwareInfo.value = HardwareTelemetry.snapshot(app)
        container.inferenceEngine.refreshMemorySnapshot()
    }

    fun clearMemoryPressureWarning() {
        container.clearMemoryPressureWarning()
    }

    fun consumeSnackbar() {
        _modelConfig.update { it.copy(snackbarMessage = null) }
    }

    private suspend fun refreshDownloadedModels() {
        val list = container.inferenceEngine.listDownloadedModels()
        _modelConfig.update { it.copy(downloadedModels = list) }
    }

    private suspend fun refreshContextPolicyForSelection() {
        val selected = _modelConfig.value.selectedModelName
        val diskPolicy = container.inferenceEngine.inspectModelFootprint(selected)
        val policy = diskPolicy ?: run {
            val presetBytes = ModelCatalog.presets.firstOrNull { it.modelName == selected }?.approxSizeBytes ?: 0L
            MemoryGuardrails.policyForWeightBytes(presetBytes)
        }
        _modelConfig.update { cur ->
            val adjustedCtx = if (cur.contextLength !in policy.minTokens..policy.maxTokens) {
                policy.defaultTokens
            } else {
                cur.contextLength
            }
            container.prefs.contextLength = adjustedCtx
            cur.copy(contextPolicy = policy, contextLength = adjustedCtx)
        }
    }

    private fun queryUriMetadata(uri: Uri): Pair<String, Long> {
        var name = "local-model.gguf"
        var size = 0L
        app.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (nameIdx >= 0) name = cursor.getString(nameIdx) ?: name
                if (sizeIdx >= 0) size = cursor.getLong(sizeIdx)
            }
        }
        return name to size
    }

    private fun postMessage(msg: String) {
        _modelConfig.update { it.copy(snackbarMessage = msg) }
    }
}
