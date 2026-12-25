package com.foldharness.app.tools

import android.content.Context
import android.net.Uri
import android.webkit.MimeTypeMap
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException

/**
 * Direct filesystem backend used for:
 *  1) Personal sideload mode (`MANAGE_EXTERNAL_STORAGE` -> `/storage/emulated/0`)
 *  2) Out-of-the-box app workspace (`filesDir/workspace`) prior to SAF grant
 *  3) JUnit unit tests
 */
class DirectFileWorkspaceBackend(
    private val rootDir: File,
    private val context: Context? = null,
    override val displayLabel: String = rootDir.name,
    override val modeLabel: String = "Local Workspace"
) : WorkspaceBackend {

    override val absoluteRootHint: String
        get() = rootDir.absolutePath

    init {
        if (!rootDir.exists()) {
            rootDir.mkdirs()
        }
    }

    private fun resolveSafe(relativePath: String): File {
        val rootCanonical = rootDir.canonicalFile
        val normalized = PathSanitizer.normalizeWithinRoot(relativePath, rootCanonical.path)
        val target = if (normalized.isEmpty()) rootCanonical else File(rootCanonical, normalized).canonicalFile
        val rootPrefix = rootCanonical.path.let { if (it.endsWith(File.separator)) it else it + File.separator }
        if (target != rootCanonical && !target.path.startsWith(rootPrefix)) {
            throw SecurityException("Resolved path escapes workspace boundary: $relativePath")
        }
        return target
    }

    private fun toRelative(file: File): String {
        val rootPath = rootDir.canonicalPath
        val filePath = file.canonicalPath
        return if (filePath == rootPath) "" else filePath.removePrefix(rootPath).trimStart(File.separatorChar).replace(File.separatorChar, '/')
    }

    private fun toEntry(file: File): WorkspaceEntry {
        val ext = file.extension.lowercase()
        val mime = if (file.isDirectory) null else MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "text/plain"
        return WorkspaceEntry(
            name = file.name,
            relativePath = toRelative(file),
            isDirectory = file.isDirectory,
            sizeBytes = if (file.isDirectory) 0L else file.length(),
            lastModifiedMs = file.lastModified(),
            mimeType = mime
        )
    }

    override fun listDir(relativePath: String, recursive: Boolean): List<WorkspaceEntry> {
        val dir = resolveSafe(relativePath)
        if (!dir.exists() || !dir.isDirectory) {
            throw IOException("Directory does not exist: $relativePath")
        }
        val entries = mutableListOf<WorkspaceEntry>()
        if (!recursive) {
            dir.listFiles()?.sortedWith(compareByDescending<File> { it.isDirectory }.thenBy { it.name.lowercase() })
                ?.forEach { entries.add(toEntry(it)) }
        } else {
            dir.walkTopDown()
                .filter { it != dir }
                .take(400)
                .forEach { entries.add(toEntry(it)) }
        }
        return entries
    }

    override fun findFiles(query: String, relativePath: String): List<WorkspaceEntry> {
        val dir = resolveSafe(relativePath)
        if (!dir.exists() || !dir.isDirectory) {
            throw IOException("Directory does not exist: $relativePath")
        }
        val needle = query.trim().lowercase()
        val globRegex = if (needle.contains("*") || needle.contains("?")) {
            Regex(
                "^" + needle.replace(".", "\\.").replace("*", ".*").replace("?", ".") + "$",
                RegexOption.IGNORE_CASE
            )
        } else {
            null
        }
        return dir.walkTopDown()
            .filter { it != dir }
            .filter { file ->
                if (globRegex != null) globRegex.matches(file.name)
                else file.name.lowercase().contains(needle) || toRelative(file).lowercase().contains(needle)
            }
            .take(100)
            .map { toEntry(it) }
            .toList()
    }

    override fun readFile(relativePath: String, maxChars: Int): String {
        val file = resolveSafe(relativePath)
        if (!file.exists() || file.isDirectory) {
            throw IOException("File does not exist: $relativePath")
        }
        val text = file.readText(Charsets.UTF_8)
        return if (text.length > maxChars) {
            text.take(maxChars) + "\n... [truncated at $maxChars chars, total=${text.length}]"
        } else {
            text
        }
    }

    override fun fileInfo(relativePath: String): WorkspaceEntry {
        val file = resolveSafe(relativePath)
        if (!file.exists()) throw IOException("Path does not exist: $relativePath")
        return toEntry(file)
    }

    override fun createFolder(relativePath: String): WorkspaceEntry {
        val normalized = PathSanitizer.normalize(relativePath)
        require(normalized.isNotEmpty()) { "Folder path must not be empty" }
        val dir = resolveSafe(normalized)
        if (!dir.exists() && !dir.mkdirs()) {
            throw IOException("Failed to create folder: $normalized")
        }
        return toEntry(dir)
    }

    override fun moveFile(sourcePath: String, destinationPath: String): MoveOutcome {
        val src = resolveSafe(sourcePath)
        if (!src.exists()) throw IOException("Source does not exist: $sourcePath")

        val destCandidate = resolveSafe(destinationPath)
        val finalDest = if (destCandidate.exists() && destCandidate.isDirectory) {
            File(destCandidate, src.name)
        } else {
            destCandidate
        }
        finalDest.parentFile?.mkdirs()

        val moved = src.renameTo(finalDest)
        if (!moved) {
            src.copyRecursively(finalDest, overwrite = true)
            if (!src.deleteRecursively()) {
                throw IOException("Copied to ${toRelative(finalDest)} but failed to remove source ${toRelative(src)}")
            }
        }
        return MoveOutcome(sourcePath = toRelative(src), destinationPath = toRelative(finalDest))
    }

    override fun copyFile(sourcePath: String, destinationPath: String): MoveOutcome {
        val src = resolveSafe(sourcePath)
        if (!src.exists()) throw IOException("Source does not exist: $sourcePath")

        val destCandidate = resolveSafe(destinationPath)
        val finalDest = if (destCandidate.exists() && destCandidate.isDirectory) {
            File(destCandidate, src.name)
        } else {
            destCandidate
        }
        finalDest.parentFile?.mkdirs()
        src.copyRecursively(finalDest, overwrite = true)
        return MoveOutcome(sourcePath = toRelative(src), destinationPath = toRelative(finalDest))
    }

    override fun renameFile(sourcePath: String, newName: String): RenameOutcome {
        require(!newName.contains("/") && !newName.contains("\\") && newName != "..") {
            "new_name must be a single filename without slashes"
        }
        val src = resolveSafe(sourcePath)
        if (!src.exists()) throw IOException("Source does not exist: $sourcePath")
        val target = File(src.parentFile, newName)
        if (!src.renameTo(target)) {
            throw IOException("Failed to rename ${toRelative(src)} to $newName")
        }
        return RenameOutcome(oldPath = PathSanitizer.normalize(sourcePath), newPath = toRelative(target))
    }

    override fun writeFile(relativePath: String, content: String): WriteOutcome {
        val normalized = PathSanitizer.normalize(relativePath)
        require(normalized.isNotEmpty()) { "File path must not be empty" }
        val file = resolveSafe(normalized)
        val existed = file.exists() && file.isFile
        val backup = if (existed && file.length() <= 256_000L) runCatching { file.readText() }.getOrNull() else null
        file.parentFile?.mkdirs()
        file.writeText(content, Charsets.UTF_8)
        return WriteOutcome(
            path = normalized,
            bytesWritten = content.toByteArray(Charsets.UTF_8).size,
            existedBefore = existed,
            previousContent = backup
        )
    }

    override fun deleteFile(relativePath: String): Boolean {
        val file = resolveSafe(relativePath)
        if (!file.exists()) throw IOException("Path does not exist: $relativePath")
        if (file.canonicalFile == rootDir.canonicalFile) {
            throw SecurityException("Refusing to delete workspace root directory.")
        }
        return file.deleteRecursively()
    }

    override fun resolveShareUri(relativePath: String): Uri? {
        val ctx = context ?: return null
        val file = resolveSafe(relativePath)
        if (!file.exists() || file.isDirectory) return null
        return runCatching {
            FileProvider.getUriForFile(ctx, "${ctx.packageName}.fileprovider", file)
        }.getOrNull()
    }
}
