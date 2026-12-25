package com.foldharness.app.tools

import android.content.Context
import android.net.Uri
import android.webkit.MimeTypeMap
import androidx.documentfile.provider.DocumentFile
import java.io.IOException

/**
 * Real Android Storage Access Framework (SAF) backend operating on a persisted
 * `ACTION_OPEN_DOCUMENT_TREE` workspace grant without requiring root or special permissions.
 */
class SafWorkspaceBackend(
    private val context: Context,
    private val treeUri: Uri
) : WorkspaceBackend {

    private fun rootDoc(): DocumentFile =
        DocumentFile.fromTreeUri(context, treeUri)
            ?: throw IOException("SAF workspace grant is no longer accessible. Please re-select the folder.")

    override val displayLabel: String
        get() = runCatching { rootDoc().name ?: treeUri.lastPathSegment ?: "SAF Folder" }
            .getOrDefault("SAF Folder")

    override val modeLabel: String = "SAF DocumentTree"

    override val absoluteRootHint: String
        get() {
            val decoded = Uri.decode(treeUri.toString())
            val docPart = decoded.substringAfter("/tree/", "")
            return when {
                docPart.startsWith("primary:") -> "/storage/emulated/0/" + docPart.removePrefix("primary:")
                docPart.isNotBlank() -> docPart
                else -> displayLabel
            }
        }

    private fun findDoc(relativePath: String): DocumentFile? {
        val normalized = PathSanitizer.normalize(relativePath)
        if (normalized.isEmpty()) return rootDoc()
        var current = rootDoc()
        for (segment in normalized.split("/")) {
            current = current.findFile(segment) ?: return null
        }
        return current
    }

    private fun ensureDir(relativePath: String): DocumentFile {
        val normalized = PathSanitizer.normalize(relativePath)
        if (normalized.isEmpty()) return rootDoc()
        var current = rootDoc()
        for (segment in normalized.split("/")) {
            val existing = current.findFile(segment)
            current = when {
                existing != null && existing.isDirectory -> existing
                existing != null -> throw IOException("Path segment '$segment' is a file, not a directory")
                else -> current.createDirectory(segment)
                    ?: throw IOException("Failed to create SAF directory '$segment'")
            }
        }
        return current
    }

    private fun toEntry(doc: DocumentFile, relativePath: String): WorkspaceEntry =
        WorkspaceEntry(
            name = doc.name ?: PathSanitizer.nameOf(relativePath),
            relativePath = relativePath,
            isDirectory = doc.isDirectory,
            sizeBytes = if (doc.isDirectory) 0L else doc.length(),
            lastModifiedMs = doc.lastModified(),
            mimeType = doc.type
        )

    private fun guessMimeType(name: String): String {
        val ext = name.substringAfterLast('.', "").lowercase()
        if (ext.isEmpty()) return "application/octet-stream"
        return MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "text/plain"
    }

    override fun listDir(relativePath: String, recursive: Boolean): List<WorkspaceEntry> {
        val normalized = PathSanitizer.normalize(relativePath)
        val dir = findDoc(normalized) ?: throw IOException("Directory not found: $normalized")
        if (!dir.isDirectory) throw IOException("Not a directory: $normalized")

        val out = mutableListOf<WorkspaceEntry>()
        fun collect(node: DocumentFile, prefix: String) {
            val children = node.listFiles()
                .sortedWith(compareByDescending<DocumentFile> { it.isDirectory }.thenBy { (it.name ?: "").lowercase() })
            for (child in children) {
                if (out.size >= 400) return
                val childName = child.name ?: continue
                val childRel = if (prefix.isEmpty()) childName else "$prefix/$childName"
                out.add(toEntry(child, childRel))
                if (recursive && child.isDirectory) {
                    collect(child, childRel)
                }
            }
        }
        collect(dir, normalized)
        return out
    }

    override fun findFiles(query: String, relativePath: String): List<WorkspaceEntry> {
        val needle = query.trim().lowercase()
        val globRegex = if (needle.contains("*") || needle.contains("?")) {
            Regex(
                "^" + needle.replace(".", "\\.").replace("*", ".*").replace("?", ".") + "$",
                RegexOption.IGNORE_CASE
            )
        } else {
            null
        }
        return listDir(relativePath, recursive = true)
            .filter { entry ->
                if (globRegex != null) globRegex.matches(entry.name)
                else entry.name.lowercase().contains(needle) || entry.relativePath.lowercase().contains(needle)
            }
            .take(100)
    }

    override fun readFile(relativePath: String, maxChars: Int): String {
        val normalized = PathSanitizer.normalize(relativePath)
        val doc = findDoc(normalized) ?: throw IOException("File not found: $normalized")
        if (doc.isDirectory) throw IOException("Cannot read a directory: $normalized")
        val text = context.contentResolver.openInputStream(doc.uri)?.bufferedReader(Charsets.UTF_8)?.use {
            it.readText()
        } ?: throw IOException("Unable to open input stream for $normalized")
        return if (text.length > maxChars) {
            text.take(maxChars) + "\n... [truncated at $maxChars chars, total=${text.length}]"
        } else {
            text
        }
    }

    override fun fileInfo(relativePath: String): WorkspaceEntry {
        val normalized = PathSanitizer.normalize(relativePath)
        val doc = findDoc(normalized) ?: throw IOException("Path not found: $normalized")
        return toEntry(doc, normalized)
    }

    override fun createFolder(relativePath: String): WorkspaceEntry {
        val normalized = PathSanitizer.normalize(relativePath)
        require(normalized.isNotEmpty()) { "Folder path must not be empty" }
        val dir = ensureDir(normalized)
        return toEntry(dir, normalized)
    }

    override fun moveFile(sourcePath: String, destinationPath: String): MoveOutcome {
        val normSrc = PathSanitizer.normalize(sourcePath)
        val srcDoc = findDoc(normSrc) ?: throw IOException("Source not found: $normSrc")

        val normDest = PathSanitizer.normalize(destinationPath)
        val existingDest = findDoc(normDest)
        val (targetParentPath, targetFileName) = if (existingDest != null && existingDest.isDirectory) {
            normDest to (srcDoc.name ?: PathSanitizer.nameOf(normSrc))
        } else {
            PathSanitizer.parentOf(normDest) to PathSanitizer.nameOf(normDest)
        }

        // Fast path: rename in place when parent directory is identical
        if (PathSanitizer.parentOf(normSrc) == targetParentPath) {
            if (!srcDoc.renameTo(targetFileName)) {
                throw IOException("Failed to rename $normSrc to $targetFileName")
            }
            val finalRel = if (targetParentPath.isEmpty()) targetFileName else "$targetParentPath/$targetFileName"
            return MoveOutcome(sourcePath = normSrc, destinationPath = finalRel)
        }

        // Cross-directory SAF move: stream-copy into destination tree then delete source
        val copied = copyFile(normSrc, destinationPath)
        if (!srcDoc.delete()) {
            throw IOException("Copied to ${copied.destinationPath}, but failed to delete source $normSrc")
        }
        return copied
    }

    override fun copyFile(sourcePath: String, destinationPath: String): MoveOutcome {
        val normSrc = PathSanitizer.normalize(sourcePath)
        val srcDoc = findDoc(normSrc) ?: throw IOException("Source not found: $normSrc")

        val normDest = PathSanitizer.normalize(destinationPath)
        val existingDest = findDoc(normDest)
        val (targetParentPath, targetName) = if (existingDest != null && existingDest.isDirectory) {
            normDest to (srcDoc.name ?: PathSanitizer.nameOf(normSrc))
        } else {
            PathSanitizer.parentOf(normDest) to PathSanitizer.nameOf(normDest)
        }
        val parentDoc = ensureDir(targetParentPath)
        copyRecursive(srcDoc, parentDoc, targetName)

        val finalRel = if (targetParentPath.isEmpty()) targetName else "$targetParentPath/$targetName"
        return MoveOutcome(sourcePath = normSrc, destinationPath = finalRel)
    }

    private fun copyRecursive(src: DocumentFile, destParent: DocumentFile, targetName: String) {
        if (src.isDirectory) {
            val destDir = destParent.findFile(targetName)?.takeIf { it.isDirectory }
                ?: destParent.createDirectory(targetName)
                ?: throw IOException("Failed to create SAF folder '$targetName'")
            for (child in src.listFiles()) {
                val childName = child.name ?: continue
                copyRecursive(child, destDir, childName)
            }
        } else {
            destParent.findFile(targetName)?.delete()
            val mime = src.type ?: guessMimeType(targetName)
            val created = destParent.createFile(mime, targetName)
                ?: throw IOException("Failed to create SAF file '$targetName'")
            context.contentResolver.openInputStream(src.uri)?.use { input ->
                context.contentResolver.openOutputStream(created.uri, "wt")?.use { output ->
                    input.copyTo(output)
                } ?: throw IOException("Failed to open SAF output stream for '$targetName'")
            } ?: throw IOException("Failed to open SAF input stream for '${src.name}'")
        }
    }

    override fun renameFile(sourcePath: String, newName: String): RenameOutcome {
        require(!newName.contains("/") && !newName.contains("\\") && newName != "..") {
            "new_name must be a single filename without slashes"
        }
        val normSrc = PathSanitizer.normalize(sourcePath)
        val srcDoc = findDoc(normSrc) ?: throw IOException("Source not found: $normSrc")
        if (!srcDoc.renameTo(newName)) {
            throw IOException("Failed to rename '$normSrc' to '$newName'")
        }
        val parent = PathSanitizer.parentOf(normSrc)
        val newRel = if (parent.isEmpty()) newName else "$parent/$newName"
        return RenameOutcome(oldPath = normSrc, newPath = newRel)
    }

    override fun writeFile(relativePath: String, content: String): WriteOutcome {
        val normalized = PathSanitizer.normalize(relativePath)
        require(normalized.isNotEmpty()) { "File path must not be empty" }
        val parentPath = PathSanitizer.parentOf(normalized)
        val fileName = PathSanitizer.nameOf(normalized)
        val parentDoc = ensureDir(parentPath)

        val existing = parentDoc.findFile(fileName)
        val existedBefore = existing != null && !existing.isDirectory
        val backup = if (existing != null && !existing.isDirectory && existing.length() <= 256_000L) {
            runCatching { readFile(normalized, 256_000) }.getOrNull()
        } else {
            null
        }

        val target = if (existing != null && !existing.isDirectory) {
            existing
        } else {
            parentDoc.createFile(guessMimeType(fileName), fileName)
                ?: throw IOException("Failed to create SAF file: $normalized")
        }

        val bytes = content.toByteArray(Charsets.UTF_8)
        context.contentResolver.openOutputStream(target.uri, "wt")?.use { out ->
            out.write(bytes)
        } ?: throw IOException("Failed to open output stream for $normalized")

        return WriteOutcome(
            path = normalized,
            bytesWritten = bytes.size,
            existedBefore = existedBefore,
            previousContent = backup
        )
    }

    override fun deleteFile(relativePath: String): Boolean {
        val normalized = PathSanitizer.normalize(relativePath)
        if (normalized.isEmpty()) throw SecurityException("Refusing to delete SAF workspace root.")
        val doc = findDoc(normalized) ?: throw IOException("Path not found: $normalized")
        return doc.delete()
    }

    override fun resolveShareUri(relativePath: String): Uri? {
        val doc = findDoc(relativePath) ?: return null
        return if (doc.isDirectory) null else doc.uri
    }
}
