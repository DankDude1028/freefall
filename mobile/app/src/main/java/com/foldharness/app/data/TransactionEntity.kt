package com.foldharness.app.data

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "agent_transactions")
data class TransactionEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0L,
    val timestampMs: Long = System.currentTimeMillis(),
    val toolName: String,
    val argsJson: String,
    val resultSummary: String,
    val success: Boolean,
    val undone: Boolean = false,
    /**
     * Undo strategy: "MOVE_BACK" | "RENAME_BACK" | "DELETE_CREATED_FOLDER" |
     * "DELETE_CREATED_FILE" | "RESTORE_CONTENT" | null (not undoable).
     */
    val undoActionType: String? = null,
    val undoSourcePath: String? = null,
    val undoTargetPath: String? = null,
    val undoBackupContent: String? = null
)
