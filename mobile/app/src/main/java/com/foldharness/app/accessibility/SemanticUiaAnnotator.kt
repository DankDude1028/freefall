package com.foldharness.app.accessibility

import kotlin.math.abs
import kotlin.math.max

/**
 * 1:1 Kotlin port of Freefall PC's `src/freefall/capture/semantic.py`.
 *
 * Pairs interactive controls (buttons, switches, checkboxes, rows) with nearby sibling text on
 * the same visual row (`#4 [switch] "Wi-Fi" {Connected · Home_5G}`) so 4B models never have to
 * match distant lines between ELEMENTS and VISIBLE_TEXT.
 */
object SemanticUiaAnnotator {

    private val ROW_ROLES = setOf("btn", "switch", "check", "tab", "item")

    fun annotateRowContext(
        interactive: List<AndroidUiElement>,
        texts: List<AndroidUiElement>,
        maxContextChars: Int = 72
    ): Map<Int, String> {
        if (interactive.isEmpty() || texts.isEmpty()) return emptyMap()
        val result = linkedMapOf<Int, String>()

        for (el in interactive) {
            if (el.role !in ROW_ROLES || el.label.isBlank()) continue
            val elLow = el.label.lowercase()
            val rowTolerance = max(28, (el.bounds.height * 0.65f).toInt()).coerceAtMost(72)

            val rowPeers = interactive.filter { p ->
                p.id != el.id && p.role in ROW_ROLES && abs(p.bounds.centerY - el.bounds.centerY) <= rowTolerance
            }
            // Skip horizontal tab/toolbar strips (3+ buttons on one row have no per-row metadata)
            if (rowPeers.size >= 3) continue

            val sameRowTexts = texts.filter { t ->
                if (t.label.isBlank() || t.id == el.id) return@filter false
                if (abs(t.bounds.centerY - el.bounds.centerY) > rowTolerance) return@filter false
                val hGap = max(0, max(t.bounds.left - el.bounds.right, el.bounds.left - t.bounds.right))
                if (hGap > 520) return@filter false
                if (rowPeers.isNotEmpty()) {
                    val myDx = abs(t.bounds.centerX - el.bounds.centerX)
                    if (rowPeers.any { p -> abs(t.bounds.centerX - p.bounds.centerX) + 48 < myDx }) {
                        return@filter false
                    }
                }
                true
            }.sortedBy { it.bounds.centerX }

            if (sameRowTexts.isEmpty()) continue

            val snippets = mutableListOf<String>()
            val seen = hashSetOf<String>()
            for (t in sameRowTexts) {
                val tl = t.label.trim()
                val tlLow = tl.lowercase()
                if (tl.isBlank() || tlLow in seen) continue
                if (tlLow in elLow || (elLow.length >= 6 && elLow in tlLow && tlLow.length <= elLow.length + 4)) continue
                seen += tlLow
                snippets += tl
            }
            if (snippets.isEmpty()) continue

            var joined = snippets.joinToString(" · ")
            if (joined.length > maxContextChars) {
                joined = joined.take(maxContextChars - 1).trimEnd() + "…"
            }
            result[el.id] = joined
        }
        return result
    }
}
