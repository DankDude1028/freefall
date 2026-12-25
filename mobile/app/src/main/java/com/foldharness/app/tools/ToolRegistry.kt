package com.foldharness.app.tools

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.AlarmClock
import android.provider.Settings
import com.foldharness.app.accessibility.FreefallAccessibilityService
import com.foldharness.app.accessibility.UiRect
import com.foldharness.app.data.TransactionDao
import com.foldharness.app.data.TransactionEntity
import com.foldharness.app.overlay.COLOR_CYAN
import com.foldharness.app.overlay.COLOR_EMERALD
import com.foldharness.app.overlay.COLOR_TEAL
import com.foldharness.app.overlay.OverlayBus
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import java.io.File
import java.util.Locale

enum class ToolCategory {
    READ_ONLY,
    WORKSPACE_MUTATION,
    DESTRUCTIVE_MUTATION,
    SYSTEM_INTENT,
    UI_ACTION
}

enum class ApprovalMode(val label: String, val shortLabel: String, val maxSteps: Int) {
    SAFE("Safe Mode", "SAFE", 8),
    AUTO_WRITES("Auto Writes", "AUTO", 8),
    TURBO("Turbo Mode", "TURBO", 12)
}

data class ToolDescriptor(
    val name: String,
    val category: ToolCategory,
    val description: String,
    val argsSpec: String
)

data class UndoMetadata(
    val actionType: String,
    val sourcePath: String? = null,
    val targetPath: String? = null,
    val backupContent: String? = null
)

data class ToolExecutionResult(
    val toolName: String,
    val success: Boolean,
    val outputJson: String,
    val humanSummary: String,
    val undoMetadata: UndoMetadata? = null,
    val transactionId: Long? = null
)

/**
 * Real Android ToolRegistry executing 25 on-device tools across 5 categories:
 *  - Read-only (auto-run): list_dir, find_files, read_file, file_info, read_clipboard, inspect_screen, annotate_screen, say
 *  - Mutating workspace tools: create_folder, move_file, copy_file, rename_file, write_file
 *  - Destructive tools (always guarded): delete_file
 *  - Android system intents & clipboard: create_note, open_app, open_url, share_file, set_alarm, set_clipboard
 *  - Cross-app UI Automation (via FreefallAccessibilityService + Skydive+ OverlayBus):
 *      tap_id, tap_xy, type_id, scroll_screen, drag_screen, press_nav
 */
class ToolRegistry(
    private val context: Context?,
    private val workspaceProvider: () -> WorkspaceBackend,
    private val transactionDao: TransactionDao? = null,
    private val onSpeak: (String) -> Unit = {},
    private val onSurfaceFolder: (SurfacedFolderState) -> Unit = {},
    private val searchRootsProvider: () -> List<File> = { PhoneStorageScanner.resolveSearchRoots() }
) {
    private val json = Json { prettyPrint = false; ignoreUnknownKeys = true }

    @Volatile
    var lastFoundMatches: List<StorageMatch> = emptyList()
        private set

    val descriptors: List<ToolDescriptor> = listOf(
        // Whole-phone storage discovery & direct opening (Freefall Android flagship tools)
        ToolDescriptor(
            name = "find_on_phone",
            category = ToolCategory.READ_ONLY,
            description = "Deeply search EVERY folder and file across the entire phone storage (/storage/emulated/0 and SD cards) by fuzzy name (e.g. 'ROMs', 'Downloads', 'invoice').",
            argsSpec = """{"query": "folder or filename", "folders_only": false}"""
        ),
        ToolDescriptor(
            name = "open_folder",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Surface a phone folder interactively inside Freefall (and optionally launch Samsung My Files / Android Files app).",
            argsSpec = """{"path": "absolute or relative folder path (optional: defaults to last found folder)", "launch_files_app": false}"""
        ),
        ToolDescriptor(
            name = "open_file",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Open any file on the phone in its native Android app (emulator, viewer, player, editor).",
            argsSpec = """{"path": "absolute or relative file path"}"""
        ),

        // Read-only workspace tools
        ToolDescriptor(
            name = "list_dir",
            category = ToolCategory.READ_ONLY,
            description = "List files and folders inside a workspace directory.",
            argsSpec = """{"path": "optional relative dir, default \"\"", "recursive": false}"""
        ),
        ToolDescriptor(
            name = "find_files",
            category = ToolCategory.READ_ONLY,
            description = "Find files matching a substring or glob pattern (e.g. \"*.pdf\" or \"invoice\").",
            argsSpec = """{"query": "filename or glob", "path": "optional start dir"}"""
        ),
        ToolDescriptor(
            name = "read_file",
            category = ToolCategory.READ_ONLY,
            description = "Read UTF-8 text content of a file in the workspace.",
            argsSpec = """{"path": "relative file path", "max_chars": 16000}"""
        ),
        ToolDescriptor(
            name = "file_info",
            category = ToolCategory.READ_ONLY,
            description = "Get size, type, MIME type, and modified timestamp for a path.",
            argsSpec = """{"path": "relative path"}"""
        ),

        // Mutating workspace tools
        ToolDescriptor(
            name = "create_folder",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Create a folder (and any missing parent directories) in the workspace.",
            argsSpec = """{"path": "relative folder path"}"""
        ),
        ToolDescriptor(
            name = "move_file",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Move a file or folder into another folder or destination path.",
            argsSpec = """{"source": "relative source path", "destination": "target folder or full path"}"""
        ),
        ToolDescriptor(
            name = "copy_file",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Copy a file or folder to a destination folder or path.",
            argsSpec = """{"source": "relative source path", "destination": "target folder or full path"}"""
        ),
        ToolDescriptor(
            name = "rename_file",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Rename a file or folder in place.",
            argsSpec = """{"path": "relative source path", "new_name": "new filename without slashes"}"""
        ),
        ToolDescriptor(
            name = "write_file",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Create or overwrite a UTF-8 text file in the workspace.",
            argsSpec = """{"path": "relative file path", "content": "text content"}"""
        ),
        ToolDescriptor(
            name = "delete_file",
            category = ToolCategory.DESTRUCTIVE_MUTATION,
            description = "Delete a file or folder from the workspace (always requires confirmation).",
            argsSpec = """{"path": "relative path to delete"}"""
        ),

        // Android system intents & clipboard
        ToolDescriptor(
            name = "create_note",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Create a note via Android note intent (and save backup in Notes/).",
            argsSpec = """{"title": "note title", "text": "note body"}"""
        ),
        ToolDescriptor(
            name = "open_app",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Launch an installed Android app by name or package id.",
            argsSpec = """{"app_name": "app display name or package"}"""
        ),
        ToolDescriptor(
            name = "open_url",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Open an https/http URL in the user's Android browser.",
            argsSpec = """{"url": "https://..."}"""
        ),
        ToolDescriptor(
            name = "share_file",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Open the Android Share sheet for a workspace file.",
            argsSpec = """{"path": "relative file path", "mime_type": "optional mime"}"""
        ),
        ToolDescriptor(
            name = "set_alarm",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Set an Android clock alarm using AlarmClock intent.",
            argsSpec = """{"hour": 7, "minute": 30, "message": "optional alarm label"}"""
        ),
        ToolDescriptor(
            name = "read_clipboard",
            category = ToolCategory.READ_ONLY,
            description = "Read current plain text from the Android clipboard.",
            argsSpec = """{}"""
        ),
        ToolDescriptor(
            name = "set_clipboard",
            category = ToolCategory.WORKSPACE_MUTATION,
            description = "Copy text into the Android clipboard.",
            argsSpec = """{"text": "text to copy"}"""
        ),

        // Cross-app Freefall UIA Accessibility & Skydive+ Overlay tools
        ToolDescriptor(
            name = "inspect_screen",
            category = ToolCategory.READ_ONLY,
            description = "Inspect the active Android screen via AccessibilityService and return numbered interactive UI elements.",
            argsSpec = """{"capture_screenshot": false}"""
        ),
        ToolDescriptor(
            name = "tap_id",
            category = ToolCategory.UI_ACTION,
            description = "Tap an interactive UI element by its #id from the last inspect_screen snapshot.",
            argsSpec = """{"id": 1, "long_press": false}"""
        ),
        ToolDescriptor(
            name = "tap_xy",
            category = ToolCategory.UI_ACTION,
            description = "Tap normalized screen coordinates x,y in 0..1000 space.",
            argsSpec = """{"x": 500, "y": 500, "long_press": false}"""
        ),
        ToolDescriptor(
            name = "type_id",
            category = ToolCategory.UI_ACTION,
            description = "Focus and type text into an editable UI element by its #id.",
            argsSpec = """{"id": 2, "text": "hello", "clear": true}"""
        ),
        ToolDescriptor(
            name = "scroll_screen",
            category = ToolCategory.UI_ACTION,
            description = "Scroll the current screen up, down, left, or right.",
            argsSpec = """{"direction": "down|up|left|right"}"""
        ),
        ToolDescriptor(
            name = "drag_screen",
            category = ToolCategory.UI_ACTION,
            description = "Drag/swipe from normalized (x1,y1) to (x2,y2) in 0..1000 coordinates.",
            argsSpec = """{"x1": 500, "y1": 750, "x2": 500, "y2": 250}"""
        ),
        ToolDescriptor(
            name = "press_nav",
            category = ToolCategory.UI_ACTION,
            description = "Press an Android system navigation action (back, home, recents, notifications, quick_settings).",
            argsSpec = """{"action": "back|home|recents|notifications|quick_settings"}"""
        ),
        ToolDescriptor(
            name = "annotate_screen",
            category = ToolCategory.READ_ONLY,
            description = "Draw a glowing HUD annotation (box, circle, arrow) on the Skydive+ overlay in 0..1000 coords.",
            argsSpec = """{"shape": "box|circle|arrow", "x1": 100, "y1": 200, "x2": 900, "y2": 400, "text": "label"}"""
        ),
        ToolDescriptor(
            name = "open_settings",
            category = ToolCategory.SYSTEM_INTENT,
            description = "Directly open an Android Settings panel (wifi, bluetooth, display, battery, sound, apps, storage, accessibility, airplane, location, notifications, main).",
            argsSpec = """{"section": "wifi|bluetooth|display|battery|sound|apps|storage|accessibility|airplane|location|notifications|main"}"""
        ),
        ToolDescriptor(
            name = "tap_text",
            category = ToolCategory.UI_ACTION,
            description = "Tap a visible interactive UI control on screen by its exact/partial text label.",
            argsSpec = """{"text": "Battery"}"""
        ),
        ToolDescriptor(
            name = "say",
            category = ToolCategory.READ_ONLY,
            description = "Show a Dynamic-Island HUD subtitle toast and optionally speak aloud via local TTS.",
            argsSpec = """{"text": "message to announce"}"""
        )
    )

    fun descriptorFor(toolName: String): ToolDescriptor? {
        val canonical = when (toolName.trim().lowercase(Locale.US)) {
            "click_id" -> "tap_id"
            "click" -> "tap_xy"
            "click_text" -> "tap_text"
            "type" -> "type_id"
            "scroll" -> "scroll_screen"
            "drag" -> "drag_screen"
            "annotate" -> "annotate_screen"
            "wait" -> return ToolDescriptor("wait", ToolCategory.READ_ONLY, "Wait briefly", """{"ms":300}""")
            "done" -> return ToolDescriptor("done", ToolCategory.READ_ONLY, "Finish task", "{}")
            "reply" -> return ToolDescriptor("reply", ToolCategory.READ_ONLY, "Reply in words", """{"text":"..."}""")
            "lookup" -> return ToolDescriptor("lookup", ToolCategory.READ_ONLY, "Look up live web fact", """{"query":"..."}""")
            "remember" -> return ToolDescriptor("remember", ToolCategory.READ_ONLY, "Remember a preference", """{"key":"...","value":"..."}""")
            "ask" -> return ToolDescriptor("ask", ToolCategory.READ_ONLY, "Ask a clarifying question", """{"question":"..."}""")
            else -> toolName.trim()
        }
        return descriptors.firstOrNull { it.name.equals(canonical, ignoreCase = true) }
    }

    fun requiresApproval(toolName: String, autoApproveWorkspaceWrites: Boolean): Boolean =
        requiresApproval(
            toolName = toolName,
            mode = if (autoApproveWorkspaceWrites) ApprovalMode.AUTO_WRITES else ApprovalMode.SAFE
        )

    fun requiresApproval(toolName: String, mode: ApprovalMode): Boolean {
        val desc = descriptorFor(toolName) ?: return true
        return when (desc.category) {
            ToolCategory.READ_ONLY -> false
            ToolCategory.WORKSPACE_MUTATION -> mode == ApprovalMode.SAFE
            ToolCategory.UI_ACTION -> mode == ApprovalMode.SAFE
            ToolCategory.SYSTEM_INTENT -> mode != ApprovalMode.TURBO
            ToolCategory.DESTRUCTIVE_MUTATION -> true
        }
    }

    /**
     * Compact KV-cache-friendly Freefall PC `OPS` spec matching `prompts.py` + Android storage/system ops.
     */
    fun buildPromptToolSpec(): String = """
        OPS (emit one JSON object per line, no prose/markdown):
        - {"op":"reply","text":"plain spoken/bar answer"} | {"op":"lookup","query":"short search words"} | {"op":"ask","question":"..."}
        - {"op":"find_on_phone","query":"roms","folders_only":true} (search EVERY folder/file on phone storage)
        - {"op":"open_folder","path":"/storage/emulated/0/ROMs","launch_files_app":false} (surface folder in-app; omit path for last found)
        - {"op":"open_file","path":"/storage/emulated/0/ROMs/game.gba"} (open file in native app)
        - {"op":"open_app","app_name":"Chrome"} (launch installed Android app)
        - {"op":"open_settings","section":"wifi|bluetooth|display|battery|sound|apps|storage|accessibility|airplane|location|notifications|main"}
        - {"op":"open_url","url":"https://..."} (open website in browser)
        - {"op":"tap_id","id":1} | {"op":"tap_text","text":"Battery"} | {"op":"tap_xy","x":500,"y":500}
        - {"op":"type_id","id":1,"text":"hello","enter":true,"clear":true} (ONLY on [input] or search bar)
        - {"op":"scroll_screen","direction":"down|up|left|right"} | {"op":"drag_screen","x1":500,"y1":750,"x2":500,"y2":250}
        - {"op":"press_nav","action":"back|home|recents|notifications|quick_settings"} | {"op":"inspect_screen"}
        - {"op":"list_dir","path":""} | {"op":"find_files","query":"invoice"} | {"op":"read_file","path":"note.txt"} | {"op":"file_info","path":"note.txt"}
        - {"op":"create_folder","path":"Receipts"} | {"op":"move_file","source":"a.txt","destination":"Receipts"} | {"op":"copy_file","source":"a.txt","destination":"b.txt"}
        - {"op":"rename_file","path":"a.txt","new_name":"b.txt"} | {"op":"write_file","path":"note.md","content":"..."} | {"op":"delete_file","path":"old.txt"}
        - {"op":"set_alarm","hour":7,"minute":30,"message":"Wake up"} | {"op":"create_note","title":"...","text":"..."} | {"op":"share_file","path":"..."}
        - {"op":"read_clipboard"} | {"op":"set_clipboard","text":"..."} | {"op":"annotate","id":3,"shape":"box|circle|arrow","text":"short label"}
        - {"op":"remember","key":"short name","value":"fact"} | {"op":"think","thought":"1-sentence check"} | {"op":"done"}
    """.trimIndent()

    suspend fun execute(toolName: String, args: JsonObject): ToolExecutionResult {
        val workspace = workspaceProvider()
        val normalizedName = toolName.trim().lowercase()
        val argsJsonString = args.toString()

        val result = runCatching {
            when (normalizedName) {
                "list_dir" -> {
                    val path = args.str("path") ?: ""
                    val recursive = args.bool("recursive") ?: false
                    val entries = workspace.listDir(path, recursive)
                    val out = buildJsonObject {
                        put("path", path.ifEmpty { "/" })
                        put("count", entries.size)
                        put("entries", entriesToJson(entries))
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Listed ${entries.size} item(s) in '${path.ifEmpty { "/" }}'"
                    )
                }

                "find_files" -> {
                    val query = args.requireStr("query")
                    val path = args.str("path") ?: ""
                    val entries = workspace.findFiles(query, path)
                    val out = buildJsonObject {
                        put("query", query)
                        put("matches", entries.size)
                        put("entries", entriesToJson(entries))
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Found ${entries.size} match(es) for '$query'"
                    )
                }

                "read_file" -> {
                    val path = args.requireStr("path")
                    val maxChars = args.int("max_chars") ?: 16_000
                    val content = workspace.readFile(path, maxChars)
                    val out = buildJsonObject {
                        put("path", path)
                        put("length", content.length)
                        put("content", content)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Read '${path}' (${content.length} chars)"
                    )
                }

                "file_info" -> {
                    val path = args.requireStr("path")
                    val info = workspace.fileInfo(path)
                    val out = entryToJson(info)
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Info for '${info.relativePath}' (${if (info.isDirectory) "dir" else "${info.sizeBytes} B"})"
                    )
                }

                "create_folder" -> {
                    val path = args.requireStr("path")
                    val created = workspace.createFolder(path)
                    val out = buildJsonObject {
                        put("status", "created")
                        put("path", created.relativePath)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Created folder '${created.relativePath}'",
                        undoMetadata = UndoMetadata(
                            actionType = UNDO_DELETE_CREATED_FOLDER,
                            sourcePath = created.relativePath
                        )
                    )
                }

                "move_file" -> {
                    val source = args.requireStr("source")
                    val dest = args.requireStr("destination")
                    val outcome = workspace.moveFile(source, dest)
                    val out = buildJsonObject {
                        put("status", "moved")
                        put("from", outcome.sourcePath)
                        put("to", outcome.destinationPath)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Moved '${outcome.sourcePath}' → '${outcome.destinationPath}'",
                        undoMetadata = UndoMetadata(
                            actionType = UNDO_MOVE_BACK,
                            sourcePath = outcome.destinationPath,
                            targetPath = outcome.sourcePath
                        )
                    )
                }

                "copy_file" -> {
                    val source = args.requireStr("source")
                    val dest = args.requireStr("destination")
                    val outcome = workspace.copyFile(source, dest)
                    val out = buildJsonObject {
                        put("status", "copied")
                        put("from", outcome.sourcePath)
                        put("to", outcome.destinationPath)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Copied '${outcome.sourcePath}' → '${outcome.destinationPath}'",
                        undoMetadata = UndoMetadata(
                            actionType = UNDO_DELETE_CREATED_FILE,
                            sourcePath = outcome.destinationPath
                        )
                    )
                }

                "rename_file" -> {
                    val path = args.requireStr("path")
                    val newName = args.requireStr("new_name")
                    val outcome = workspace.renameFile(path, newName)
                    val out = buildJsonObject {
                        put("status", "renamed")
                        put("old_path", outcome.oldPath)
                        put("new_path", outcome.newPath)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Renamed '${outcome.oldPath}' → '${outcome.newPath}'",
                        undoMetadata = UndoMetadata(
                            actionType = UNDO_RENAME_BACK,
                            sourcePath = outcome.newPath,
                            targetPath = PathSanitizer.nameOf(outcome.oldPath)
                        )
                    )
                }

                "write_file" -> {
                    val path = args.requireStr("path")
                    val content = args.str("content") ?: ""
                    val outcome = workspace.writeFile(path, content)
                    val out = buildJsonObject {
                        put("status", if (outcome.existedBefore) "overwritten" else "created")
                        put("path", outcome.path)
                        put("bytes", outcome.bytesWritten)
                    }
                    val undo = if (outcome.existedBefore && outcome.previousContent != null) {
                        UndoMetadata(
                            actionType = UNDO_RESTORE_CONTENT,
                            sourcePath = outcome.path,
                            backupContent = outcome.previousContent
                        )
                    } else if (!outcome.existedBefore) {
                        UndoMetadata(
                            actionType = UNDO_DELETE_CREATED_FILE,
                            sourcePath = outcome.path
                        )
                    } else {
                        null
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = true,
                        outputJson = out.toString(),
                        humanSummary = "Wrote '${outcome.path}' (${outcome.bytesWritten} B)",
                        undoMetadata = undo
                    )
                }

                "delete_file" -> {
                    val path = args.requireStr("path")
                    val deleted = workspace.deleteFile(path)
                    val out = buildJsonObject {
                        put("status", if (deleted) "deleted" else "not_deleted")
                        put("path", path)
                    }
                    ToolExecutionResult(
                        toolName = normalizedName,
                        success = deleted,
                        outputJson = out.toString(),
                        humanSummary = if (deleted) "Deleted '$path'" else "Failed to delete '$path'"
                    )
                }

                "create_note" -> executeCreateNote(args, workspace)
                "open_app" -> executeOpenApp(args)
                "open_settings" -> executeOpenSettings(args)
                "open_url" -> executeOpenUrl(args)
                "share_file" -> executeShareFile(args, workspace)
                "set_alarm" -> executeSetAlarm(args)
                "read_clipboard" -> executeReadClipboard()
                "set_clipboard" -> executeSetClipboard(args)

                // Cross-app Freefall UIA Accessibility & Skydive+ Overlay tools
                "inspect_screen" -> executeInspectScreen(args)
                "find_on_phone" -> executeFindOnPhone(args, workspace)
                "open_folder" -> executeOpenFolder(args, workspace)
                "open_file" -> executeOpenFile(args, workspace)
                "tap_xy", "click" -> executeTapXy(args)
                "tap_id", "click_id" -> executeTapId(args)
                "tap_text", "click_text" -> executeTapText(args)
                "type_id", "type" -> executeTypeId(args)
                "scroll_screen", "scroll" -> executeScrollScreen(args)
                "drag_screen", "drag" -> executeDragScreen(args)
                "press_nav" -> executePressNav(args)
                "annotate_screen", "annotate" -> executeAnnotateScreen(args)
                "wait" -> {
                    val ms = (args.int("ms") ?: 300).coerceIn(50, 3_000).toLong()
                    kotlinx.coroutines.delay(ms)
                    ToolExecutionResult("wait", true, """{"status":"waited","ms":$ms}""", "Waited ${ms}ms")
                }
                "say" -> executeSay(args)
                "done" -> ToolExecutionResult(
                    toolName = "done",
                    success = true,
                    outputJson = """{"status":"done"}""",
                    humanSummary = "Task complete"
                )

                else -> ToolExecutionResult(
                    toolName = normalizedName,
                    success = false,
                    outputJson = buildJsonObject { put("error", "Unknown tool: $toolName") }.toString(),
                    humanSummary = "Unknown tool '$toolName'"
                )
            }
        }.getOrElse { err ->
            ToolExecutionResult(
                toolName = normalizedName,
                success = false,
                outputJson = buildJsonObject { put("error", err.message ?: err.javaClass.simpleName) }.toString(),
                humanSummary = "Error in $normalizedName: ${err.message ?: err.javaClass.simpleName}"
            )
        }

        // Persist mutating, UI, and system intent actions to the Room transaction ledger
        val desc = descriptorFor(normalizedName)
        var txId: Long? = null
        if (transactionDao != null && desc != null && desc.category != ToolCategory.READ_ONLY) {
            txId = transactionDao.insert(
                TransactionEntity(
                    toolName = normalizedName,
                    argsJson = argsJsonString,
                    resultSummary = result.humanSummary,
                    success = result.success,
                    undoActionType = result.undoMetadata?.actionType,
                    undoSourcePath = result.undoMetadata?.sourcePath,
                    undoTargetPath = result.undoMetadata?.targetPath,
                    undoBackupContent = result.undoMetadata?.backupContent
                )
            )
        }

        return result.copy(transactionId = txId)
    }

    /**
     * One-tap Undo for Room-logged file moves, renames, folder creations, and file writes.
     */
    suspend fun executeUndo(tx: TransactionEntity): Result<String> {
        if (tx.undone) return Result.failure(IllegalStateException("Transaction #${tx.id} was already undone."))
        val action = tx.undoActionType
            ?: return Result.failure(IllegalStateException("Tool '${tx.toolName}' cannot be undone automatically."))
        val workspace = workspaceProvider()

        return runCatching {
            val summary = when (action) {
                UNDO_MOVE_BACK -> {
                    val src = tx.undoSourcePath ?: error("Missing undo source path")
                    val target = tx.undoTargetPath ?: error("Missing undo target path")
                    val moved = workspace.moveFile(src, target)
                    "Reverted move: '${moved.sourcePath}' → '${moved.destinationPath}'"
                }

                UNDO_RENAME_BACK -> {
                    val src = tx.undoSourcePath ?: error("Missing undo source path")
                    val origName = tx.undoTargetPath ?: error("Missing original filename")
                    val renamed = workspace.renameFile(src, origName)
                    "Reverted rename: '${renamed.oldPath}' → '${renamed.newPath}'"
                }

                UNDO_DELETE_CREATED_FOLDER -> {
                    val path = tx.undoSourcePath ?: error("Missing created folder path")
                    workspace.deleteFile(path)
                    "Removed created folder '$path'"
                }

                UNDO_DELETE_CREATED_FILE -> {
                    val path = tx.undoSourcePath ?: error("Missing created file path")
                    workspace.deleteFile(path)
                    "Removed created file '$path'"
                }

                UNDO_RESTORE_CONTENT -> {
                    val path = tx.undoSourcePath ?: error("Missing file path")
                    val prev = tx.undoBackupContent ?: error("Missing backup content")
                    workspace.writeFile(path, prev)
                    "Restored previous content of '$path'"
                }

                else -> error("Unsupported undo action: $action")
            }
            transactionDao?.markUndone(tx.id)
            summary
        }
    }

    private suspend fun executeInspectScreen(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("inspect_screen")
        val snap = svc.captureUiSnapshot()
        var screenshotPath: String? = null
        if (args.bool("capture_screenshot") == true && context != null) {
            val file = File(context.cacheDir, "vlm_shots/shot_${System.currentTimeMillis()}.jpg")
            screenshotPath = svc.captureScreenshotToFile(file, drawRulerGrid = true).getOrNull()?.absolutePath
        }
        OverlayBus.showSubtitle("Inspected ${snap.elements.size} UI elements in ${snap.packageName.substringAfterLast('.')}", COLOR_CYAN, 2600L)
        val out = buildJsonObject {
            put("package", snap.packageName)
            put("screen", "${snap.screenWidth}x${snap.screenHeight}")
            put("element_count", snap.elements.size)
            screenshotPath?.let { put("screenshot_path", it) }
            put("ui_tree", snap.toCompactPromptText())
        }
        return ToolExecutionResult(
            toolName = "inspect_screen",
            success = true,
            outputJson = out.toString(),
            humanSummary = "Inspected ${snap.elements.size} UI elements in ${snap.packageName.substringAfterLast('.')}"
        )
    }

    private suspend fun executeTapId(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("tap_id")
        val id = args.int("id") ?: throw IllegalArgumentException("Missing integer 'id'")
        val longPress = args.bool("long_press") ?: false
        val (ok, el) = svc.tapElementById(id, longPress)
        if (el != null) {
            OverlayBus.pulseTap(
                x = el.bounds.centerX.toFloat(),
                y = el.bounds.centerY.toFloat(),
                label = "#$id ${el.label}",
                bounds = el.bounds,
                color = if (ok) COLOR_EMERALD else COLOR_CYAN
            )
            OverlayBus.showSubtitle("Tapped #$id \"${el.label}\"", COLOR_EMERALD, 2500L)
        }
        val out = buildJsonObject {
            put("status", if (ok) "tapped" else "failed")
            put("id", id)
            el?.let { put("label", it.label) }
        }
        return ToolExecutionResult(
            toolName = "tap_id",
            success = ok,
            outputJson = out.toString(),
            humanSummary = if (ok) "Tapped #$id '${el?.label ?: "element"}'" else "Failed to tap #$id"
        )
    }

    private suspend fun executeTapXy(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("tap_xy")
        val x = args.int("x") ?: throw IllegalArgumentException("Missing integer 'x' (0..1000)")
        val y = args.int("y") ?: throw IllegalArgumentException("Missing integer 'y' (0..1000)")
        val longPress = args.bool("long_press") ?: false
        val (ok, pxPair) = svc.tapNormalized(x, y, longPress)
        OverlayBus.pulseTap(
            x = pxPair.first.toFloat(),
            y = pxPair.second.toFloat(),
            label = "($x,$y)",
            color = COLOR_CYAN
        )
        val out = buildJsonObject {
            put("status", if (ok) "tapped" else "failed")
            put("x", x)
            put("y", y)
        }
        return ToolExecutionResult(
            toolName = "tap_xy",
            success = ok,
            outputJson = out.toString(),
            humanSummary = if (ok) "Tapped ($x, $y)" else "Failed to tap ($x, $y)"
        )
    }

    private suspend fun executeTapText(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("tap_text")
        val query = (args.str("text") ?: args.str("label") ?: args.str("query") ?: "").trim()
        require(query.isNotEmpty()) { "Missing required string 'text'" }
        val longPress = args.bool("long_press") ?: false
        val snap = svc.captureUiSnapshot()
        val match = snap.findByLabel(query)
        if (match == null) {
            return ToolExecutionResult(
                toolName = "tap_text",
                success = false,
                outputJson = buildJsonObject {
                    put("status", "not_found")
                    put("query", query)
                    put("visible_count", snap.elements.size)
                }.toString(),
                humanSummary = "No visible control matching '$query' on current screen"
            )
        }
        val (ok, el) = svc.tapElementById(match.id, longPress)
        if (el != null) {
            OverlayBus.pulseTap(
                x = el.bounds.centerX.toFloat(),
                y = el.bounds.centerY.toFloat(),
                label = "#${el.id} ${el.label}",
                bounds = el.bounds,
                color = if (ok) COLOR_EMERALD else COLOR_CYAN
            )
            OverlayBus.showSubtitle("Tapped \"${el.label}\"", COLOR_EMERALD, 2500L)
        }
        return ToolExecutionResult(
            toolName = "tap_text",
            success = ok,
            outputJson = buildJsonObject {
                put("status", if (ok) "tapped" else "failed")
                put("id", match.id)
                put("label", match.label)
            }.toString(),
            humanSummary = if (ok) "Tapped '${match.label}'" else "Failed to tap '${match.label}'"
        )
    }

    private suspend fun executeTypeId(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("type_id")
        val text = args.str("text") ?: throw IllegalArgumentException("Missing string 'text'")
        val clear = args.bool("clear") ?: true
        val snap = FreefallAccessibilityService.lastSnapshot.value ?: svc.captureUiSnapshot()
        val requestedId = args.int("id")
        val resolvedId = requestedId
            ?: snap.elements.firstOrNull { it.editable && it.focused }?.id
            ?: snap.elements.firstOrNull { it.editable }?.id
            ?: throw IllegalArgumentException("No editable field found on screen; tap a search box first")
        val targetEl = snap.getById(resolvedId)
        val looksLikeSearch = targetEl != null && (
            targetEl.label.contains("search", ignoreCase = true) ||
                targetEl.resourceId.contains("search", ignoreCase = true) ||
                targetEl.resourceId.contains("url", ignoreCase = true)
            )
        val enter = args.bool("enter") ?: looksLikeSearch
        val (ok, el) = svc.typeIntoElementById(resolvedId, text, clear, enter)
        if (el != null) {
            OverlayBus.pulseTap(
                x = el.bounds.centerX.toFloat(),
                y = el.bounds.centerY.toFloat(),
                label = if (enter) "TYPE+GO #$resolvedId" else "TYPE #$resolvedId",
                bounds = el.bounds,
                color = COLOR_EMERALD
            )
            OverlayBus.showSubtitle("Typed into #$resolvedId \"${el.label}\"", COLOR_EMERALD, 2500L)
        }
        val out = buildJsonObject {
            put("status", if (ok) "typed" else "failed")
            put("id", resolvedId)
            put("chars", text.length)
            put("enter", enter)
        }
        return ToolExecutionResult(
            toolName = "type_id",
            success = ok,
            outputJson = out.toString(),
            humanSummary = if (ok) "Typed '${text.take(28)}' into #$resolvedId${if (enter) " + Enter" else ""}" else "Failed to type into #$resolvedId"
        )
    }

    private suspend fun executeScrollScreen(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("scroll_screen")
        val dir = args.str("direction") ?: "down"
        val dm = svc.resources.displayMetrics
        val cx = dm.widthPixels * 0.5f
        val cy = dm.heightPixels * 0.5f
        val dy = dm.heightPixels * 0.25f
        val dx = dm.widthPixels * 0.25f
        when (dir.lowercase()) {
            "down" -> OverlayBus.pulseDrag(cx, cy + dy, cx, cy - dy, COLOR_TEAL)
            "up" -> OverlayBus.pulseDrag(cx, cy - dy, cx, cy + dy, COLOR_TEAL)
            "left" -> OverlayBus.pulseDrag(cx + dx, cy, cx - dx, cy, COLOR_TEAL)
            "right" -> OverlayBus.pulseDrag(cx - dx, cy, cx + dx, cy, COLOR_TEAL)
        }
        val ok = svc.scrollScreen(dir)
        return ToolExecutionResult(
            toolName = "scroll_screen",
            success = ok,
            outputJson = buildJsonObject { put("status", if (ok) "scrolled" else "failed"); put("direction", dir) }.toString(),
            humanSummary = if (ok) "Scrolled $dir" else "Failed to scroll $dir"
        )
    }

    private suspend fun executeDragScreen(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("drag_screen")
        val x1 = args.int("x1") ?: 500
        val y1 = args.int("y1") ?: 700
        val x2 = args.int("x2") ?: 500
        val y2 = args.int("y2") ?: 300
        val dm = svc.resources.displayMetrics
        OverlayBus.pulseDrag(
            x1 / 1000f * dm.widthPixels,
            y1 / 1000f * dm.heightPixels,
            x2 / 1000f * dm.widthPixels,
            y2 / 1000f * dm.heightPixels,
            COLOR_TEAL
        )
        val ok = svc.dragNormalized(x1, y1, x2, y2)
        return ToolExecutionResult(
            toolName = "drag_screen",
            success = ok,
            outputJson = buildJsonObject { put("status", if (ok) "dragged" else "failed") }.toString(),
            humanSummary = if (ok) "Dragged ($x1,$y1) → ($x2,$y2)" else "Drag failed"
        )
    }

    private fun executePressNav(args: JsonObject): ToolExecutionResult {
        val svc = FreefallAccessibilityService.current()
            ?: return a11yNotEnabledError("press_nav")
        val action = args.requireStr("action").lowercase()
        val ok = svc.performNav(action)
        OverlayBus.showSubtitle("Nav: ${action.uppercase()}", COLOR_CYAN, 2000L)
        return ToolExecutionResult(
            toolName = "press_nav",
            success = ok,
            outputJson = buildJsonObject { put("status", if (ok) "ok" else "failed"); put("action", action) }.toString(),
            humanSummary = if (ok) "Pressed system $action" else "Failed to press $action"
        )
    }

    private fun executeAnnotateScreen(args: JsonObject): ToolExecutionResult {
        val shape = args.str("shape") ?: "box"
        val text = args.str("text") ?: ""
        val targetId = args.int("id")
        val snap = FreefallAccessibilityService.lastSnapshot.value
        val byIdEl = targetId?.let { snap?.getById(it) }
        val dm = context?.resources?.displayMetrics
        val sw = snap?.screenWidth?.takeIf { it > 0 } ?: dm?.widthPixels ?: 1080
        val sh = snap?.screenHeight?.takeIf { it > 0 } ?: dm?.heightPixels ?: 2400

        val rect = if (byIdEl != null) {
            byIdEl.bounds
        } else if (args.int("x") != null && args.int("y") != null) {
            val x = args.int("x")!!.coerceIn(0, 1000)
            val y = args.int("y")!!.coerceIn(0, 1000)
            val w = (args.int("w") ?: 180).coerceIn(30, 900)
            val h = (args.int("h") ?: 60).coerceIn(24, 600)
            UiRect(
                left = ((x - w / 2).coerceIn(0, 1000) * sw / 1000),
                top = ((y - h / 2).coerceIn(0, 1000) * sh / 1000),
                right = ((x + w / 2).coerceIn(0, 1000) * sw / 1000),
                bottom = ((y + h / 2).coerceIn(0, 1000) * sh / 1000)
            )
        } else {
            val x1 = args.int("x1") ?: 150
            val y1 = args.int("y1") ?: 250
            val x2 = args.int("x2") ?: 850
            val y2 = args.int("y2") ?: 450
            UiRect(
                left = (x1.coerceIn(0, 1000) * sw / 1000),
                top = (y1.coerceIn(0, 1000) * sh / 1000),
                right = (x2.coerceIn(0, 1000) * sw / 1000),
                bottom = (y2.coerceIn(0, 1000) * sh / 1000)
            )
        }
        val label = text.ifBlank { byIdEl?.label.orEmpty() }
        OverlayBus.addAnnotation(shape, rect, label, args.str("color"))
        return ToolExecutionResult(
            toolName = "annotate_screen",
            success = true,
            outputJson = buildJsonObject {
                put("status", "annotated")
                put("shape", shape)
                put("text", label)
                byIdEl?.let { put("element", it.label) }
            }.toString(),
            humanSummary = "Pointed to ${label.ifBlank { "control" }}"
        )
    }

    private fun executeSay(args: JsonObject): ToolExecutionResult {
        val text = args.requireStr("text")
        OverlayBus.showSubtitle(text, COLOR_EMERALD, 4200L)
        onSpeak(text)
        return ToolExecutionResult(
            toolName = "say",
            success = true,
            outputJson = buildJsonObject { put("status", "announced"); put("text", text) }.toString(),
            humanSummary = "HUD: \"$text\""
        )
    }

    private fun a11yNotEnabledError(tool: String): ToolExecutionResult = ToolExecutionResult(
        toolName = tool,
        success = false,
        outputJson = buildJsonObject {
            put("error", "Freefall Accessibility Service is not enabled. Open Screen & Eval tab -> Enable Accessibility.")
        }.toString(),
        humanSummary = "Enable Freefall Accessibility Service in Screen & Eval to use $tool"
    )

    private fun executeReadClipboard(): ToolExecutionResult {
        val ctx = context ?: error("Android Context unavailable")
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(ctx)?.toString().orEmpty()
        return ToolExecutionResult(
            toolName = "read_clipboard",
            success = true,
            outputJson = buildJsonObject { put("text", text); put("length", text.length) }.toString(),
            humanSummary = if (text.isBlank()) "Clipboard is empty" else "Read clipboard (${text.length} chars)"
        )
    }

    private fun executeSetClipboard(args: JsonObject): ToolExecutionResult {
        val text = args.requireStr("text")
        val ctx = context ?: error("Android Context unavailable")
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Freefall", text))
        return ToolExecutionResult(
            toolName = "set_clipboard",
            success = true,
            outputJson = buildJsonObject { put("status", "copied"); put("length", text.length) }.toString(),
            humanSummary = "Copied ${text.length} chars to clipboard"
        )
    }

    private fun executeOpenUrl(args: JsonObject): ToolExecutionResult {
        val rawUrl = args.requireStr("url").trim()
        val normalized = if (rawUrl.startsWith("http://", true) || rawUrl.startsWith("https://", true)) {
            rawUrl
        } else {
            "https://$rawUrl"
        }
        val ctx = context ?: error("Android Context unavailable")
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(normalized)).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        ctx.startActivity(intent)
        return ToolExecutionResult(
            toolName = "open_url",
            success = true,
            outputJson = buildJsonObject { put("status", "opened"); put("url", normalized) }.toString(),
            humanSummary = "Opened $normalized"
        )
    }

    private fun executeCreateNote(args: JsonObject, workspace: WorkspaceBackend): ToolExecutionResult {
        val title = args.str("title")?.ifBlank { "Agent Note" } ?: "Agent Note"
        val text = args.requireStr("text")
        val ctx = context ?: error("Android Context unavailable")

        val safeFile = "Notes/${title.replace(Regex("[^a-zA-Z0-9._-]"), "_")}.md"
        runCatching { workspace.writeFile(safeFile, "# $title\n\n$text\n") }

        val noteIntent = Intent("com.google.android.gms.actions.CREATE_NOTE").apply {
            putExtra(Intent.EXTRA_SUBJECT, title)
            putExtra(Intent.EXTRA_TEXT, text)
            type = "text/plain"
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        val launched = runCatching {
            if (noteIntent.resolveActivity(ctx.packageManager) != null) {
                ctx.startActivity(noteIntent)
                "Launched Note app intent + saved backup to $safeFile"
            } else {
                val shareFallback = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_SUBJECT, title)
                    putExtra(Intent.EXTRA_TEXT, text)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                ctx.startActivity(Intent.createChooser(shareFallback, "Save Note").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                "Opened Note/Send chooser + saved backup to $safeFile"
            }
        }.getOrElse { "Saved note to workspace '$safeFile' (intent fallback: ${it.message})" }

        return ToolExecutionResult(
            toolName = "create_note",
            success = true,
            outputJson = buildJsonObject {
                put("status", "ok")
                put("title", title)
                put("backup_path", safeFile)
                put("detail", launched)
            }.toString(),
            humanSummary = launched
        )
    }

    private fun executeFindOnPhone(args: JsonObject, workspace: WorkspaceBackend): ToolExecutionResult {
        val query = args.requireStr("query")
        val foldersOnly = args.bool("folders_only") ?: false
        val roots = searchRootsProvider().ifEmpty {
            listOfNotNull(File(workspace.absoluteRootHint).takeIf { it.exists() })
        }
        val rawMatches = PhoneStorageScanner.search(
            rawQuery = query,
            roots = roots,
            preferFolders = foldersOnly || query.contains("folder", ignoreCase = true) || query.contains("dir", ignoreCase = true)
        )
        val filtered = if (foldersOnly) rawMatches.filter { it.isDirectory } else rawMatches
        lastFoundMatches = filtered

        // Auto-surface top matched folder immediately so the user sees it right away!
        val topFolder = filtered.firstOrNull { it.isDirectory }
        if (topFolder != null) {
            PhoneStorageScanner.inspectFolderForSurface(File(topFolder.absolutePath), roots.firstOrNull())?.let {
                onSurfaceFolder(it)
            }
        }

        val out = buildJsonObject {
            put("query", query)
            put("match_count", filtered.size)
            put("matches", buildJsonArray {
                filtered.take(10).forEach { m ->
                    add(buildJsonObject {
                        put("name", m.name)
                        put("path", m.relativePath)
                        put("absolute_path", m.absolutePath)
                        put("type", if (m.isDirectory) "folder" else "file")
                        if (m.isDirectory) {
                            put("item_count", m.itemCount)
                            put("preview", buildJsonArray { m.previewChildren.forEach { add(JsonPrimitive(it)) } })
                        } else {
                            put("size_bytes", m.sizeBytes)
                        }
                    })
                }
            })
        }

        val summary = if (filtered.isEmpty()) {
            "No folders or files matching '$query' found on phone storage"
        } else {
            val top = filtered.first()
            if (top.isDirectory) {
                "Found folder '/${top.relativePath}' (${top.itemCount} items)"
            } else {
                "Found file '/${top.relativePath}' (${filtered.size} total match${if (filtered.size == 1) "" else "es"})"
            }
        }
        OverlayBus.showSubtitle(summary, COLOR_EMERALD, 3800L)
        return ToolExecutionResult(
            toolName = "find_on_phone",
            success = filtered.isNotEmpty(),
            outputJson = out.toString(),
            humanSummary = summary
        )
    }

    private fun executeOpenFolder(args: JsonObject, workspace: WorkspaceBackend): ToolExecutionResult {
        val rawPath = args.str("path")?.trim().orEmpty()
        val launchFilesApp = args.bool("launch_files_app") ?: false
        val roots = searchRootsProvider().ifEmpty {
            listOfNotNull(File(workspace.absoluteRootHint).takeIf { it.exists() })
        }

        val targetDir: File? = when {
            rawPath.isBlank() -> {
                lastFoundMatches.firstOrNull { it.isDirectory }?.let { File(it.absolutePath) }
                    ?: lastFoundMatches.firstOrNull()?.let { File(it.absolutePath).parentFile }
            }
            rawPath.startsWith("/") -> File(rawPath)
            else -> {
                roots.firstNotNullOfOrNull { root ->
                    val f = File(root, rawPath)
                    if (f.exists() && f.isDirectory) f else null
                } ?: PhoneStorageScanner.search(rawPath, roots, preferFolders = true)
                    .firstOrNull { it.isDirectory }
                    ?.let { File(it.absolutePath) }
            }
        }

        if (targetDir == null || !targetDir.exists() || !targetDir.isDirectory) {
            return ToolExecutionResult(
                toolName = "open_folder",
                success = false,
                outputJson = buildJsonObject { put("error", "Folder not found: ${rawPath.ifBlank { "<last found>" }}") }.toString(),
                humanSummary = "Could not find folder '${rawPath.ifBlank { "last search" }}'"
            )
        }

        val surfaced = PhoneStorageScanner.inspectFolderForSurface(targetDir, roots.firstOrNull())
        if (surfaced != null) {
            onSurfaceFolder(surfaced)
        }

        var externalNote = ""
        if (launchFilesApp && context != null) {
            PhoneStorageScanner.openFolderInSystemFiles(context, targetDir)
                .onSuccess { externalNote = " + $it" }
                .onFailure { externalNote = " (in-app surfaced; system Files note: ${it.message})" }
        }

        val count = surfaced?.entries?.size ?: 0
        val summary = "Opened '/${surfaced?.relativePath ?: targetDir.name}' ($count items)$externalNote"
        OverlayBus.showSubtitle(summary, COLOR_EMERALD, 3600L)
        return ToolExecutionResult(
            toolName = "open_folder",
            success = true,
            outputJson = buildJsonObject {
                put("status", "opened")
                put("name", targetDir.name)
                put("absolute_path", targetDir.absolutePath)
                put("relative_path", surfaced?.relativePath ?: targetDir.name)
                put("item_count", count)
                put("surfaced_in_app", true)
            }.toString(),
            humanSummary = summary
        )
    }

    private fun executeOpenFile(args: JsonObject, workspace: WorkspaceBackend): ToolExecutionResult {
        val rawPath = args.str("path")?.trim().orEmpty()
        val roots = searchRootsProvider().ifEmpty {
            listOfNotNull(File(workspace.absoluteRootHint).takeIf { it.exists() })
        }
        val targetFile: File? = when {
            rawPath.isBlank() -> lastFoundMatches.firstOrNull { !it.isDirectory }?.let { File(it.absolutePath) }
            rawPath.startsWith("/") -> File(rawPath)
            else -> roots.firstNotNullOfOrNull { root ->
                val f = File(root, rawPath)
                if (f.exists() && f.isFile) f else null
            } ?: PhoneStorageScanner.search(rawPath, roots, preferFolders = false)
                .firstOrNull { !it.isDirectory }
                ?.let { File(it.absolutePath) }
        }

        if (targetFile == null || !targetFile.exists() || !targetFile.isFile) {
            return ToolExecutionResult(
                toolName = "open_file",
                success = false,
                outputJson = buildJsonObject { put("error", "File not found: $rawPath") }.toString(),
                humanSummary = "File not found: '$rawPath'"
            )
        }

        val ctx = context
        val detail = if (ctx != null) {
            PhoneStorageScanner.openFileInNativeApp(ctx, targetFile)
                .getOrElse { "Found '${targetFile.name}' (unable to launch viewer: ${it.message})" }
        } else {
            "Prepared '${targetFile.name}' (${targetFile.length()} B)"
        }
        OverlayBus.showSubtitle(detail, COLOR_EMERALD, 3200L)
        return ToolExecutionResult(
            toolName = "open_file",
            success = true,
            outputJson = buildJsonObject {
                put("status", "opened")
                put("name", targetFile.name)
                put("absolute_path", targetFile.absolutePath)
                put("detail", detail)
            }.toString(),
            humanSummary = detail
        )
    }

    private fun executeOpenApp(args: JsonObject): ToolExecutionResult {
        val query = (args.str("app_name") ?: args.str("name") ?: args.str("package_name") ?: "").trim()
        require(query.isNotEmpty()) { "Missing required argument 'app_name'" }
        val ctx = context ?: error("Android Context unavailable")
        val pm = ctx.packageManager

        val lower = query.lowercase(Locale.US)
        val expandedAliases = APP_ALIASES[lower].orEmpty() + listOf(lower)

        // 1. Direct package name match
        var launchIntent: Intent? = pm.getLaunchIntentForPackage(query)
        var matchedLabel: String = query

        // 2. Query ONLY real launchable apps (ACTION_MAIN + CATEGORY_LAUNCHER) and rank accurately!
        if (launchIntent == null) {
            val launcherQuery = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val resolvedApps = runCatching { pm.queryIntentActivities(launcherQuery, 0) }.getOrDefault(emptyList())

            data class ScoredApp(val score: Int, val label: String, val pkg: String, val cls: String)

            val best = resolvedApps.mapNotNull { ri ->
                val ai = ri.activityInfo ?: return@mapNotNull null
                val label = runCatching { ri.loadLabel(pm).toString().trim() }.getOrDefault(ai.packageName)
                val labelLow = label.lowercase(Locale.US)
                val pkgLow = ai.packageName.lowercase(Locale.US)

                var bestScore = 0
                for (alias in expandedAliases) {
                    val wordRe = Regex("""(?<!\w)${Regex.escape(alias)}(?!\w)""")
                    val score = when {
                        pkgLow == alias -> 1000
                        labelLow == alias -> 960
                        labelLow.startsWith(alias) -> 840
                        wordRe.containsMatchIn(labelLow) -> 760
                        labelLow.contains(alias) -> 620
                        pkgLow.endsWith(".$alias") -> 560
                        pkgLow.contains(alias) -> 420
                        else -> 0
                    }
                    if (score > bestScore) bestScore = score
                }
                if (bestScore > 0) ScoredApp(bestScore, label, ai.packageName, ai.name) else null
            }.maxWithOrNull(compareBy<ScoredApp> { it.score }.thenByDescending { -it.label.length })

            if (best != null) {
                matchedLabel = best.label
                launchIntent = Intent(Intent.ACTION_MAIN).apply {
                    addCategory(Intent.CATEGORY_LAUNCHER)
                    setClassName(best.pkg, best.cls)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
                }
            } else {
                // Fallback for Robolectric/unit tests where queryIntentActivities may be stubbed sparsely
                val fallbackMatch = pm.getInstalledApplications(0).firstOrNull { appInfo ->
                    val lbl = pm.getApplicationLabel(appInfo).toString().lowercase(Locale.US)
                    val candidateIntent = pm.getLaunchIntentForPackage(appInfo.packageName)
                    candidateIntent != null && expandedAliases.any { a ->
                        lbl == a || lbl.contains(a) || appInfo.packageName.lowercase(Locale.US).contains(a)
                    }
                }
                if (fallbackMatch != null) {
                    matchedLabel = pm.getApplicationLabel(fallbackMatch).toString()
                    launchIntent = pm.getLaunchIntentForPackage(fallbackMatch.packageName)
                }
            }

            if (launchIntent == null) {
                val sampleApps = resolvedApps
                    .mapNotNull { runCatching { it.loadLabel(pm).toString().trim() }.getOrNull() }
                    .distinct()
                    .take(12)
                return ToolExecutionResult(
                    toolName = "open_app",
                    success = false,
                    outputJson = buildJsonObject {
                        put("error", "App not found: $query")
                        put("available_apps", buildJsonArray { sampleApps.forEach { add(JsonPrimitive(it)) } })
                    }.toString(),
                    humanSummary = "Could not find installed app matching '$query'"
                )
            }
        }

        launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(launchIntent)
        val pkg = launchIntent.component?.packageName ?: launchIntent.`package` ?: query
        OverlayBus.showSubtitle("Launched $matchedLabel", COLOR_CYAN, 2600L)
        return ToolExecutionResult(
            toolName = "open_app",
            success = true,
            outputJson = buildJsonObject {
                put("status", "launched")
                put("app", matchedLabel)
                put("package", pkg)
            }.toString(),
            humanSummary = "Launched '$matchedLabel' ($pkg)"
        )
    }

    private fun executeOpenSettings(args: JsonObject): ToolExecutionResult {
        val rawSection = (args.str("section") ?: args.str("name") ?: "main").trim().lowercase(Locale.US)
        val ctx = context ?: error("Android Context unavailable")
        val action = when {
            rawSection.contains("wifi") || rawSection.contains("wi-fi") || rawSection.contains("network") ->
                Settings.ACTION_WIFI_SETTINGS
            rawSection.contains("bluetooth") -> Settings.ACTION_BLUETOOTH_SETTINGS
            rawSection.contains("display") || rawSection.contains("brightness") || rawSection.contains("screen") ->
                Settings.ACTION_DISPLAY_SETTINGS
            rawSection.contains("battery") || rawSection.contains("power") ->
                Intent.ACTION_POWER_USAGE_SUMMARY
            rawSection.contains("sound") || rawSection.contains("volume") || rawSection.contains("audio") ->
                Settings.ACTION_SOUND_SETTINGS
            rawSection.contains("app") -> Settings.ACTION_APPLICATION_SETTINGS
            rawSection.contains("storage") -> Settings.ACTION_INTERNAL_STORAGE_SETTINGS
            rawSection.contains("access") -> Settings.ACTION_ACCESSIBILITY_SETTINGS
            rawSection.contains("airplane") || rawSection.contains("flight") ->
                Settings.ACTION_AIRPLANE_MODE_SETTINGS
            rawSection.contains("location") || rawSection.contains("gps") ->
                Settings.ACTION_LOCATION_SOURCE_SETTINGS
            rawSection.contains("notif") -> Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS
            rawSection.contains("security") || rawSection.contains("biometric") ->
                Settings.ACTION_SECURITY_SETTINGS
            rawSection.contains("date") || rawSection.contains("time") ->
                Settings.ACTION_DATE_SETTINGS
            rawSection.contains("about") || rawSection.contains("device") ->
                Settings.ACTION_DEVICE_INFO_SETTINGS
            else -> Settings.ACTION_SETTINGS
        }
        val intent = Intent(action).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
        val resolved = runCatching { intent.resolveActivity(ctx.packageManager) != null }.getOrDefault(false)
        val finalIntent = if (resolved) intent else Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(finalIntent)
        OverlayBus.showSubtitle("Opened Settings ($rawSection)", COLOR_CYAN, 2600L)
        return ToolExecutionResult(
            toolName = "open_settings",
            success = true,
            outputJson = buildJsonObject {
                put("status", "opened")
                put("section", rawSection)
                put("action", finalIntent.action ?: Settings.ACTION_SETTINGS)
            }.toString(),
            humanSummary = "Opened Android Settings ($rawSection)"
        )
    }

    private fun executeShareFile(args: JsonObject, workspace: WorkspaceBackend): ToolExecutionResult {
        val path = args.requireStr("path")
        val ctx = context ?: error("Android Context unavailable")
        val uri = workspace.resolveShareUri(path)
            ?: return ToolExecutionResult(
                toolName = "share_file",
                success = false,
                outputJson = buildJsonObject { put("error", "Cannot resolve shareable URI for '$path'") }.toString(),
                humanSummary = "Unable to resolve share URI for '$path'"
            )
        val mime = args.str("mime_type") ?: ctx.contentResolver.getType(uri) ?: "*/*"
        val shareIntent = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        val chooser = Intent.createChooser(shareIntent, "Share $path").apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        ctx.startActivity(chooser)
        return ToolExecutionResult(
            toolName = "share_file",
            success = true,
            outputJson = buildJsonObject { put("status", "share_sheet_opened"); put("path", path) }.toString(),
            humanSummary = "Opened Android Share sheet for '$path'"
        )
    }

    private fun executeSetAlarm(args: JsonObject): ToolExecutionResult {
        val hour = args.int("hour") ?: error("Missing integer 'hour' (0-23)")
        val minute = args.int("minute") ?: 0
        val message = args.str("message") ?: "Freefall Alarm"
        require(hour in 0..23 && minute in 0..59) { "Invalid alarm time $hour:$minute" }
        val ctx = context ?: error("Android Context unavailable")

        val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
            putExtra(AlarmClock.EXTRA_HOUR, hour)
            putExtra(AlarmClock.EXTRA_MINUTES, minute)
            putExtra(AlarmClock.EXTRA_MESSAGE, message)
            putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        ctx.startActivity(intent)
        val formatted = String.format(Locale.US, "%02d:%02d", hour, minute)
        return ToolExecutionResult(
            toolName = "set_alarm",
            success = true,
            outputJson = buildJsonObject {
                put("status", "alarm_intent_dispatched")
                put("time", formatted)
                put("message", message)
            }.toString(),
            humanSummary = "Set alarm for $formatted ($message)"
        )
    }

    private fun entryToJson(e: WorkspaceEntry): JsonObject = buildJsonObject {
        put("name", e.name)
        put("path", e.relativePath)
        put("type", if (e.isDirectory) "dir" else "file")
        put("size_bytes", e.sizeBytes)
        e.mimeType?.let { put("mime", it) }
    }

    private fun entriesToJson(entries: List<WorkspaceEntry>): JsonArray = buildJsonArray {
        entries.forEach { add(entryToJson(it)) }
    }

    private fun JsonObject.str(key: String): String? =
        (this[key] as? JsonPrimitive)?.contentOrNull

    private fun JsonObject.requireStr(key: String): String =
        str(key)?.takeIf { it.isNotBlank() } ?: throw IllegalArgumentException("Missing required argument '$key'")

    private fun JsonObject.bool(key: String): Boolean? =
        (this[key] as? JsonPrimitive)?.booleanOrNull

    private fun JsonObject.int(key: String): Int? =
        (this[key] as? JsonPrimitive)?.intOrNull

    companion object {
        const val UNDO_MOVE_BACK = "MOVE_BACK"
        const val UNDO_RENAME_BACK = "RENAME_BACK"
        const val UNDO_DELETE_CREATED_FOLDER = "DELETE_CREATED_FOLDER"
        const val UNDO_DELETE_CREATED_FILE = "DELETE_CREATED_FILE"
        const val UNDO_RESTORE_CONTENT = "RESTORE_CONTENT"

        private val APP_ALIASES: Map<String, List<String>> = mapOf(
            "settings" to listOf("settings", "com.android.settings"),
            "files" to listOf("my files", "files", "files by google", "documentsui"),
            "my files" to listOf("my files", "files", "files by google"),
            "file manager" to listOf("my files", "files", "files by google"),
            "browser" to listOf("chrome", "samsung internet", "firefox", "brave", "edge"),
            "internet" to listOf("samsung internet", "chrome", "firefox"),
            "chrome" to listOf("chrome", "com.android.chrome"),
            "youtube" to listOf("youtube", "com.google.android.youtube"),
            "clock" to listOf("clock", "alarm", "deskclock"),
            "alarm" to listOf("clock", "deskclock"),
            "calculator" to listOf("calculator", "calc"),
            "calc" to listOf("calculator", "calc"),
            "camera" to listOf("camera"),
            "gallery" to listOf("gallery", "photos"),
            "photos" to listOf("photos", "gallery"),
            "messages" to listOf("messages", "messaging"),
            "texts" to listOf("messages", "messaging"),
            "phone" to listOf("phone", "dialer"),
            "contacts" to listOf("contacts"),
            "calendar" to listOf("calendar"),
            "play store" to listOf("play store", "google play store"),
            "store" to listOf("play store", "galaxy store"),
            "notes" to listOf("samsung notes", "keep notes", "notes"),
            "maps" to listOf("maps", "google maps"),
            "mail" to listOf("gmail", "email", "outlook"),
            "email" to listOf("gmail", "email", "outlook")
        )
    }
}
