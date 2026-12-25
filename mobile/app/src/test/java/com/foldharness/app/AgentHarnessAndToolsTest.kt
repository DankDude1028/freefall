package com.foldharness.app

import android.content.Context
import com.foldharness.app.data.TransactionEntity
import com.foldharness.app.harness.AgentHarness
import com.foldharness.app.harness.ToolCallParser
import com.foldharness.app.inference.DownloadProgressEvent
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.EngineStreamEvent
import com.foldharness.app.inference.GenerationParams
import com.foldharness.app.inference.InferenceEngine
import com.foldharness.app.inference.InferenceMessage
import com.foldharness.app.inference.ModelLoadSpec
import com.foldharness.app.inference.ModelPullRequest
import com.foldharness.app.inference.ProfilingMetrics
import com.foldharness.app.tools.DirectFileWorkspaceBackend
import com.foldharness.app.tools.PathSanitizer
import com.foldharness.app.tools.ToolRegistry
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class AgentHarnessAndToolsTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun parserHandlesStopWordTruncatedToolCall() {
        val truncated = """I will move the file now.
<tool_call>{"name": "move_file", "arguments": {"source": "invoice.txt", "destination": "Finance"}}"""
        val parsed = ToolCallParser.parse(truncated)
        assertNotNull(parsed)
        assertEquals("move_file", parsed!!.name)
        assertEquals("I will move the file now.", parsed.preambleText)
        assertTrue(parsed.arguments.containsKey("source"))
    }

    @Test(expected = SecurityException::class)
    fun pathSanitizerBlocksTraversalEscape() {
        PathSanitizer.normalize("../../etc/passwd")
    }

    @Test
    fun pathSanitizerWithinRootAcceptsGrantedStoragePathsAndBlocksOutsideRoot() {
        assertEquals(
            "Downloads/invoice.txt",
            PathSanitizer.normalizeWithinRoot("/storage/emulated/0/Downloads/invoice.txt", "/storage/emulated/0")
        )
        assertEquals(
            "ROMs/GBA",
            PathSanitizer.normalizeWithinRoot("/sdcard/ROMs/GBA", "/storage/emulated/0")
        )
        var blocked = false
        try {
            PathSanitizer.normalizeWithinRoot("/etc/passwd", "/storage/emulated/0")
        } catch (_: SecurityException) {
            blocked = true
        }
        assertTrue("Expected /etc/passwd outside root to be blocked", blocked)
    }

    @Test
    fun reactLoopExecutesCreateFolderAndMoveFileEndToEnd() = runTest {
        val root = tempFolder.newFolder("ws")
        File(root, "invoice.txt").writeText("Total: $42.50")

        val backend = DirectFileWorkspaceBackend(root)
        val registry = ToolRegistry(context = null, workspaceProvider = { backend })
        val scriptedEngine = ScriptedInferenceEngine(
            listOf(
                """<tool_call>{"name":"create_folder","arguments":{"path":"Finance"}}""",
                """<tool_call>{"name":"move_file","arguments":{"source":"invoice.txt","destination":"Finance"}}""",
                "Done! Moved invoice.txt into Finance/invoice.txt."
            )
        )

        val harness = AgentHarness(
            engine = scriptedEngine,
            toolRegistry = registry,
            harnessRulesProvider = { "Test rules" },
            workspaceLabelProvider = { "TestWS" }
        )
        harness.setAutoApproveWorkspaceWrites(true)
        harness.runUserTurn("Put invoice.txt into Finance folder")

        assertFalse(File(root, "invoice.txt").exists())
        assertTrue(File(root, "Finance/invoice.txt").exists())
        assertEquals("Total: $42.50", File(root, "Finance/invoice.txt").readText())
        assertEquals(2, harness.traceEntries.value.size)
        assertTrue(harness.chatItems.value.last().text.contains("Finance/invoice.txt"))
    }

    @Test
    fun approvalModesEnforceSafeAutoAndTurboPolicies() {
        val root = tempFolder.newFolder("ws_policy")
        val registry = ToolRegistry(context = null, workspaceProvider = { DirectFileWorkspaceBackend(root) })

        assertFalse(registry.requiresApproval("list_dir", com.foldharness.app.tools.ApprovalMode.SAFE))
        assertTrue(registry.requiresApproval("move_file", com.foldharness.app.tools.ApprovalMode.SAFE))
        assertFalse(registry.requiresApproval("move_file", com.foldharness.app.tools.ApprovalMode.AUTO_WRITES))
        assertTrue(registry.requiresApproval("set_alarm", com.foldharness.app.tools.ApprovalMode.AUTO_WRITES))

        // TURBO mode auto-runs workspace writes AND system intents, while keeping delete_file gated
        assertFalse(registry.requiresApproval("move_file", com.foldharness.app.tools.ApprovalMode.TURBO))
        assertFalse(registry.requiresApproval("set_alarm", com.foldharness.app.tools.ApprovalMode.TURBO))
        assertTrue(registry.requiresApproval("delete_file", com.foldharness.app.tools.ApprovalMode.TURBO))
        assertEquals(12, com.foldharness.app.tools.ApprovalMode.TURBO.maxSteps)
    }

    @Test
    fun oneTapUndoRevertsMoveFile() = runTest {
        val root = tempFolder.newFolder("ws_undo")
        File(root, "doc.md").writeText("# Hello")
        File(root, "Archive").mkdirs()

        val backend = DirectFileWorkspaceBackend(root)
        val registry = ToolRegistry(context = null, workspaceProvider = { backend })

        val exec = registry.execute(
            "move_file",
            buildJsonObject {
                put("source", "doc.md")
                put("destination", "Archive")
            }
        )
        assertTrue(exec.success)
        assertTrue(File(root, "Archive/doc.md").exists())
        assertFalse(File(root, "doc.md").exists())

        val meta = requireNotNull(exec.undoMetadata)
        val tx = TransactionEntity(
            id = 1L,
            toolName = "move_file",
            argsJson = "{}",
            resultSummary = exec.humanSummary,
            success = true,
            undoActionType = meta.actionType,
            undoSourcePath = meta.sourcePath,
            undoTargetPath = meta.targetPath
        )

        val undoResult = registry.executeUndo(tx)
        assertTrue(undoResult.isSuccess)
        assertTrue(File(root, "doc.md").exists())
        assertFalse(File(root, "Archive/doc.md").exists())
    }

    @Test
    fun memoryPressureTrimsOldestNonSystemTurns() = runTest {
        val root = tempFolder.newFolder("ws_trim")
        val registry = ToolRegistry(context = null, workspaceProvider = { DirectFileWorkspaceBackend(root) })
        val engine = ScriptedInferenceEngine(listOf("r1", "r2", "r3", "r4", "r5"))
        val harness = AgentHarness(engine, registry, { "rules" }, { "ws" })

        repeat(5) { idx -> harness.runUserTurn("msg $idx") }
        val trimmed = harness.trimOldestNonSystemTurns(keepRecentTurns = 2)
        assertTrue(trimmed > 0)
    }

    private class ScriptedInferenceEngine(
        private val responses: List<String>
    ) : InferenceEngine {
        private var cursor = 0
        override val status: StateFlow<EngineStatus> = MutableStateFlow(EngineStatus.Idle)
        override val lastMetrics: StateFlow<ProfilingMetrics> = MutableStateFlow(ProfilingMetrics())

        override suspend fun ensureInitialized(context: Context): Result<Unit> = Result.success(Unit)
        override fun pullModel(request: ModelPullRequest): Flow<DownloadProgressEvent> = flow {}
        override fun importLocalGguf(localPath: String, displayName: String): Flow<DownloadProgressEvent> = flow {}
        override suspend fun listDownloadedModels(): List<String> = emptyList()
        override suspend fun removeModel(modelName: String): Boolean = true
        override suspend fun loadModel(spec: ModelLoadSpec): Result<Unit> = Result.success(Unit)
        override suspend fun unloadModel() = Unit
        override suspend fun stopGeneration() = Unit
        override suspend fun resetContext() = Unit

        override fun generateStream(
            messages: List<InferenceMessage>,
            params: GenerationParams
        ): Flow<EngineStreamEvent> = flow {
            val reply = responses.getOrElse(cursor++) { "done" }
            emit(EngineStreamEvent.Token(reply))
            emit(EngineStreamEvent.Completed(ProfilingMetrics()))
        }
    }
}
