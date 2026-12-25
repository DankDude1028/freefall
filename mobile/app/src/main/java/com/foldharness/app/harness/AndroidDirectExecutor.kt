package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.tools.StorageMatch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.net.URLEncoder
import java.util.Locale

data class DirectActionPlan(
    val toolName: String,
    val arguments: JsonObject,
    val spokenReplyTemplate: (summary: String, success: Boolean) -> String
)

/**
 * Android counterpart to Freefall PC's `direct.py` + `speculative.py`.
 *
 * Resolves crisp, unambiguous spoken/typed phone commands in <80 ms with ZERO LLM hallucination:
 *  - Whole-phone recursive search ("look for my ROMs folder", "find my ROMs folder and open it")
 *  - Conversational follow-up ("open that up for me", "open it", "show me what's inside")
 *  - Direct folder open ("open my ROMs folder")
 *  - Direct Android Settings deep-links ("open wifi settings", "open battery settings", "open bluetooth")
 *  - Direct Android Alarms ("set an alarm for 6:45 am called Gym")
 *  - Direct URLs & instant YouTube / Google search ("open chrome and go to youtube.com", "search youtube for ...")
 *  - Live UIA screen actions ("tap Battery", "search for bluetooth", "type X into Y", "scroll down", "go back")
 *  - Instant app launch ("open Chrome", "launch RetroArch", "open Settings")
 *
 * All actions still flow through [SafetyClassifier] so Financial, Outgoing, Credential,
 * and Destructive targets ALWAYS trigger the crimson Confirm-Before-Fire banner.
 */
object AndroidDirectExecutor {

    private val FIND_FOLDER_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:go\s+into\s+(?:my\s+)?folders?\s+(?:and\s+)?)?(?:look\s+for|find|search(?:\s+(?:my\s+phone|all\s+files|every\s+file|storage))?\s+for|locate|where\s+is)\s+(?:my\s+|the\s+)?(.+?)(?:\s+on\s+my\s+phone)?(?:\s+and\s+(?:open|show|surface)\s+(?:it|that)(?:\s+up)?)?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val OPEN_LAST_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:open|surface|show|launch)\s+(?:that|it|this|that\s+folder|that\s+file|the\s+folder|that\s+up|it\s+up)(?:\s+(?:up\s+)?(?:for\s+me|in\s+the\s+app|in\s+files|in\s+my\s+files|right\s+now))?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val OPEN_FOLDER_BY_NAME_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:open|go\s+into|show(?:\s+me)?)\s+(?:my\s+|the\s+)?(.+?)\s+folder(?:\s+(?:for\s+me|in\s+files|in\s+my\s+files))?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val OPEN_SETTINGS_SECTION_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:open|go\s+to|show(?:\s+me)?)\s+(?:my\s+|the\s+)?(wi-?fi|bluetooth|display|brightness|battery|sound|volume|apps?|storage|accessibility|airplane(?:\s+mode)?|location|notifications?|security|about(?:\s+phone)?)\s+settings?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val SET_ALARM_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:set\s+(?:an?\s+)?alarm|wake\s+me\s+up)\s+(?:for|at)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?:\s+(?:called|labeled|named|for)\s+["']?(.+?)["']?)?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val YOUTUBE_SEARCH_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:search\s+youtube\s+for|look\s+up\s+on\s+youtube|youtube\s+search(?:\s+for)?)\s+["']?(.+?)["']?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val GOOGLE_SEARCH_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:google|search\s+(?:google|the\s+web)\s+for)\s+["']?(.+?)["']?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val OPEN_URL_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:(?:open|launch)\s+(?:chrome|browser|samsung\s+internet)\s+and\s+)?(?:open|go\s+to|visit|browse\s+to|navigate\s+to)\s+((?:https?://)?[a-z0-9.-]+\.[a-z]{2,}(?:/\S*)?)\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val OPEN_APP_RE = Regex(
        """^(?:can\s+you\s+|please\s+)?(?:open|launch|start|switch\s+to)\s+(?:the\s+)?([a-zA-Z0-9][a-zA-Z0-9 ._+&-]{1,36}?)(?:\s+app)?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val NAV_BACK_RE = Regex("""^(?:please\s+)?(?:go\s+)?back\s*[.?!]*$""", RegexOption.IGNORE_CASE)
    private val NAV_HOME_RE = Regex("""^(?:please\s+)?(?:go\s+)?home(?:\s+screen)?\s*[.?!]*$""", RegexOption.IGNORE_CASE)
    private val NAV_RECENTS_RE = Regex("""^(?:please\s+)?(?:open\s+)?(?:recents|recent\s+apps|app\s+switcher)\s*[.?!]*$""", RegexOption.IGNORE_CASE)
    private val NAV_NOTIFS_RE = Regex("""^(?:please\s+)?(?:open|pull\s+down|show)\s+notifications?\s*[.?!]*$""", RegexOption.IGNORE_CASE)
    private val NAV_QUICK_RE = Regex("""^(?:please\s+)?(?:open|pull\s+down|show)\s+quick\s+settings\s*[.?!]*$""", RegexOption.IGNORE_CASE)

    private val SCROLL_RE = Regex(
        """^(?:please\s+)?(?:scroll|swipe)\s+(down|up|left|right)(?:\s+.*)?$""",
        RegexOption.IGNORE_CASE
    )

    private val TAP_LABEL_RE = Regex(
        """^(?:please\s+)?(?:tap|click|press|hit|select)\s+(?:on\s+)?(?:the\s+)?["']?(.+?)["']?(?:\s+button)?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val TYPE_INTO_RE = Regex(
        """^(?:please\s+)?(?:type|enter|write|put)\s+["']?(.+?)["']?\s+(?:into|in)\s+(?:the\s+)?["']?(.+?)["']?(?:\s+and\s+(?:press\s+)?(?:enter|search|submit))?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    private val SEARCH_ACTIVE_SCREEN_RE = Regex(
        """^(?:please\s+)?search(?:\s+(?:settings|here|this\s+app|page))?\s+for\s+["']?(.+?)["']?\s*[.?!]*$""",
        RegexOption.IGNORE_CASE
    )

    // Multi-clause / complex file-organization commands should always route to the full AgentHarness LLM loop
    private val MULTI_STEP_GUARD_RE = Regex(
        """\b(and\s+then|then\s+|after\s+that|summarize|organize|move\s+.+\s+into|rename|delete|create\s+a?\s*folder|write\s+a?\s*file|until\s+you\s+see)\b""",
        RegexOption.IGNORE_CASE
    )

    fun resolve(
        prompt: String,
        lastFoundMatches: List<StorageMatch>,
        liveSnapshot: AndroidUiSnapshot?
    ): DirectActionPlan? {
        val trimmed = prompt.trim()
        if (trimmed.isEmpty()) return null
        if (MULTI_STEP_GUARD_RE.containsMatchIn(trimmed)) return null

        // 1. Conversational follow-up: "open that up for me" / "open it"
        if (OPEN_LAST_RE.matches(trimmed) && lastFoundMatches.isNotEmpty()) {
            val top = lastFoundMatches.first()
            val wantsSystemFiles = trimmed.contains("files", ignoreCase = true)
            return if (top.isDirectory) {
                DirectActionPlan(
                    toolName = "open_folder",
                    arguments = buildJsonObject {
                        put("path", top.absolutePath)
                        put("launch_files_app", wantsSystemFiles)
                    },
                    spokenReplyTemplate = { summary, ok ->
                        if (ok) "Opened your ${top.name} folder right here in Freefall. $summary"
                        else "I couldn't open ${top.name}: $summary"
                    }
                )
            } else {
                DirectActionPlan(
                    toolName = "open_file",
                    arguments = buildJsonObject { put("path", top.absolutePath) },
                    spokenReplyTemplate = { summary, ok ->
                        if (ok) "Opening ${top.name} now." else summary
                    }
                )
            }
        }

        // 2. Direct Android Alarm ("set an alarm for 6:45 am called Gym")
        SET_ALARM_RE.matchEntire(trimmed)?.let { m ->
            var hour = m.groupValues[1].toIntOrNull() ?: return@let
            val minute = m.groupValues[2].toIntOrNull() ?: 0
            val ampm = m.groupValues[3].lowercase(Locale.US).replace(".", "")
            val label = m.groupValues[4].trim().ifBlank { "Freefall Alarm" }
            if (ampm == "pm" && hour in 1..11) hour += 12
            if (ampm == "am" && hour == 12) hour = 0
            if (hour in 0..23 && minute in 0..59) {
                return DirectActionPlan(
                    toolName = "set_alarm",
                    arguments = buildJsonObject {
                        put("hour", hour)
                        put("minute", minute)
                        put("message", label)
                    },
                    spokenReplyTemplate = { summary, ok -> if (ok) "$summary." else summary }
                )
            }
        }

        // 3. Direct Android Settings deep-link ("open wifi settings", "open battery settings")
        OPEN_SETTINGS_SECTION_RE.matchEntire(trimmed)?.let { m ->
            val section = m.groupValues[1].trim().lowercase(Locale.US)
            return DirectActionPlan(
                toolName = "open_settings",
                arguments = buildJsonObject { put("section", section) },
                spokenReplyTemplate = { summary, ok -> if (ok) "Opened $section settings." else summary }
            )
        }

        // 4. Instant YouTube / Google search URL fast-paths (exact Freefall PC prompts.py tip!)
        YOUTUBE_SEARCH_RE.matchEntire(trimmed)?.let { m ->
            val q = m.groupValues[1].trim()
            if (q.isNotEmpty()) {
                val encoded = URLEncoder.encode(q, "UTF-8")
                return DirectActionPlan(
                    toolName = "open_url",
                    arguments = buildJsonObject { put("url", "https://www.youtube.com/results?search_query=$encoded") },
                    spokenReplyTemplate = { summary, ok -> if (ok) "Searching YouTube for $q." else summary }
                )
            }
        }
        GOOGLE_SEARCH_RE.matchEntire(trimmed)?.let { m ->
            val q = m.groupValues[1].trim()
            if (q.isNotEmpty()) {
                val encoded = URLEncoder.encode(q, "UTF-8")
                return DirectActionPlan(
                    toolName = "open_url",
                    arguments = buildJsonObject { put("url", "https://www.google.com/search?q=$encoded") },
                    spokenReplyTemplate = { summary, ok -> if (ok) "Searching Google for $q." else summary }
                )
            }
        }

        // 5. Open URL (including "open chrome and go to youtube.com")
        OPEN_URL_RE.matchEntire(trimmed)?.let { m ->
            val url = m.groupValues[1].trim()
            return DirectActionPlan(
                toolName = "open_url",
                arguments = buildJsonObject { put("url", url) },
                spokenReplyTemplate = { summary, ok -> if (ok) "Opening $url." else summary }
            )
        }

        // 6. Whole-phone recursive search: "look for my ROMs folder" / "find my ROMs folder and open it"
        FIND_FOLDER_RE.matchEntire(trimmed)?.let { m ->
            val rawTarget = m.groupValues[1].trim()
            val foldersOnly = rawTarget.contains("folder", ignoreCase = true) ||
                rawTarget.contains("directory", ignoreCase = true) ||
                trimmed.contains("folder", ignoreCase = true)
            val cleaned = rawTarget
                .replace(Regex("""\b(folder|directory|dir|files?)\b""", RegexOption.IGNORE_CASE), "")
                .trim()
            if (cleaned.isNotEmpty()) {
                return DirectActionPlan(
                    toolName = "find_on_phone",
                    arguments = buildJsonObject {
                        put("query", cleaned)
                        put("folders_only", foldersOnly)
                    },
                    spokenReplyTemplate = { summary, ok ->
                        if (ok) {
                            "$summary. I surfaced it for you — say \"open that up\" or tap any item to launch it!"
                        } else {
                            "I searched your entire phone storage for \"$cleaned\" and didn't find a match. Make sure All-Files Storage access is enabled."
                        }
                    }
                )
            }
        }

        // 7. Direct folder open by name: "open my ROMs folder"
        OPEN_FOLDER_BY_NAME_RE.matchEntire(trimmed)?.let { m ->
            val folderQuery = m.groupValues[1].trim()
            val wantsSystemFiles = trimmed.contains("files", ignoreCase = true)
            if (folderQuery.isNotEmpty()) {
                return DirectActionPlan(
                    toolName = "open_folder",
                    arguments = buildJsonObject {
                        put("path", folderQuery)
                        put("launch_files_app", wantsSystemFiles)
                    },
                    spokenReplyTemplate = { summary, ok ->
                        if (ok) "Opened your $folderQuery folder! $summary"
                        else "I couldn't locate a folder named $folderQuery on your phone storage."
                    }
                )
            }
        }

        // 8. System Navigation shortcuts
        when {
            NAV_BACK_RE.matches(trimmed) -> return navPlan("back", "Going back.")
            NAV_HOME_RE.matches(trimmed) -> return navPlan("home", "Going home.")
            NAV_RECENTS_RE.matches(trimmed) -> return navPlan("recents", "Opening recent apps.")
            NAV_NOTIFS_RE.matches(trimmed) -> return navPlan("notifications", "Pulling down notifications.")
            NAV_QUICK_RE.matches(trimmed) -> return navPlan("quick_settings", "Opening quick settings.")
        }

        // 9. Scroll / swipe
        SCROLL_RE.matchEntire(trimmed)?.let { m ->
            val dir = m.groupValues[1].lowercase(Locale.US)
            return DirectActionPlan(
                toolName = "scroll_screen",
                arguments = buildJsonObject { put("direction", dir) },
                spokenReplyTemplate = { summary, ok -> if (ok) "Scrolled $dir." else summary }
            )
        }

        // 10. Live UIA screen actions (search active app, type into field, or tap by ranked label)
        if (liveSnapshot != null && liveSnapshot.elements.isNotEmpty()) {
            SEARCH_ACTIVE_SCREEN_RE.matchEntire(trimmed)?.let { m ->
                val query = m.groupValues[1].trim()
                val searchField = liveSnapshot.elements.firstOrNull { el ->
                    el.label.contains("search", ignoreCase = true) ||
                        el.resourceId.contains("search", ignoreCase = true)
                } ?: liveSnapshot.elements.firstOrNull { it.editable }
                if (searchField != null && query.isNotEmpty()) {
                    return DirectActionPlan(
                        toolName = "type_id",
                        arguments = buildJsonObject {
                            put("id", searchField.id)
                            put("text", query)
                            put("clear", true)
                            put("enter", true)
                        },
                        spokenReplyTemplate = { summary, ok -> if (ok) "Searched for $query." else summary }
                    )
                }
            }

            TYPE_INTO_RE.matchEntire(trimmed)?.let { m ->
                val text = m.groupValues[1].trim()
                val fieldLabel = m.groupValues[2].trim()
                val wantsEnter = trimmed.contains("enter", ignoreCase = true) ||
                    trimmed.contains("search", ignoreCase = true) ||
                    trimmed.contains("submit", ignoreCase = true)
                val target = liveSnapshot.findByLabel(fieldLabel, editableOnly = true)
                    ?: liveSnapshot.findByLabel(fieldLabel, editableOnly = false)
                if (target != null) {
                    return DirectActionPlan(
                        toolName = "type_id",
                        arguments = buildJsonObject {
                            put("id", target.id)
                            put("text", text)
                            put("clear", true)
                            put("enter", wantsEnter)
                        },
                        spokenReplyTemplate = { summary, ok -> if (ok) "Typed into ${target.label}." else summary }
                    )
                }
            }

            TAP_LABEL_RE.matchEntire(trimmed)?.let { m ->
                val rawLabel = m.groupValues[1].trim()
                val match = liveSnapshot.findByLabel(rawLabel)
                if (match != null) {
                    return DirectActionPlan(
                        toolName = "tap_id",
                        arguments = buildJsonObject { put("id", match.id) },
                        spokenReplyTemplate = { summary, ok -> if (ok) "Tapped ${match.label}." else summary }
                    )
                }
            }
        }

        // 11. Launch installed Android app ("open Chrome", "launch RetroArch", "open Settings")
        OPEN_APP_RE.matchEntire(trimmed)?.let { m ->
            val candidate = m.groupValues[1].trim()
            val forbiddenWords = setOf("that", "it", "this", "folder", "file", "my", "the", "up")
            if (candidate.isNotEmpty() && candidate.lowercase(Locale.US) !in forbiddenWords) {
                return DirectActionPlan(
                    toolName = "open_app",
                    arguments = buildJsonObject { put("app_name", candidate) },
                    spokenReplyTemplate = { summary, ok ->
                        if (ok) "Launching $candidate." else summary
                    }
                )
            }
        }

        return null
    }

    private fun navPlan(action: String, spoken: String) = DirectActionPlan(
        toolName = "press_nav",
        arguments = buildJsonObject { put("action", action) },
        spokenReplyTemplate = { summary, ok -> if (ok) spoken else summary }
    )
}
