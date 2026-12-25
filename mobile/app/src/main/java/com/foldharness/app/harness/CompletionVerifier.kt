package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiSnapshot

enum class VerificationStatus { CONFIRMED, UNCONFIRMED, CONTRADICTED }

data class ActionRecord(
    val op: String,
    val ok: Boolean,
    val note: String = "",
    val role: String = "",
    val name: String = "",
    val text: String = "",
    val submits: Boolean = false,
    val isPassword: Boolean = false,
    val checkedBefore: Boolean? = null,
    val textsBefore: Set<String> = emptySet()
)

data class VerificationVerdict(
    val status: VerificationStatus,
    val evidence: List<String> = emptyList(),
    val problem: String = ""
)

/**
 * 1:1 Kotlin port of Freefall PC's `src/freefall/agent/verify.py`.
 *
 * Checks a finished task against what is actually on the Android screen before calling it
 * confirmed — zero extra LLM calls, pure live UIA tree inspection.
 */
object CompletionVerifier {

    private val PASSIVE_OPS = setOf("wait", "scroll", "scroll_screen", "annotate", "read_screen", "lookup", "remember")

    private val FILE_AND_INTENT_OPS = setOf(
        "find_on_phone", "list_dir", "find_files", "read_file", "file_info", "open_folder", "open_file",
        "create_folder", "move_file", "copy_file", "rename_file", "write_file", "delete_file",
        "set_alarm", "create_note", "share_file"
    )

    private val SUCCESS_RE = Regex(
        """\b(saved|submitted|sent|success(?:ful(?:ly)?)?|added|updated|created|booked|scheduled|cancell?ed|complete[d]?|confirmed|applied|approved|denied|renamed|locked|verified|removed|deleted|done|thank you|connected|enabled|disabled)\b""",
        RegexOption.IGNORE_CASE
    )
    private val ERROR_RE = Regex(
        """\b(error|failed|failure|invalid|incorrect|(?:is|are) required|required field|try again|unable to|could not|couldn'?t|not allowed|denied access|access denied)\b""",
        RegexOption.IGNORE_CASE
    )

    private val APP_STOP_WORDS = setOf(
        "launched", "opened", "started", "focused", "uri", "folder", "android", "http", "https", "www", "com", "settings"
    )

    private fun squash(text: String): String =
        text.replace(Regex("""[\W_]+"""), "").lowercase()

    private fun appWords(note: String): Set<String> =
        Regex("""[a-z0-9]{4,}""").findAll(note.lowercase())
            .map { it.value }
            .filter { it !in APP_STOP_WORDS }
            .toSet()

    fun verify(
        goal: String,
        records: List<ActionRecord>,
        snap: AndroidUiSnapshot?
    ): VerificationVerdict {
        val acts = records.filter { it.op !in PASSIVE_OPS }
        if (acts.isEmpty()) return VerificationVerdict(VerificationStatus.UNCONFIRMED)

        val last = acts.last()
        if (!last.ok) {
            return VerificationVerdict(
                status = VerificationStatus.CONTRADICTED,
                problem = "The last action failed: ${last.note.take(120)}"
            )
        }

        val evidence = mutableListOf<String>()

        if (last.op in FILE_AND_INTENT_OPS && last.ok) {
            evidence += last.note.take(80).ifBlank { "${last.op} succeeded" }
            return VerificationVerdict(VerificationStatus.CONFIRMED, evidence)
        }

        if (snap == null || snap.elements.isEmpty()) {
            return if (evidence.isNotEmpty()) {
                VerificationVerdict(VerificationStatus.CONFIRMED, evidence)
            } else {
                VerificationVerdict(VerificationStatus.UNCONFIRMED)
            }
        }

        // 1. Typed input fields that weren't navigated away from should still show the typed text.
        val pending = linkedMapOf<String, ActionRecord>()
        for (r in acts) {
            if (r.op == "type_id" && r.ok && r.role == "input" && r.name.isNotBlank() && !r.isPassword && !r.submits) {
                pending[r.name] = r
            } else if (r.op in setOf("tap_id", "tap_text", "tap_xy", "open_app", "open_url", "open_settings", "press_nav") || r.submits) {
                pending.clear()
            }
        }
        var matched = 0
        for ((name, rec) in pending) {
            val fields = snap.elements.filter { it.role == "input" && it.label == name }
            if (fields.size != 1) continue
            val currentVal = fields[0].value.ifBlank { fields[0].label }
            val have = squash(currentVal.trimEnd('…'))
            val want = squash(rec.text)
            if (have.isBlank() || want.isBlank()) continue
            if (have in want || want in have) {
                matched++
            } else {
                return VerificationVerdict(
                    status = VerificationStatus.CONTRADICTED,
                    problem = "\"$name\" shows \"${currentVal.take(48)}\", not \"${rec.text.take(48)}\""
                )
            }
        }
        if (matched > 0) {
            evidence += "$matched field${if (matched > 1) "s" else ""} match"
        }

        // 2. Fresh error or success text after a tap/submit.
        if (last.op in setOf("tap_id", "tap_text", "tap_xy", "press_nav") || last.submits) {
            val nowTexts = snap.elements.mapNotNull { it.label.takeIf { l -> l.isNotBlank() } }
            val fresh = nowTexts.filter { it !in last.textsBefore }
            for (t in fresh) {
                if (ERROR_RE.containsMatchIn(t)) {
                    return VerificationVerdict(
                        status = VerificationStatus.CONTRADICTED,
                        problem = "The screen now says \"${t.take(110)}\""
                    )
                }
            }
            val good = fresh.firstOrNull { SUCCESS_RE.containsMatchIn(it) }
            if (good != null) {
                evidence += "Screen says \"${good.take(60)}\""
            }
        }

        // 3. Toggle / switch / checkbox state flipped!
        for (r in acts) {
            if ((r.role == "switch" || r.role == "check") && r.checkedBefore != null && r.ok) {
                val box = snap.elements.firstOrNull {
                    (it.role == "switch" || it.role == "check") && it.label.equals(r.name, ignoreCase = true)
                }
                val nowChecked = box?.checked
                if (nowChecked != null && nowChecked != r.checkedBefore) {
                    evidence += "\"${r.name.take(40)}\" is ${if (nowChecked) "on" else "off"}"
                }
            }
        }

        // 4. App / Settings / URL opened and now in foreground.
        if (last.op in setOf("open_app", "open_settings", "open_url")) {
            val hay = "${snap.packageName} ${snap.windowTitle} ${snap.elements.take(10).joinToString(" ") { it.label }}".lowercase()
            val words = appWords("${last.text} ${last.note} $goal")
            val openedBrowser = last.op == "open_url" && ("chrome" in hay || "browser" in hay || "internet" in hay || "youtube" in hay)
            val openedSettings = last.op == "open_settings" && ("settings" in snap.packageName.lowercase() || words.any { it in hay })
            if (openedBrowser || openedSettings || words.any { it in hay }) {
                val screenName = snap.windowTitle.ifBlank { snap.packageName.substringAfterLast('.') }
                evidence += "\"${screenName.take(44)}\" is open"
            }
        }

        // 5. Screen transitioned cleanly after a tap (e.g., opened a sub-page in Settings).
        if (evidence.isEmpty() && last.op in setOf("tap_id", "tap_text") && last.textsBefore.isNotEmpty()) {
            val nowSet = snap.visibleTextSet()
            val freshCount = nowSet.count { it !in last.textsBefore }
            if (freshCount >= 2 && last.name.isNotBlank()) {
                evidence += "Opened \"${last.name.take(44)}\""
            }
        }

        return if (evidence.isNotEmpty()) {
            VerificationVerdict(VerificationStatus.CONFIRMED, evidence)
        } else {
            VerificationVerdict(VerificationStatus.UNCONFIRMED)
        }
    }
}
