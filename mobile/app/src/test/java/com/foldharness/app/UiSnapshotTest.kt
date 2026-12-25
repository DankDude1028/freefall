package com.foldharness.app

import com.foldharness.app.accessibility.AndroidUiElement
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.accessibility.UiRect
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UiSnapshotTest {

    @Test
    fun formatsCompactPromptWithPasswordMaskingAndAccurateHitTest() {
        val snap = AndroidUiSnapshot(
            packageName = "com.example.wallet",
            windowTitle = "Sign In",
            screenWidth = 1080,
            screenHeight = 2400,
            elements = listOf(
                AndroidUiElement(1, "input", "[PASSWORD]", "et_pwd", UiRect(100, 400, 980, 520), editable = true, isPassword = true),
                AndroidUiElement(2, "btn", "Continue", "btn_next", UiRect(200, 600, 880, 720), clickable = true)
            ),
            visibleText = "Sign In | Continue"
        )

        val prompt = snap.toCompactPromptText(
            avoidKeys = mapOf(("btn" to "continue") to "NO EFFECT — DO NOT CLICK AGAIN")
        )
        assertTrue(prompt.contains("com.example.wallet"))
        assertTrue(prompt.contains("#1 [input] \"[PASSWORD FIELD]\""))
        assertTrue(prompt.contains("val=[PASSWORD]"))
        assertTrue(prompt.contains("[password]"))
        assertTrue(prompt.contains("#2 [btn] \"Continue\""))
        assertTrue(prompt.contains("*NO EFFECT — DO NOT CLICK AGAIN*"))

        // Ranked label lookup
        assertEquals(2, snap.findByLabel("Continue")?.id)
        assertEquals(2, snap.findByLabel("cont")?.id)

        // Hit-test inside button #2
        assertEquals(2, snap.hitTest(500, 650)?.id)
        // Hit-test outside any element
        assertNull(snap.hitTest(10, 10))
        // Empty bounds check
        assertFalse(UiRect(100, 100, 100, 200).contains(100, 150))
    }
}
