package com.foldharness.app.harness

import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.UiRect
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull

enum class RiskCategory(val bannerTag: String, val confirmVerb: String) {
    NONE("", "Allow"),
    FINANCIAL("FINANCIAL GUARD", "Pay"),
    OUTGOING("OUTGOING GUARD", "Send"),
    DESTRUCTIVE("DESTRUCTIVE GUARD", "Delete"),
    CREDENTIALS("CREDENTIALS GUARD", "Continue"),
    SHELL("SYSTEM GUARD", "Allow")
}

data class RiskAssessment(
    val requiresConfirm: Boolean,
    val category: RiskCategory = RiskCategory.NONE,
    val reason: String = "",
    val targetRect: UiRect? = null,
    val plainAction: String = ""
)

/**
 * 1:1 Kotlin port of Freefall PC's consequence-based safety classifier (`src/freefall/agent/safety.py`).
 * Gates financial, outgoing messaging (including Enter in chat apps), destructive, credential, and
 * system actions with plain-language explanations and stale-target verification.
 */
object SafetyClassifier {
    private val FINANCIAL_RE = Regex(
        """\b(pay|pay now|buy|buy now|purchase|checkout|place order|confirm order|complete order|transfer|send money|wire|donate|subscribe|authorize payment|charge card|submit payment)\b""",
        RegexOption.IGNORE_CASE
    )
    private val PAYMENT_COMMIT_RE = Regex(
        """\b(pay now|pay \W?\d|buy now|place (?:your )?order|confirm (?:order|payment|purchase)|complete (?:order|purchase)|submit payment|authorize payment|send money|confirm transfer)""",
        RegexOption.IGNORE_CASE
    )
    private val OUTGOING_RE = Regex(
        """\b(send|post|publish|tweet|reply|send email|send message|broadcast|share publicly|submit form)\b""",
        RegexOption.IGNORE_CASE
    )
    private val DESTRUCTIVE_RE = Regex(
        """\b(delete|remove permanently|empty trash|format|erase|wipe|uninstall|factory reset|destroy|terminate|shut down|shutdown|reset phone)\b""",
        RegexOption.IGNORE_CASE
    )
    private val SEARCH_FIELD_RE = Regex(
        """\b(search|find|filter|address|url|query|jump to|go to|look up)\b""",
        RegexOption.IGNORE_CASE
    )
    private val CHAT_APP_HINTS = listOf(
        "messages", "mms", "whatsapp", "telegram", "signal", "slack", "discord", "teams",
        "messenger", "instagram", "twitter", "x.android", "reddit", "facebook", "linkedin"
    )
    private val MAIL_APP_HINTS = listOf("mail", "gmail", "outlook", "thunderbird")
    private val OUTGOING_APP_HINTS = MAIL_APP_HINTS + CHAT_APP_HINTS

    fun assess(
        toolName: String,
        args: JsonObject,
        uiSnapshot: AndroidUiSnapshot?
    ): RiskAssessment {
        val op = toolName.trim().lowercase()

        if (op == "delete_file") {
            val path = (args["path"] as? JsonPrimitive)?.contentOrNull.orEmpty()
            return RiskAssessment(
                requiresConfirm = true,
                category = RiskCategory.DESTRUCTIVE,
                reason = "This permanently deletes \"$path\"",
                plainAction = "Delete \"$path\""
            )
        }

        val canonicalOp = when (op) {
            "click_id" -> "tap_id"
            "click" -> "tap_xy"
            "click_text" -> "tap_text"
            "type" -> "type_id"
            else -> op
        }
        val target: AndroidUiElement? = when (canonicalOp) {
            "tap_id", "type_id" -> {
                val id = (args["id"] as? JsonPrimitive)?.intOrNull
                id?.let { uiSnapshot?.getById(it) } ?: uiSnapshot?.elements?.firstOrNull { it.focused }
            }
            "tap_text" -> {
                val q = (args["text"] as? JsonPrimitive)?.contentOrNull
                    ?: (args["label"] as? JsonPrimitive)?.contentOrNull
                q?.let { uiSnapshot?.findByLabel(it) }
            }
            "tap_xy" -> {
                val nx = (args["x"] as? JsonPrimitive)?.intOrNull
                val ny = (args["y"] as? JsonPrimitive)?.intOrNull
                if (nx != null && ny != null && uiSnapshot != null) {
                    val px = nx * uiSnapshot.screenWidth / 1000
                    val py = ny * uiSnapshot.screenHeight / 1000
                    uiSnapshot.hitTest(px, py)
                } else null
            }
            else -> null
        }

        val explicitText = if (canonicalOp == "tap_text") {
            ((args["text"] as? JsonPrimitive)?.contentOrNull ?: (args["label"] as? JsonPrimitive)?.contentOrNull).orEmpty()
        } else ""
        val targetLabel = (target?.let { "${it.label} ${it.resourceId}".trim() } ?: explicitText).trim()
        val displayLabel = (target?.label?.takeIf { it.isNotBlank() } ?: explicitText.ifBlank { targetLabel }).take(60)
        val targetRect = target?.bounds
        val pkgLower = uiSnapshot?.packageName?.lowercase().orEmpty()
        val appTitle = uiSnapshot?.windowTitle?.ifBlank { uiSnapshot.packageName.substringAfterLast('.') }.orEmpty()
        val typedText = if (canonicalOp == "type_id") (args["text"] as? JsonPrimitive)?.contentOrNull.orEmpty() else ""
        val pressesEnter = canonicalOp == "type_id" &&
            ((args["enter"] as? JsonPrimitive)?.contentOrNull?.toBooleanStrictOrNull() == true || typedText.contains('\n'))
        val inSearch = target != null && SEARCH_FIELD_RE.containsMatchIn(targetLabel)

        val plainAction = when (canonicalOp) {
            "type_id" -> {
                val preview = if (target?.isPassword == true) "[masked]" else typedText.take(72).replace("\n", " ")
                val enterSuffix = if (pressesEnter) " + Enter" else ""
                "Type \"$preview\"$enterSuffix"
            }
            "tap_id", "tap_text" -> "Tap \"$displayLabel\""
            "tap_xy" -> if (displayLabel.isNotBlank()) "Tap \"$displayLabel\"" else "Tap screen"
            else -> TalkRouter.plainStep("$toolName $displayLabel").trim()
        }

        // 1. Credentials / Password field guard
        if (target != null && (target.isPassword || targetLabel.contains("password", true) || targetLabel.contains("passcode", true))) {
            if (canonicalOp == "type_id" || canonicalOp == "tap_id" || canonicalOp == "tap_text") {
                return RiskAssessment(
                    requiresConfirm = true,
                    category = RiskCategory.CREDENTIALS,
                    reason = "This is a password field",
                    targetRect = targetRect,
                    plainAction = plainAction
                )
            }
        }

        // 2. Financial / Checkout guard
        if (targetLabel.isNotBlank() && FINANCIAL_RE.containsMatchIn(targetLabel) && canonicalOp in listOf("tap_id", "tap_xy", "tap_text", "type_id")) {
            return RiskAssessment(
                requiresConfirm = true,
                category = RiskCategory.FINANCIAL,
                reason = "\"$displayLabel\" may spend or move money",
                targetRect = targetRect,
                plainAction = plainAction
            )
        }
        if (pressesEnter && !inSearch && uiSnapshot != null) {
            val commit = uiSnapshot.elements.firstOrNull { it.role == "btn" && PAYMENT_COMMIT_RE.containsMatchIn(it.label) }
            if (commit != null) {
                return RiskAssessment(
                    requiresConfirm = true,
                    category = RiskCategory.FINANCIAL,
                    reason = "Submitting here may trigger \"${commit.label}\"",
                    targetRect = commit.bounds,
                    plainAction = plainAction
                )
            }
        }

        // 3. Destructive UI button guard
        if (targetLabel.isNotBlank() && DESTRUCTIVE_RE.containsMatchIn(targetLabel) && canonicalOp in listOf("tap_id", "tap_xy", "tap_text")) {
            return RiskAssessment(
                requiresConfirm = true,
                category = RiskCategory.DESTRUCTIVE,
                reason = "\"$displayLabel\" may delete something",
                targetRect = targetRect,
                plainAction = plainAction
            )
        }

        // 4. Outgoing communication guard (Send/Post/Reply OR pressing Enter in a chat composer)
        val inChat = CHAT_APP_HINTS.any { pkgLower.contains(it) || appTitle.lowercase().contains(it) }
        val inCommApp = OUTGOING_APP_HINTS.any { pkgLower.contains(it) || appTitle.lowercase().contains(it) }
        if (targetLabel.isNotBlank() && OUTGOING_RE.containsMatchIn(targetLabel) && canonicalOp in listOf("tap_id", "tap_xy", "tap_text")) {
            if (inCommApp || OUTGOING_RE.containsMatchIn(target?.label ?: explicitText)) {
                return RiskAssessment(
                    requiresConfirm = true,
                    category = RiskCategory.OUTGOING,
                    reason = if (appTitle.isNotBlank()) "This sends a message in \"$appTitle\"" else "\"$displayLabel\" sends or publishes",
                    targetRect = targetRect,
                    plainAction = plainAction
                )
            }
        }
        if (inChat && !inSearch && canonicalOp == "type_id" && pressesEnter) {
            return RiskAssessment(
                requiresConfirm = true,
                category = RiskCategory.OUTGOING,
                reason = "This sends a message in \"${appTitle.ifBlank { "chat" }}\"",
                targetRect = targetRect,
                plainAction = plainAction
            )
        }

        return RiskAssessment(requiresConfirm = false, plainAction = plainAction)
    }

    /**
     * 1:1 port of Freefall PC's `approved_target_unchanged(before, after, action)`.
     * Ensures the screen/control didn't shift while the user was reviewing an approval prompt.
     */
    fun approvedTargetUnchanged(
        before: AndroidUiSnapshot?,
        after: AndroidUiSnapshot?,
        toolName: String,
        args: JsonObject,
        category: RiskCategory
    ): Boolean {
        if (before == null || after == null) return true
        if (before.packageName != after.packageName) return false

        if (category == RiskCategory.FINANCIAL) {
            val digitsBefore = before.elements.map { it.label }.filter { Regex("""\d""").containsMatchIn(it) }.sorted()
            val digitsAfter = after.elements.map { it.label }.filter { Regex("""\d""").containsMatchIn(it) }.sorted()
            if (digitsBefore != digitsAfter) return false
        }

        val op = toolName.trim().lowercase()
        if (op == "tap_id" || op == "click_id" || op == "type_id") {
            val id = (args["id"] as? JsonPrimitive)?.intOrNull ?: return true
            val oldEl = before.getById(id)
            val newEl = after.getById(id)
            if (oldEl != null && newEl != null) {
                return oldEl.role == newEl.role && oldEl.label == newEl.label && oldEl.resourceId == newEl.resourceId
            }
            return oldEl == null && newEl == null
        }
        return true
    }
}
