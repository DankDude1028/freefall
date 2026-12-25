package com.foldharness.app.tools

import android.net.Uri

data class WorkspaceEntry(
    val name: String,
    val relativePath: String,
    val isDirectory: Boolean,
    val sizeBytes: Long,
    val lastModifiedMs: Long,
    val mimeType: String? = null
)

data class MoveOutcome(
    val sourcePath: String,
    val destinationPath: String
)

data class RenameOutcome(
    val oldPath: String,
    val newPath: String
)

data class WriteOutcome(
    val path: String,
    val bytesWritten: Int,
    val existedBefore: Boolean,
    val previousContent: String?
)

/**
 * Real on-device filesystem backend implemented by:
 *  - [SafWorkspaceBackend] (persisted ACTION_OPEN_DOCUMENT_TREE DocumentFile grant)
 *  - [DirectFileWorkspaceBackend] (MANAGE_EXTERNAL_STORAGE sideload mode or app sandbox workspace)
 */
interface WorkspaceBackend {
    val displayLabel: String
    val modeLabel: String
    val absoluteRootHint: String

    fun listDir(relativePath: String = "", recursive: Boolean = false): List<WorkspaceEntry>
    fun findFiles(query: String, relativePath: String = ""): List<WorkspaceEntry>
    fun readFile(relativePath: String, maxChars: Int = 16_000): String
    fun fileInfo(relativePath: String): WorkspaceEntry
    fun createFolder(relativePath: String): WorkspaceEntry
    fun moveFile(sourcePath: String, destinationPath: String): MoveOutcome
    fun copyFile(sourcePath: String, destinationPath: String): MoveOutcome
    fun renameFile(sourcePath: String, newName: String): RenameOutcome
    fun writeFile(relativePath: String, content: String): WriteOutcome
    fun deleteFile(relativePath: String): Boolean
    fun resolveShareUri(relativePath: String): Uri?
}

object PathSanitizer {
    /**
     * Normalizes a relative workspace path and rejects traversal attempts outside the root.
     */
    fun normalize(raw: String): String {
        val trimmed = raw.trim().replace('\\', '/')
        if (trimmed.isEmpty() || trimmed == "." || trimmed == "/") return ""
        if (trimmed.startsWith("/") || trimmed.contains("\u0000")) {
            throw SecurityException("Absolute paths are blocked; use paths relative to workspace root.")
        }
        val segments = trimmed.split("/").filter { it.isNotEmpty() && it != "." }
        if (segments.any { it == ".." }) {
            throw SecurityException("Path traversal ('..') outside granted workspace is blocked.")
        }
        return segments.joinToString("/")
    }

    /**
     * Allows either a relative path or an absolute path that lies strictly inside [rootAbsolutePath]
     * (including `/storage/emulated/0/...` and `/sdcard/...` aliases when Full Storage is mounted),
     * while strictly blocking `..` traversal and paths outside the granted root.
     */
    fun normalizeWithinRoot(raw: String, rootAbsolutePath: String): String {
        val trimmed = raw.trim().replace('\\', '/')
        val rootNorm = rootAbsolutePath.trim().replace('\\', '/').trimEnd('/')
        if (rootNorm.isNotEmpty() && (trimmed == rootNorm || trimmed.startsWith("$rootNorm/"))) {
            return normalize(trimmed.removePrefix(rootNorm).trimStart('/'))
        }
        val isExternalRoot = rootNorm == "/storage/emulated/0" || rootNorm == "/sdcard"
        if (isExternalRoot) {
            for (alias in listOf("/storage/emulated/0", "/sdcard")) {
                if (trimmed == alias || trimmed.startsWith("$alias/")) {
                    return normalize(trimmed.removePrefix(alias).trimStart('/'))
                }
            }
        }
        return normalize(trimmed)
    }

    fun parentOf(normalizedPath: String): String {
        val idx = normalizedPath.lastIndexOf('/')
        return if (idx < 0) "" else normalizedPath.substring(0, idx)
    }

    fun nameOf(normalizedPath: String): String {
        val idx = normalizedPath.lastIndexOf('/')
        return if (idx < 0) normalizedPath else normalizedPath.substring(idx + 1)
    }
}
