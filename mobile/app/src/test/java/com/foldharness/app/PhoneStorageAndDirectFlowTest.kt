package com.foldharness.app

import android.content.Context
import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.UiRect
import com.foldharness.app.harness.AgentHarness
import com.foldharness.app.harness.AndroidDirectExecutor
import com.foldharness.app.inference.DownloadProgressEvent
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.EngineStreamEvent
import com.foldharness.app.inference.GenerationParams
import com.foldharness.app.inference.InferenceEngine
import com.foldharness.app.inference.InferenceMessage
import com.foldharness.app.inference.ModelLoadSpec
import com.foldharness.app.inference.ModelPullRequest
import com.foldharness.app.inference.ProfilingMetrics
import com.foldharness.app.inference.RemoteBrainConfig
import com.foldharness.app.inference.RemoteOpenAiInferenceEngine
import com.foldharness.app.tools.DirectFileWorkspaceBackend
import com.foldharness.app.tools.PhoneStorageScanner
import com.foldharness.app.tools.SurfacedFolderState
import com.foldharness.app.tools.ToolRegistry
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class PhoneStorageAndDirectFlowTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun findsNestedRomsFolderAcrossPhoneAndOpensItOnFollowUp() = runTest {
        val fakePhoneRoot = tempFolder.newFolder("emulated_0")
        File(fakePhoneRoot, "Download").mkdirs()
        File(fakePhoneRoot, "DCIM/Camera").mkdirs()
        val romsDir = File(fakePhoneRoot, "Games/Emulation/ROMs").apply { mkdirs() }
        File(romsDir, "zelda_totk.nsp").writeText("rom-bytes-1")
        File(romsDir, "mario_kart.xci").writeText("rom-bytes-2")
        File(romsDir, "GBA").mkdirs()
        File(romsDir, "GBA/pokemon_emerald.gba").writeText("rom-bytes-3")

        val surfacedHistory = mutableListOf<SurfacedFolderState>()
        val spokenReplies = mutableListOf<String>()

        val backend = DirectFileWorkspaceBackend(fakePhoneRoot)
        val registry = ToolRegistry(
            context = null,
            workspaceProvider = { backend },
            onSurfaceFolder = { surfacedHistory.add(it) },
            searchRootsProvider = { listOf(fakePhoneRoot) }
        )

        val harness = AgentHarness(
            engine = NoOpEngine(),
            toolRegistry = registry,
            harnessRulesProvider = { "rules" },
            workspaceLabelProvider = { "Phone Storage" },
            onSpeakReply = { spokenReplies.add(it) }
        )

        // Turn 1: User asks Freefall to look through all folders on their phone for their ROMs folder
        harness.runUserTurn("Go into my folders and look for my ROMs folder")

        assertTrue("Expected ROMs folder match", registry.lastFoundMatches.isNotEmpty())
        assertEquals("ROMs", registry.lastFoundMatches.first().name)
        assertTrue(registry.lastFoundMatches.first().isDirectory)
        assertEquals(1, surfacedHistory.size)
        assertEquals("ROMs", surfacedHistory.last().title)
        assertEquals(3, surfacedHistory.last().entries.size)
        assertTrue(spokenReplies.last().contains("ROMs", ignoreCase = true))

        // Turn 2: User follows up naturally with "Open that up for me"
        harness.runUserTurn("Open that up for me")

        assertEquals(2, surfacedHistory.size)
        assertEquals("ROMs", surfacedHistory.last().title)
        assertTrue(surfacedHistory.last().entries.any { it.name == "zelda_totk.nsp" })
        assertTrue(spokenReplies.last().contains("Opened your ROMs folder", ignoreCase = true))
    }

    @Test
    fun directExecutorResolvesAppLaunchScrollNavAndLiveScreenTap() {
        val snap = AndroidUiSnapshot(
            packageName = "com.android.settings",
            windowTitle = "Settings",
            screenWidth = 1080,
            screenHeight = 2400,
            elements = listOf(
                AndroidUiElement(1, "btn", "Search settings", "search_bar", UiRect(50, 100, 1000, 220), clickable = true),
                AndroidUiElement(2, "input", "Query", "search_input", UiRect(50, 260, 1000, 380), editable = true)
            ),
            visibleText = "Settings | Search settings"
        )

        val openApp = AndroidDirectExecutor.resolve("Open RetroArch", emptyList(), snap)
        assertNotNull(openApp)
        assertEquals("open_app", openApp!!.toolName)
        assertEquals("RetroArch", (openApp.arguments["app_name"] as? JsonPrimitive)?.contentOrNull)

        val scroll = AndroidDirectExecutor.resolve("scroll down", emptyList(), snap)
        assertEquals("scroll_screen", scroll?.toolName)

        val back = AndroidDirectExecutor.resolve("go back", emptyList(), snap)
        assertEquals("press_nav", back?.toolName)

        val tap = AndroidDirectExecutor.resolve("tap Search settings", emptyList(), snap)
        assertEquals("tap_id", tap?.toolName)
        assertEquals(1, (tap?.arguments?.get("id") as? JsonPrimitive)?.intOrNull)

        val type = AndroidDirectExecutor.resolve("type Display into Query", emptyList(), snap)
        assertEquals("type_id", type?.toolName)
        assertEquals(2, (type?.arguments?.get("id") as? JsonPrimitive)?.intOrNull)

        val searchScreen = AndroidDirectExecutor.resolve("search settings for bluetooth", emptyList(), snap)
        assertEquals("type_id", searchScreen?.toolName)
        assertEquals("bluetooth", (searchScreen?.arguments?.get("text") as? JsonPrimitive)?.contentOrNull)
        assertEquals("true", (searchScreen?.arguments?.get("enter") as? JsonPrimitive)?.contentOrNull)

        val wifiSettings = AndroidDirectExecutor.resolve("open wifi settings", emptyList(), snap)
        assertEquals("open_settings", wifiSettings?.toolName)
        assertEquals("wifi", (wifiSettings?.arguments?.get("section") as? JsonPrimitive)?.contentOrNull)

        val alarm = AndroidDirectExecutor.resolve("set an alarm for 6:45 pm called Gym", emptyList(), snap)
        assertEquals("set_alarm", alarm?.toolName)
        assertEquals(18, (alarm?.arguments?.get("hour") as? JsonPrimitive)?.intOrNull)
        assertEquals(45, (alarm?.arguments?.get("minute") as? JsonPrimitive)?.intOrNull)
        assertEquals("Gym", (alarm?.arguments?.get("message") as? JsonPrimitive)?.contentOrNull)

        val chromeUrl = AndroidDirectExecutor.resolve("open chrome and go to youtube.com", emptyList(), snap)
        assertEquals("open_url", chromeUrl?.toolName)
        assertEquals("youtube.com", (chromeUrl?.arguments?.get("url") as? JsonPrimitive)?.contentOrNull)

        val ytSearch = AndroidDirectExecutor.resolve("search youtube for zelda totk", emptyList(), snap)
        assertEquals("open_url", ytSearch?.toolName)
        assertTrue((ytSearch?.arguments?.get("url") as? JsonPrimitive)?.contentOrNull?.contains("youtube.com/results?search_query=") == true)
    }

    @Test
    fun remoteOpenAiEngineParsesLlamaServerSseDelta() {
        val engine = RemoteOpenAiInferenceEngine { RemoteBrainConfig(enabled = true) }
        val delta = engine.parseSseDelta("""{"choices":[{"index":0,"delta":{"content":"{\"op\":\"tap_id\",\"id\":3}"}}]}""")
        assertEquals("""{"op":"tap_id","id":3}""", delta)
    }

    @Test
    fun phoneStorageScannerFuzzyMatchesSingularAndPlural() {
        val root = tempFolder.newFolder("phone_fuzzy")
        File(root, "My_ROMs").mkdirs()
        val matches = PhoneStorageScanner.search("rom folder", listOf(root), preferFolders = true)
        assertTrue(matches.isNotEmpty())
        assertEquals("My_ROMs", matches.first().name)
    }

    private class NoOpEngine : InferenceEngine {
        override val status: StateFlow<EngineStatus> = MutableStateFlow(EngineStatus.Idle)
        override val lastMetrics: StateFlow<ProfilingMetrics> = MutableStateFlow(ProfilingMetrics())
        override suspend fun ensureInitialized(context: Context): Result<Unit> = Result.success(Unit)
        override fun pullModel(request: ModelPullRequest): Flow<DownloadProgressEvent> = flow {}
        override fun importLocalGguf(localPath: String, displayName: String): Flow<DownloadProgressEvent> = flow {}
        override suspend fun listDownloadedModels(): List<String> = emptyList()
        override suspend fun removeModel(modelName: String): Boolean = false
        override suspend fun loadModel(spec: ModelLoadSpec): Result<Unit> = Result.success(Unit)
        override suspend fun unloadModel() = Unit
        override suspend fun stopGeneration() = Unit
        override suspend fun resetContext() = Unit
        override fun generateStream(messages: List<InferenceMessage>, params: GenerationParams): Flow<EngineStreamEvent> = flow {
            emit(EngineStreamEvent.Token("Fallback"))
            emit(EngineStreamEvent.Completed(ProfilingMetrics()))
        }
    }
}
