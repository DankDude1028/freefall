package com.foldharness.app

import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.UiRect
import com.foldharness.app.harness.RiskCategory
import com.foldharness.app.harness.SafetyClassifier
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SafetyClassifierTest {

    private val sampleSnapshot = AndroidUiSnapshot(
        packageName = "com.google.android.gm",
        windowTitle = "Compose & Checkout",
        screenWidth = 1000,
        screenHeight = 2000,
        elements = listOf(
            AndroidUiElement(1, "btn", "Pay Now $249.00", "btn_pay", UiRect(100, 1500, 900, 1650), clickable = true),
            AndroidUiElement(2, "input", "[PASSWORD]", "et_password", UiRect(100, 600, 900, 720), editable = true, isPassword = true),
            AndroidUiElement(3, "btn", "Uninstall App", "btn_uninstall", UiRect(100, 1200, 900, 1320), clickable = true),
            AndroidUiElement(4, "btn", "Send Email", "btn_send", UiRect(700, 100, 950, 220), clickable = true),
            AndroidUiElement(5, "btn", "Open Settings", "btn_settings", UiRect(50, 300, 450, 420), clickable = true)
        ),
        visibleText = "Compose & Checkout"
    )

    @Test
    fun interceptsFinancialTapByIdAndNormalizedCoords() {
        val byId = SafetyClassifier.assess("tap_id", buildJsonObject { put("id", 1) }, sampleSnapshot)
        assertTrue(byId.requiresConfirm)
        assertEquals(RiskCategory.FINANCIAL, byId.category)

        // (500, 780) in 0..1000 maps to (500, 1560) px -> inside btn_pay rect (100,1500)-(900,1650)
        val byXy = SafetyClassifier.assess("tap_xy", buildJsonObject { put("x", 500); put("y", 780) }, sampleSnapshot)
        assertTrue(byXy.requiresConfirm)
        assertEquals(RiskCategory.FINANCIAL, byXy.category)
    }

    @Test
    fun interceptsCredentialPasswordField() {
        val risk = SafetyClassifier.assess(
            "type_id",
            buildJsonObject { put("id", 2); put("text", "hunter2") },
            sampleSnapshot
        )
        assertTrue(risk.requiresConfirm)
        assertEquals(RiskCategory.CREDENTIALS, risk.category)
    }

    @Test
    fun interceptsDestructiveUiButtonAndDeleteFileTool() {
        val uiRisk = SafetyClassifier.assess("tap_id", buildJsonObject { put("id", 3) }, sampleSnapshot)
        assertTrue(uiRisk.requiresConfirm)
        assertEquals(RiskCategory.DESTRUCTIVE, uiRisk.category)

        val fileRisk = SafetyClassifier.assess("delete_file", buildJsonObject { put("path", "important.txt") }, null)
        assertTrue(fileRisk.requiresConfirm)
        assertEquals(RiskCategory.DESTRUCTIVE, fileRisk.category)
    }

    @Test
    fun interceptsOutgoingSendInMessagingApp() {
        val risk = SafetyClassifier.assess("tap_id", buildJsonObject { put("id", 4) }, sampleSnapshot)
        assertTrue(risk.requiresConfirm)
        assertEquals(RiskCategory.OUTGOING, risk.category)
    }

    @Test
    fun allowsBenignNavigationButtons() {
        val risk = SafetyClassifier.assess("tap_id", buildJsonObject { put("id", 5) }, sampleSnapshot)
        assertFalse(risk.requiresConfirm)
        assertEquals(RiskCategory.NONE, risk.category)
    }

    @Test
    fun interceptsRiskyTapTextTargets() {
        val payRisk = SafetyClassifier.assess("tap_text", buildJsonObject { put("text", "Pay Now") }, sampleSnapshot)
        assertTrue(payRisk.requiresConfirm)
        assertEquals(RiskCategory.FINANCIAL, payRisk.category)

        val delRisk = SafetyClassifier.assess("tap_text", buildJsonObject { put("text", "Uninstall App") }, sampleSnapshot)
        assertTrue(delRisk.requiresConfirm)
        assertEquals(RiskCategory.DESTRUCTIVE, delRisk.category)
    }
}
