package com.foldharness.app

import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import com.foldharness.app.accessibility.FreefallAccessibilityService
import com.foldharness.app.data.HarnessDatabase
import com.foldharness.app.data.HarnessPreferences
import com.foldharness.app.harness.AgentHarness
import com.foldharness.app.inference.AcceleratorMonitor
import com.foldharness.app.inference.GenieXInferenceEngine
import com.foldharness.app.inference.InferenceEngine
import com.foldharness.app.inference.MemoryPressureSeverity
import com.foldharness.app.inference.MemoryPressureState
import com.foldharness.app.inference.RemoteBrainConfig
import com.foldharness.app.inference.RemoteOpenAiInferenceEngine
import com.foldharness.app.overlay.FreefallOverlayService
import com.foldharness.app.overlay.OverlayBus
import com.foldharness.app.tools.ApprovalMode
import com.foldharness.app.tools.DirectFileWorkspaceBackend
import com.foldharness.app.tools.PhoneStorageScanner
import com.foldharness.app.tools.SafWorkspaceBackend
import com.foldharness.app.tools.SurfacedFolderState
import com.foldharness.app.tools.ToolRegistry
import com.foldharness.app.tools.WorkspaceBackend
import com.foldharness.app.tools.WorkspaceEntry
import com.foldharness.app.voice.FreefallVoiceEngine
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.io.File

/**
 * Application-scoped dependency container shared across `AgentForegroundService`,
 * `FreefallOverlayService`, `FreefallAccessibilityService`, and `MainActivity` / ViewModel.
 *
 * Defaults immediately to real full phone storage (`/storage/emulated/0`) once All-Files Access
 * is granted, surfaces discovered folders interactively inside Freefall, runs local SM8850 NPU
 * inference (with optional LAN PC Freefall / OpenAI-compatible bridge), and auto-summons the
 * floating SkyDive HUD during cross-app phone actions.
 */
class AppContainer(private val appContext: Context) {
    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    val prefs = HarnessPreferences(appContext)
    val database = HarnessDatabase.build(appContext)
    val transactionDao = database.transactionDao()
    val acceleratorMonitor = AcceleratorMonitor(appContext)
    val inferenceEngine = GenieXInferenceEngine(appContext, acceleratorMonitor)

    private val _remoteBrainConfig = MutableStateFlow(prefs.remoteBrainConfig)
    val remoteBrainConfig: StateFlow<RemoteBrainConfig> = _remoteBrainConfig.asStateFlow()

    val remoteEngine = RemoteOpenAiInferenceEngine(configProvider = { _remoteBrainConfig.value })

    fun activeEngine(): InferenceEngine =
        if (_remoteBrainConfig.value.enabled) remoteEngine else inferenceEngine

    private val defaultSandboxDir = File(appContext.filesDir, "workspace").apply {
        mkdirs()
        seedStarterFilesIfEmpty(this)
    }

    private val _workspaceEntries = MutableStateFlow<List<WorkspaceEntry>>(emptyList())
    val workspaceEntries: StateFlow<List<WorkspaceEntry>> = _workspaceEntries.asStateFlow()

    private val _workspaceLabel = MutableStateFlow("")
    val workspaceLabel: StateFlow<String> = _workspaceLabel.asStateFlow()

    private val _workspaceModeLabel = MutableStateFlow("")
    val workspaceModeLabel: StateFlow<String> = _workspaceModeLabel.asStateFlow()

    private val _memoryPressure = MutableStateFlow(MemoryPressureState())
    val memoryPressure: StateFlow<MemoryPressureState> = _memoryPressure.asStateFlow()

    private val _surfacedFolder = MutableStateFlow<SurfacedFolderState?>(null)
    val surfacedFolder: StateFlow<SurfacedFolderState?> = _surfacedFolder.asStateFlow()

    @Volatile
    private var currentWorkspace: WorkspaceBackend = resolveWorkspaceBackend()

    val memory = com.foldharness.app.harness.FreefallMemory(
        storageFile = File(appContext.filesDir, "freefall_memory.json")
    )

    val voiceEngine: FreefallVoiceEngine = FreefallVoiceEngine(
        context = appContext,
        onTranscriptReady = { transcript, latencyMs ->
            harness.appendLog("system", "Voice (${latencyMs}ms): \"$transcript\"")
            appScope.launch {
                harness.runUserTurn(transcript, fromVoice = true)
            }
        }
    ).apply {
        setTtsEnabled(prefs.ttsEnabled)
    }

    val toolRegistry: ToolRegistry = ToolRegistry(
        context = appContext,
        workspaceProvider = { currentWorkspace },
        transactionDao = transactionDao,
        onSpeak = { text -> voiceEngine.speak(text) },
        onSurfaceFolder = { folder -> _surfacedFolder.value = folder },
        searchRootsProvider = {
            if (isAllFilesPermissionGranted()) {
                PhoneStorageScanner.resolveSearchRoots(fallbackRoot = defaultSandboxDir)
            } else {
                listOf(defaultSandboxDir)
            }
        }
    )

    val harness: AgentHarness = AgentHarness(
        engineProvider = { activeEngine() },
        toolRegistry = toolRegistry,
        harnessRulesProvider = { prefs.harnessRules },
        workspaceLabelProvider = {
            val ws = currentWorkspace
            if (isAllFilesPermissionGranted()) {
                "Full Phone Storage (/storage/emulated/0) — Ready for whole-phone find_on_phone & open_folder."
            } else {
                "${ws.displayLabel} (${ws.modeLabel}) — Tip: grant All-Files Storage to search every folder on the phone."
            }
        },
        memory = memory,
        webLookupEnabledProvider = { prefs.webLookupEnabled },
        homeLocationProvider = { prefs.homeLocation },
        userInstructionsProvider = { prefs.userInstructions },
        onWorkspaceMutated = { refreshWorkspaceListing() },
        onSpeakReply = { reply -> voiceEngine.speak(reply) },
        onAutoSummonOverlay = {
            if (Settings.canDrawOverlays(appContext) && !OverlayBus.state.value.isOverlayServiceRunning) {
                FreefallOverlayService.start(appContext)
            }
        },
        onTurnFinished = { voiceEngine.rearmIfHandsFree() },
        initialApprovalMode = ApprovalMode.TURBO
    )

    init {
        refreshWorkspaceListing()
        FreefallAccessibilityService.onPhysicalTouchOverride = {
            voiceEngine.stopSpeaking()
            harness.abortByPhysicalOverride()
        }
    }

    fun updateRemoteBrainConfig(config: RemoteBrainConfig) {
        prefs.remoteBrainConfig = config
        _remoteBrainConfig.value = config
    }

    fun surfaceFolderPath(absolutePath: String): Boolean {
        val dir = File(absolutePath)
        val root = if (isAllFilesPermissionGranted()) Environment.getExternalStorageDirectory() else defaultSandboxDir
        val state = PhoneStorageScanner.inspectFolderForSurface(dir, root) ?: return false
        _surfacedFolder.value = state
        return true
    }

    fun dismissSurfacedFolder() {
        _surfacedFolder.value = null
    }

    fun openSurfacedFolderExternally(absolutePath: String): Result<String> =
        PhoneStorageScanner.openFolderInSystemFiles(appContext, File(absolutePath))

    fun openFileExternally(absolutePath: String): Result<String> =
        PhoneStorageScanner.openFileInNativeApp(appContext, File(absolutePath))

    fun toggleVoiceListening(): Boolean = voiceEngine.toggleListening()

    suspend fun launchOverlayPrompt(prompt: String) {
        harness.runUserTurn(prompt)
    }

    fun activeWorkspace(): WorkspaceBackend = currentWorkspace

    fun setSafWorkspaceUri(uri: Uri) {
        prefs.safTreeUri = uri
        prefs.useAllFilesAccess = false
        currentWorkspace = resolveWorkspaceBackend()
        refreshWorkspaceListing()
    }

    fun setUseAllFilesAccess(enabled: Boolean) {
        prefs.useAllFilesAccess = enabled
        currentWorkspace = resolveWorkspaceBackend()
        refreshWorkspaceListing()
    }

    fun isAllFilesPermissionGranted(): Boolean = runCatching {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Environment.isExternalStorageManager()
        } else {
            true
        }
    }.getOrDefault(false)

    fun refreshWorkspaceListing(relativePath: String = "") {
        currentWorkspace = resolveWorkspaceBackend()
        val ws = currentWorkspace
        _workspaceLabel.value = ws.displayLabel
        _workspaceModeLabel.value = ws.modeLabel
        appScope.launch(Dispatchers.IO) {
            _workspaceEntries.value = runCatching {
                ws.listDir(relativePath, recursive = false)
            }.getOrDefault(emptyList())
        }
    }

    fun reportMemoryPressure(
        severity: MemoryPressureSeverity,
        trimLevel: Int,
        trimmedCount: Int,
        message: String
    ) {
        inferenceEngine.refreshMemorySnapshot()
        _memoryPressure.update { prev ->
            prev.copy(
                severity = severity,
                lastTrimLevel = trimLevel,
                warningMessage = message,
                lastTrimTimestampMs = System.currentTimeMillis(),
                totalTrimmedTurns = prev.totalTrimmedTurns + trimmedCount
            )
        }
    }

    fun clearMemoryPressureWarning() {
        _memoryPressure.update {
            it.copy(severity = MemoryPressureSeverity.NOMINAL, warningMessage = null)
        }
    }

    private fun resolveWorkspaceBackend(): WorkspaceBackend {
        // Automatically mount real full phone storage (/storage/emulated/0) whenever granted!
        if (isAllFilesPermissionGranted() && prefs.useAllFilesAccess) {
            val externalRoot = runCatching { Environment.getExternalStorageDirectory() }.getOrNull()
            if (externalRoot != null && externalRoot.exists()) {
                return DirectFileWorkspaceBackend(
                    rootDir = externalRoot,
                    context = appContext,
                    displayLabel = "Phone Storage (/sdcard)",
                    modeLabel = "FULL_STORAGE"
                )
            }
        }
        val safUri = prefs.safTreeUri
        if (safUri != null) {
            return SafWorkspaceBackend(appContext, safUri)
        }
        return DirectFileWorkspaceBackend(
            rootDir = defaultSandboxDir,
            context = appContext,
            displayLabel = "App Sandbox",
            modeLabel = "Built-in Sandbox"
        )
    }

    private fun seedStarterFilesIfEmpty(dir: File) {
        if (dir.listFiles()?.isNotEmpty() == true) return
        File(dir, "readme.txt").writeText(
            "Welcome to Freefall Mobile!\nGrant All-Files Storage to search every folder on your phone (ROMs, Downloads, DCIM, Documents) by voice.\n"
        )
        File(dir, "invoice_dec_2026.txt").writeText(
            "Vendor: Cloud Coffee Roasters\nAmount: $42.50\nDate: 2026-12-24\nCategory: Receipts\n"
        )
        File(dir, "meeting_notes.md").writeText(
            "# Q1 Roadmap Sync\n- Ship Freefall SkyDive on Z Fold 8 Ultra\n- Owner: Alex\n- Target: January 15\n"
        )
    }
}
