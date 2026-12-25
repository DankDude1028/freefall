package com.foldharness.app.accessibility

import java.util.Locale

data class UiRect(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int
) {
    val width: Int get() = (right - left).coerceAtLeast(0)
    val height: Int get() = (bottom - top).coerceAtLeast(0)
    val centerX: Int get() = left + width / 2
    val centerY: Int get() = top + height / 2
    val area: Long get() = width.toLong().coerceAtLeast(1L) * height.toLong().coerceAtLeast(1L)

    fun contains(x: Int, y: Int): Boolean = width > 0 && height > 0 && x in left..right && y in top..bottom
}

data class AndroidUiElement(
    val id: Int,
    val role: String, // "btn" | "input" | "switch" | "tab" | "item" | "text" | "scroll"
    val label: String,
    val resourceId: String = "",
    val bounds: UiRect,
    val clickable: Boolean = false,
    val editable: Boolean = false,
    val scrollable: Boolean = false,
    val focused: Boolean = false,
    val isPassword: Boolean = false,
    val checked: Boolean? = null,
    val value: String = ""
)

data class AndroidUiSnapshot(
    val packageName: String,
    val windowTitle: String,
    val screenWidth: Int,
    val screenHeight: Int,
    val elements: List<AndroidUiElement>,
    val visibleText: String,
    val timestampMs: Long = System.currentTimeMillis()
) {
    fun getById(id: Int): AndroidUiElement? = elements.firstOrNull { it.id == id }

    fun hitTest(x: Int, y: Int): AndroidUiElement? {
        var best: AndroidUiElement? = null
        var bestArea = Long.MAX_VALUE
        for (el in elements) {
            if (el.bounds.contains(x, y) && el.bounds.area < bestArea) {
                best = el
                bestArea = el.bounds.area
            }
        }
        return best
    }

    /**
     * Ranked lookup by visible label (exact > startsWith > word-boundary > contains),
     * matching Freefall PC's conservative UIA resolver.
     */
    fun findByLabel(query: String, editableOnly: Boolean = false): AndroidUiElement? {
        val needle = query.trim().lowercase(Locale.US)
        if (needle.isEmpty()) return null
        val pool = if (editableOnly) elements.filter { it.editable } else elements
        if (pool.isEmpty()) return null

        pool.firstOrNull { it.label.trim().lowercase(Locale.US) == needle }?.let { return it }
        pool.firstOrNull { it.label.trim().lowercase(Locale.US).startsWith(needle) }?.let { return it }
        val wordRe = Regex("""(?<!\w)${Regex.escape(needle)}(?!\w)""", RegexOption.IGNORE_CASE)
        pool.firstOrNull { wordRe.containsMatchIn(it.label) }?.let { return it }
        pool.firstOrNull { it.label.lowercase(Locale.US).contains(needle) }?.let { return it }
        return pool.firstOrNull { it.resourceId.lowercase(Locale.US).contains(needle) }
    }

    /** Signature set of current interactive controls for zero-effect click & stage-change detection. */
    fun interactiveSignatureSet(): Set<String> = elements
        .asSequence()
        .filter { it.role != "text" && it.label.isNotBlank() }
        .map { "${it.role}:${it.label.lowercase(Locale.US)}" }
        .toSet()

    fun visibleTextSet(): Set<String> = visibleText
        .split(" | ", "\n")
        .asSequence()
        .map { it.trim() }
        .filter { it.isNotEmpty() }
        .toSet()

    /**
     * Compact Freefall-PC-parity UIA prompt formatting (`uia.py`):
     * `ACTIVE_APP`, numbered `ELEMENTS` with values, checked/focused flags, normalized @(x,y),
     * optional `avoidKeys` annotations for no-effect controls, and `VISIBLE_TEXT`.
     */
    fun toCompactPromptText(
        maxElements: Int = 65,
        avoidKeys: Map<Pair<String, String>, String> = emptyMap()
    ): String = buildString {
        appendLine("ACTIVE_APP: $packageName (${windowTitle.ifBlank { "Screen" }}) ${screenWidth}x${screenHeight}")
        val shown = elements.take(maxElements)
        val interactive = shown.filter { it.role != "text" }
        val textNodes = elements.filter { it.role == "text" }
        val rowContext = SemanticUiaAnnotator.annotateRowContext(interactive, textNodes)
        if (shown.isEmpty()) {
            appendLine("ELEMENTS: <none visible in current viewport — scroll or open_app>")
        } else {
            appendLine("ELEMENTS (${shown.size} interactive):")
            for (el in shown) {
                val safeLabel = if (el.isPassword) "[PASSWORD FIELD]" else el.label.replace("\n", " ").take(68)
                val valPart = when {
                    el.isPassword && el.editable -> " val=[PASSWORD]"
                    el.value.isNotBlank() && el.value != el.label -> " val=\"${el.value.replace("\n", " ").take(44)}\""
                    else -> ""
                }
                val flags = buildList {
                    if (el.checked != null) add(if (el.checked) "checked" else "unchecked")
                    if (el.focused) add("focused")
                    if (el.isPassword) add("password")
                }.joinToString(",")
                val flagSuffix = if (flags.isNotEmpty()) " [$flags]" else ""
                val ctxPart = rowContext[el.id]?.let { " {$it}" }.orEmpty()
                val nx = if (screenWidth > 0) (el.bounds.centerX * 1000 / screenWidth) else 500
                val ny = if (screenHeight > 0) (el.bounds.centerY * 1000 / screenHeight) else 500
                val avoidNote = avoidKeys[el.role to el.label.lowercase(Locale.US)]
                    ?.let { " *$it*" }
                    .orEmpty()
                appendLine("  #${el.id} [${el.role}] \"$safeLabel\"$valPart$flagSuffix$ctxPart @($nx,$ny)$avoidNote")
            }
        }
        if (visibleText.isNotBlank()) {
            appendLine("VISIBLE_TEXT:")
            appendLine(visibleText.take(1000))
        }
    }
}
