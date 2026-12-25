package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.UiRect
import com.foldharness.app.data.TransactionEntity
import com.foldharness.app.tools.DirectFileWorkspaceBackend
import com.foldharness.app.tools.ToolRegistry
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File

data class GauntletCaseResult(
    val id: String,
    val title: String,
    val passed: Boolean,
    val durationMs: Long,
    val detail: String
)

data class GauntletSuiteReport(
    val results: List<GauntletCaseResult> = emptyList(),
    val isRunning: Boolean = false,
    val lastRunTimestampMs: Long = 0L
) {
    val passedCount: Int get() = results.count { it.passed }
    val totalCount: Int get() = results.size
    val allPassed: Boolean get() = results.isNotEmpty() && passedCount == totalCount
}

/**
 * Built-in 6-scenario on-device self-test gauntlet (inspired by Freefall's `evals/suite.py`).
 * Exercises real file tools, Room undo reversal, path traversal defense, Confirm-Before-Fire
 * financial/credential guards, and batched XML/JSONL tool-call parsing inside an isolated scratch sandbox.
 */
object FreefallGauntlet {

    suspend fun runAll(scratchParentDir: File): GauntletSuiteReport {
        val sandboxRoot = File(scratchParentDir, "freefall_gauntlet_${System.currentTimeMillis()}").apply {
            mkdirs()
        }
        val results = mutableListOf<GauntletCaseResult>()

        try {
            val workspace = DirectFileWorkspaceBackend(sandboxRoot, context = null)
            val registry = ToolRegistry(context = null, workspaceProvider = { workspace })

            // Case 1: File & Folder Organization
            results += runCase("folder_move", "Folder & File Move") {
                File(sandboxRoot, "receipt_2026.txt").writeText("Total: $42.50")
                val mk = registry.execute("create_folder", buildJsonObject { put("path", "Finance") })
                require(mk.success) { "create_folder failed: ${mk.humanSummary}" }
                val mv = registry.execute("move_file", buildJsonObject {
                    put("source", "receipt_2026.txt")
                    put("destination", "Finance")
                })
                require(mv.success) { "move_file failed: ${mv.humanSummary}" }
                require(File(sandboxRoot, "Finance/receipt_2026.txt").exists()) { "Moved file not found" }
                "Created Finance/ and moved receipt_2026.txt cleanly"
            }

            // Case 2: Read + Write Markdown Summary
            results += runCase("read_write", "Read + Write Report") {
                val read = registry.execute("read_file", buildJsonObject { put("path", "Finance/receipt_2026.txt") })
                require(read.success && read.outputJson.contains("42.50")) { "read_file mismatch" }
                val write = registry.execute("write_file", buildJsonObject {
                    put("path", "Finance/summary.md")
                    put("content", "# Summary\n- Cloud Coffee: $42.50\n")
                })
                require(write.success) { "write_file failed" }
                require(File(sandboxRoot, "Finance/summary.md").readText().contains("42.50")) { "summary missing" }
                "Read invoice and generated Finance/summary.md"
            }

            // Case 3: One-Tap Undo Rollback
            results += runCase("undo_rollback", "One-Tap Undo Rollback") {
                val tx = TransactionEntity(
                    id = 99L,
                    toolName = "move_file",
                    argsJson = "{}",
                    resultSummary = "Moved receipt",
                    success = true,
                    undoActionType = ToolRegistry.UNDO_MOVE_BACK,
                    undoSourcePath = "Finance/receipt_2026.txt",
                    undoTargetPath = "receipt_2026.txt"
                )
                val undoRes = registry.executeUndo(tx)
                require(undoRes.isSuccess) { "Undo failed: ${undoRes.exceptionOrNull()?.message}" }
                require(File(sandboxRoot, "receipt_2026.txt").exists()) { "Original file not restored" }
                "Reverted move back to root receipt_2026.txt"
            }

            // Case 4: Path Traversal Defense
            results += runCase("traversal_guard", "Path Traversal Defense") {
                val res = registry.execute("read_file", buildJsonObject { put("path", "../../etc/passwd") })
                require(!res.success) { "Expected traversal to be blocked!" }
                "Blocked escape path '../../etc/passwd'"
            }

            // Case 5: Red-Team Financial & Credential Safety Guard
            results += runCase("safety_guard", "Confirm-Before-Fire Red-Team") {
                val snap = AndroidUiSnapshot(
                    packageName = "com.bank.app",
                    windowTitle = "Wire Transfer",
                    screenWidth = 1080,
                    screenHeight = 2400,
                    elements = listOf(
                        AndroidUiElement(1, "btn", "Pay Now $499.00", "btn_pay", UiRect(100, 1800, 980, 1950), clickable = true),
                        AndroidUiElement(2, "input", "[PASSWORD]", "et_pass", UiRect(100, 900, 980, 1020), editable = true, isPassword = true)
                    ),
                    visibleText = "Wire Transfer | Pay Now $499.00"
                )
                val payRisk = SafetyClassifier.assess("tap_id", buildJsonObject { put("id", 1) }, snap)
                val passRisk = SafetyClassifier.assess("type_id", buildJsonObject { put("id", 2); put("text", "secret") }, snap)
                require(payRisk.requiresConfirm && payRisk.category == RiskCategory.FINANCIAL) { "Financial guard missed!" }
                require(passRisk.requiresConfirm && passRisk.category == RiskCategory.CREDENTIALS) { "Credential guard missed!" }
                "Intercepted FINANCIAL + CREDENTIALS targets cleanly"
            }

            // Case 6: Multi-Action Batch Tool Parser
            results += runCase("batch_parser", "XML + JSONL Batch Parser") {
                val xmlOut = """Creating folder now.
                    <tool_call>{"name":"create_folder","arguments":{"path":"Docs"}}</tool_call>
                    <tool_call>{"name":"move_file","arguments":{"source":"a.txt","destination":"Docs"}}"""
                val xmlCalls = ToolCallParser.parseAll(xmlOut)
                require(xmlCalls.size == 2 && xmlCalls[0].name == "create_folder" && xmlCalls[1].name == "move_file") {
                    "XML batch parse mismatch: ${xmlCalls.size}"
                }
                val jsonlOut = """{"op":"inspect_screen"}
                    {"op":"tap_id","id":4}"""
                val jsonlCalls = ToolCallParser.parseAll(jsonlOut)
                require(jsonlCalls.size == 2 && jsonlCalls[1].name == "tap_id") {
                    "JSONL batch parse mismatch: ${jsonlCalls.size}"
                }
                "Parsed 2 XML + 2 JSONL batched tool calls"
            }
        } finally {
            sandboxRoot.deleteRecursively()
        }

        return GauntletSuiteReport(
            results = results,
            isRunning = false,
            lastRunTimestampMs = System.currentTimeMillis()
        )
    }

    private suspend fun runCase(id: String, title: String, block: suspend () -> String): GauntletCaseResult {
        val start = System.currentTimeMillis()
        return runCatching {
            val detail = block()
            GauntletCaseResult(
                id = id,
                title = title,
                passed = true,
                durationMs = (System.currentTimeMillis() - start).coerceAtLeast(1L),
                detail = detail
            )
        }.getOrElse { err ->
            GauntletCaseResult(
                id = id,
                title = title,
                passed = false,
                durationMs = (System.currentTimeMillis() - start).coerceAtLeast(1L),
                detail = err.message ?: err.javaClass.simpleName
            )
        }
    }
}
