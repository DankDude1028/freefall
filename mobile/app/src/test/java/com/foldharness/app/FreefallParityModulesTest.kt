package com.foldharness.app

import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.SemanticUiaAnnotator
import com.foldharness.app.accessibility.UiRect
import com.foldharness.app.harness.ActionRecord
import com.foldharness.app.harness.ApprovalReply
import com.foldharness.app.harness.CompletionVerifier
import com.foldharness.app.harness.RiskCategory
import com.foldharness.app.harness.SafetyClassifier
import com.foldharness.app.harness.TalkRouter
import com.foldharness.app.harness.VerificationStatus
import com.foldharness.app.harness.WebLookupEngine
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FreefallParityModulesTest {

    @Test
    fun talkRouterSeparatesQuestionsMidTaskControlsAndApprovals() {
        assertTrue(TalkRouter.isStop("stop right there please"))
        assertTrue(TalkRouter.isHold("wait a second"))
        assertTrue(TalkRouter.isResume("go ahead"))
        assertTrue(TalkRouter.isStatusQuestion("are you still there?"))
        assertTrue(TalkRouter.isClearMarks("clear the drawings"))

        assertTrue(TalkRouter.isQuestion("what's 12 times 7"))
        assertTrue(TalkRouter.isGreeting("hey freefall"))
        assertTrue(TalkRouter.isBareQuestion("square root of 144"))
        assertFalse(TalkRouter.isQuestion("can you open settings"))
        assertFalse(TalkRouter.isQuestion("where is my ROMs folder"))

        assertTrue(TalkRouter.isGuideQuestion("where do I turn on dark mode?"))
        assertFalse(TalkRouter.isGuideQuestion("where is my ROMs folder?"))

        assertEquals(ApprovalReply.YES, TalkRouter.approvalAnswer("yes go ahead"))
        assertEquals(ApprovalReply.NO, TalkRouter.approvalAnswer("no cancel"))
        assertEquals(ApprovalReply.QUESTION, TalkRouter.approvalAnswer("what will you send?"))
        assertEquals(ApprovalReply.CHANGE, TalkRouter.approvalAnswer("no, make it 5pm"))

        assertEquals("Tap \"Send\"", TalkRouter.plainStep("Tap #6 [btn] \"Send\"."))
        assertTrue(TalkRouter.claimsAction("I have opened Settings for you."))
        assertTrue(TalkRouter.isEcho("Yes I am here", "Yes, I am here."))
    }

    @Test
    fun talkRouterNamedControlFindsExactControlInGuideMode() {
        val elements = listOf(
            AndroidUiElement(1, "btn", "Display", bounds = UiRect(0, 100, 1080, 220)),
            AndroidUiElement(2, "switch", "Dark theme", bounds = UiRect(0, 240, 1080, 360), checked = false)
        )
        val matched = TalkRouter.namedControl("where is dark theme?", elements)
        assertNotNull(matched)
        assertEquals(2, matched!!.id)
        assertNull(TalkRouter.namedControl("where is airplane mode?", elements))
    }

    @Test
    fun webLookupProtectsPrivateDataAndParsesDuckDuckGo() {
        assertTrue(WebLookupEngine.isPrivate("check my email john@example.com"))
        assertTrue(WebLookupEngine.isPrivate("card 4111 2222 3333 4444"))
        assertTrue(WebLookupEngine.isPrivate("key sk-proj1234567890abcdef"))
        assertFalse(WebLookupEngine.isPrivate("weather in Seattle tomorrow"))

        assertTrue(WebLookupEngine.isWeather("will it rain today in Seattle?"))
        assertEquals("nvidia", WebLookupEngine.newsTopic("what's the latest Nvidia news today?"))

        assertFalse(WebLookupEngine.isPublicHost("http://127.0.0.1:8080/admin"))
        assertFalse(WebLookupEngine.isPublicHost("http://192.168.1.1/router"))
        assertFalse(WebLookupEngine.isPublicHost("http://localhost/secret"))

        val fakeHtml = """
            <div class="result">
              <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Farticle">Example <b>Title</b></a>
              <a class="result__snippet">Quick <b>summary</b> snippet here.</a>
            </div>
        """.trimIndent()
        val parsed = WebLookupEngine.parseDdgResults(fakeHtml)
        assertEquals(1, parsed.size)
        assertEquals("Example Title", parsed[0].first)
        assertEquals("https://example.com/article", parsed[0].second)
        assertEquals("Quick summary snippet here.", parsed[0].third)
    }

    @Test
    fun semanticAnnotatorAttachesRowContextInline() {
        val interactive = listOf(
            AndroidUiElement(1, "switch", "Wi-Fi", bounds = UiRect(40, 200, 360, 280), checked = true)
        )
        val texts = listOf(
            AndroidUiElement(10, "text", "Connected · Home_5G", bounds = UiRect(400, 210, 760, 270))
        )
        val ctx = SemanticUiaAnnotator.annotateRowContext(interactive, texts)
        assertEquals("Connected · Home_5G", ctx[1])
    }

    @Test
    fun completionVerifierConfirmsToggleAndDetectsErrors() {
        val snapAfterToggle = AndroidUiSnapshot(
            packageName = "com.android.settings",
            windowTitle = "Display",
            screenWidth = 1080,
            screenHeight = 2400,
            elements = listOf(
                AndroidUiElement(1, "switch", "Dark theme", bounds = UiRect(0, 200, 1080, 300), checked = true)
            ),
            visibleText = "Display | Dark theme"
        )
        val confirmed = CompletionVerifier.verify(
            goal = "Turn on dark theme",
            records = listOf(ActionRecord(op = "tap_id", ok = true, role = "switch", name = "Dark theme", checkedBefore = false)),
            snap = snapAfterToggle
        )
        assertEquals(VerificationStatus.CONFIRMED, confirmed.status)
        assertTrue(confirmed.evidence.first().contains("on"))

        val snapWithError = AndroidUiSnapshot(
            packageName = "com.example.form",
            windowTitle = "Form",
            screenWidth = 1080,
            screenHeight = 2400,
            elements = listOf(
                AndroidUiElement(1, "text", "Invalid email address", bounds = UiRect(0, 400, 1080, 480))
            ),
            visibleText = "Invalid email address"
        )
        val contradicted = CompletionVerifier.verify(
            goal = "Submit form",
            records = listOf(ActionRecord(op = "tap_id", ok = true, role = "btn", name = "Submit", textsBefore = setOf("Form"))),
            snap = snapWithError
        )
        assertEquals(VerificationStatus.CONTRADICTED, contradicted.status)
    }

    @Test
    fun safetyClassifierGatesEnterInChatAndChecksStaleTargets() {
        val slackSnap = AndroidUiSnapshot(
            packageName = "com.Slack",
            windowTitle = "Slack",
            screenWidth = 1080,
            screenHeight = 2400,
            elements = listOf(
                AndroidUiElement(1, "input", "Message #general", bounds = UiRect(20, 2000, 900, 2120), editable = true, focused = true)
            ),
            visibleText = "Slack | Message #general"
        )
        val risk = SafetyClassifier.assess(
            toolName = "type_id",
            args = buildJsonObject {
                put("id", JsonPrimitive(1))
                put("text", JsonPrimitive("Running 10 minutes late"))
                put("enter", JsonPrimitive(true))
            },
            uiSnapshot = slackSnap
        )
        assertTrue(risk.requiresConfirm)
        assertEquals(RiskCategory.OUTGOING, risk.category)
        assertEquals("Send", risk.category.confirmVerb)

        val shiftedSnap = slackSnap.copy(packageName = "com.android.settings")
        assertFalse(
            SafetyClassifier.approvedTargetUnchanged(
                before = slackSnap,
                after = shiftedSnap,
                toolName = "type_id",
                args = buildJsonObject { put("id", JsonPrimitive(1)) },
                category = RiskCategory.OUTGOING
            )
        )
    }
}
