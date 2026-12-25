package com.foldharness.app

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performImeAction
import androidx.compose.ui.test.performTextInput
import androidx.core.graphics.Insets
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.RiskCategory
import com.foldharness.app.harness.StepHistoryItem
import com.foldharness.app.inference.ComputeUnit
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.GenieRuntime
import com.foldharness.app.overlay.HudState
import com.foldharness.app.tools.ApprovalMode
import com.foldharness.app.tools.SurfacedFileItem
import com.foldharness.app.tools.SurfacedFolderState
import com.foldharness.app.tools.ToolCategory
import com.foldharness.app.ui.BootstrapUiState
import com.foldharness.app.ui.components.ChatPane
import com.foldharness.app.ui.theme.FoldHarnessTheme
import com.foldharness.app.voice.VoiceUiState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class ChatPaneUiTest {

    @get:Rule
    val composeRule = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun oneBarTypingImeSendAndStepHistoryExpandWork() {
        val submitted = mutableListOf<String>()

        composeRule.setContent {
            FoldHarnessTheme {
                ChatPane(
                    chatItems = emptyList(),
                    pendingApproval = null,
                    engineStatus = EngineStatus.Ready("local/qwen3-4b-q4_0", GenieRuntime.LLAMA_CPP, ComputeUnit.NPU),
                    bootstrapState = BootstrapUiState(),
                    isRunning = false,
                    currentStep = 0,
                    approvalMode = ApprovalMode.TURBO,
                    workspaceLabel = "Phone Storage (/sdcard)",
                    workspaceModeLabel = "FULL_STORAGE",
                    onSelectApprovalMode = {},
                    onApproveTool = {},
                    onSendPrompt = { submitted.add(it) },
                    onStopRun = {},
                    onClearChat = {},
                    onRetryBootstrap = {},
                    onConnectStorageClick = {},
                    lastStatusLine = "Tap \"Colors\"",
                    stepHistory = listOf(
                        StepHistoryItem(label = "Opened Settings", elapsedSec = 0.4f, ok = true),
                        StepHistoryItem(label = "Tap \"Colors\"", elapsedSec = 1.2f, ok = true)
                    )
                )
            }
        }

        // Expand step history drawer
        composeRule.onNodeWithContentDescription("Steps").performClick()
        composeRule.onNodeWithText("Opened Settings").assertIsDisplayed()
        composeRule.onNodeWithText("0.4s").assertIsDisplayed()

        // Type prompt and press keyboard Send IME action
        composeRule.onNodeWithTag("chat_input").performTextInput("Move invoice into Finance")
        composeRule.onNodeWithTag("chat_input").performImeAction()
        assertEquals(listOf("Move invoice into Finance"), submitted)
    }

    @Test
    fun composerLiftsAboveSoftKeyboardWhenImeInsetsArrive() {
        composeRule.setContent {
            FoldHarnessTheme {
                ChatPane(
                    chatItems = emptyList(),
                    pendingApproval = null,
                    engineStatus = EngineStatus.Ready("local/qwen3-4b-q4_0", GenieRuntime.LLAMA_CPP, ComputeUnit.NPU),
                    bootstrapState = BootstrapUiState(),
                    isRunning = false,
                    currentStep = 0,
                    approvalMode = ApprovalMode.TURBO,
                    workspaceLabel = "Phone Storage",
                    workspaceModeLabel = "FULL_STORAGE",
                    onSelectApprovalMode = {},
                    onApproveTool = {},
                    onSendPrompt = {},
                    onStopRun = {},
                    onClearChat = {},
                    onRetryBootstrap = {},
                    onConnectStorageClick = {}
                )
            }
        }

        composeRule.waitForIdle()
        val bottomWithoutKeyboard = composeRule.onNodeWithTag("chat_composer_bar").getBoundsInRoot().bottom

        composeRule.runOnUiThread {
            val imeInsets = WindowInsetsCompat.Builder()
                .setInsets(WindowInsetsCompat.Type.ime(), Insets.of(0, 0, 0, 300))
                .setInsets(WindowInsetsCompat.Type.navigationBars(), Insets.of(0, 0, 0, 48))
                .build()
            ViewCompat.dispatchApplyWindowInsets(composeRule.activity.window.decorView, imeInsets)
        }
        composeRule.waitForIdle()

        val bottomWithKeyboard = composeRule.onNodeWithTag("chat_composer_bar").getBoundsInRoot().bottom
        assertTrue(
            "Expected Freefall One-Bar to shift UP above keyboard (before=$bottomWithoutKeyboard, after=$bottomWithKeyboard)",
            bottomWithKeyboard < bottomWithoutKeyboard
        )
    }

    @Test
    fun voiceListeningDisplaysPartialTranscriptAndPausedShowsContinue() {
        var micClicks = 0
        var continued = 0

        composeRule.setContent {
            FoldHarnessTheme {
                ChatPane(
                    chatItems = emptyList(),
                    pendingApproval = null,
                    engineStatus = EngineStatus.Ready("local/qwen3-4b-q4_0", GenieRuntime.LLAMA_CPP, ComputeUnit.NPU),
                    bootstrapState = BootstrapUiState(),
                    isRunning = true,
                    currentStep = 2,
                    approvalMode = ApprovalMode.TURBO,
                    workspaceLabel = "Phone Storage",
                    workspaceModeLabel = "FULL_STORAGE",
                    onSelectApprovalMode = {},
                    onApproveTool = {},
                    onSendPrompt = {},
                    onStopRun = {},
                    onClearChat = {},
                    onRetryBootstrap = {},
                    onConnectStorageClick = {},
                    voiceState = VoiceUiState(
                        isListening = true,
                        ttsEnabled = true,
                        partialTranscript = "Open YouTube and find the newest"
                    ),
                    fftBands = List(32) { 0.6f },
                    hudState = HudState.PAUSED,
                    isPaused = true,
                    pauseReason = "Paused while you use the screen",
                    onToggleVoice = { micClicks++ },
                    onContinueRun = { continued++ }
                )
            }
        }

        composeRule.onNodeWithText("Paused while you use the screen").assertIsDisplayed()
        composeRule.onNodeWithText("Continue").performClick()
        composeRule.onNodeWithContentDescription("Voice").performClick()

        assertEquals(1, continued)
        assertEquals(1, micClicks)
    }

    @Test
    fun consequenceApprovalGateDisplaysPlainActionAndFiresCallbacks() {
        val decisions = mutableListOf<Boolean>()
        val pending = PendingToolApproval(
            traceId = "t-msg",
            stepNumber = 2,
            toolName = "type_id",
            category = ToolCategory.UI_ACTION,
            argumentsJson = """{"id": 1, "text": "Running 10 minutes late", "enter": true}""",
            riskCategory = RiskCategory.OUTGOING,
            riskReason = "This sends a message in \"Slack\"",
            plainAction = "Type \"Running 10 minutes late\" + Enter",
            confirmVerb = "Send"
        )

        composeRule.setContent {
            FoldHarnessTheme {
                ChatPane(
                    chatItems = emptyList(),
                    pendingApproval = pending,
                    engineStatus = EngineStatus.Ready("local/qwen3-4b-q4_0", GenieRuntime.LLAMA_CPP, ComputeUnit.NPU),
                    bootstrapState = BootstrapUiState(),
                    isRunning = true,
                    currentStep = 2,
                    approvalMode = ApprovalMode.TURBO,
                    workspaceLabel = "Phone Storage",
                    workspaceModeLabel = "FULL_STORAGE",
                    onSelectApprovalMode = {},
                    onApproveTool = { decisions.add(it) },
                    onSendPrompt = {},
                    onStopRun = {},
                    onClearChat = {},
                    onRetryBootstrap = {},
                    onConnectStorageClick = {}
                )
            }
        }

        composeRule.onNodeWithText("This sends a message in \"Slack\"").assertIsDisplayed()
        composeRule.onNodeWithText("Freefall is waiting for you").assertIsDisplayed()
        composeRule.onNodeWithText("Cancel").performClick()
        composeRule.onNodeWithText("Send").performClick()

        assertEquals(listOf(false, true), decisions)
    }

    @Test
    fun surfacedFolderCardDisplaysFoundRomsAndTriggersActions() {
        val openedFiles = mutableListOf<String>()
        val openedExternal = mutableListOf<String>()
        val surfaced = SurfacedFolderState(
            title = "ROMs",
            absolutePath = "/storage/emulated/0/Games/ROMs",
            relativePath = "Games/ROMs",
            entries = listOf(
                SurfacedFileItem("GBA", "/storage/emulated/0/Games/ROMs/GBA", "Games/ROMs/GBA", true, 0L, childCount = 5),
                SurfacedFileItem("zelda_totk.nsp", "/storage/emulated/0/Games/ROMs/zelda_totk.nsp", "Games/ROMs/zelda_totk.nsp", false, 4_200_000L)
            )
        )

        composeRule.setContent {
            FoldHarnessTheme {
                ChatPane(
                    chatItems = emptyList(),
                    pendingApproval = null,
                    engineStatus = EngineStatus.Ready("local/qwen3-4b-q4_0", GenieRuntime.LLAMA_CPP, ComputeUnit.NPU),
                    bootstrapState = BootstrapUiState(),
                    isRunning = false,
                    currentStep = 0,
                    approvalMode = ApprovalMode.TURBO,
                    workspaceLabel = "Phone Storage (/sdcard)",
                    workspaceModeLabel = "FULL_STORAGE",
                    onSelectApprovalMode = {},
                    onApproveTool = {},
                    onSendPrompt = {},
                    onStopRun = {},
                    onClearChat = {},
                    onRetryBootstrap = {},
                    onConnectStorageClick = {},
                    surfacedFolder = surfaced,
                    onOpenSurfacedFile = { openedFiles.add(it) },
                    onOpenInSystemFiles = { openedExternal.add(it) }
                )
            }
        }

        composeRule.onNodeWithTag("surfaced_folder_card").assertIsDisplayed()
        composeRule.onNodeWithText("ROMs").assertIsDisplayed()
        composeRule.onNodeWithText("zelda_totk.nsp").performClick()
        composeRule.onNodeWithTag("open_in_files_button").performClick()

        assertEquals(listOf("/storage/emulated/0/Games/ROMs/zelda_totk.nsp"), openedFiles)
        assertEquals(listOf("/storage/emulated/0/Games/ROMs"), openedExternal)
    }
}
