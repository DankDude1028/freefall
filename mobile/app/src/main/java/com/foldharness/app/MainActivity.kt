package com.foldharness.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.material3.windowsizeclass.ExperimentalMaterial3WindowSizeClassApi
import androidx.compose.material3.windowsizeclass.calculateWindowSizeClass
import androidx.core.content.ContextCompat
import com.foldharness.app.service.AgentForegroundService
import com.foldharness.app.ui.FoldHarnessScreen
import com.foldharness.app.ui.HarnessViewModel
import com.foldharness.app.ui.theme.FoldHarnessTheme

class MainActivity : ComponentActivity() {

    private val viewModel: HarnessViewModel by viewModels()

    private val safTreeLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocumentTree()
    ) { uri: Uri? ->
        if (uri != null) {
            val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            runCatching { contentResolver.takePersistableUriPermission(uri, flags) }
            viewModel.onSafFolderSelected(uri)
        }
    }

    private val localGgufLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) {
            viewModel.onLocalGgufPicked(uri)
        }
    }

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {
        AgentForegroundService.start(this)
    }

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        viewModel.refreshPermissionStates()
        if (granted) {
            viewModel.toggleVoiceListening {}
        }
    }

    @OptIn(ExperimentalMaterial3WindowSizeClassApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        )
        setContent {
            val windowSizeClass = calculateWindowSizeClass(this)
            FoldHarnessTheme {
                FoldHarnessScreen(
                    windowSizeClass = windowSizeClass,
                    viewModel = viewModel,
                    onPickSafFolder = { safTreeLauncher.launch(null) },
                    onPickLocalGguf = { localGgufLauncher.launch(arrayOf("*/*")) },
                    onRequestAllFilesPermission = { openAllFilesAccessSettings() },
                    onRequestMicPermission = { micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO) },
                    onRequestOverlayPermission = { openOverlayPermissionSettings() },
                    onOpenAccessibilitySettings = { openAccessibilitySettings() },
                    onMoveToBackground = { moveTaskToBack(true) }
                )
            }
        }
        window.decorView.post { startAgentForegroundServiceSafely() }
        handleAutomationIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAutomationIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        viewModel.refreshPermissionStates()
        viewModel.refreshTelemetry()
    }

    private fun handleAutomationIntent(intent: Intent?) {
        if (!BuildConfig.EMU_TEST || intent == null) return
        val remoteUrl = intent.getStringExtra("freefall_remote_url")?.trim()
        if (!remoteUrl.isNullOrBlank()) {
            val remoteModel = intent.getStringExtra("freefall_remote_model")?.trim().orEmpty().ifBlank { "qwen3-4b" }
            viewModel.updateRemoteBrainConfig(
                com.foldharness.app.inference.RemoteBrainConfig(
                    enabled = true,
                    baseUrl = remoteUrl,
                    modelId = remoteModel
                )
            )
        }
        val prompt = intent.getStringExtra("freefall_prompt")?.trim()
        if (!prompt.isNullOrBlank()) {
            intent.removeExtra("freefall_prompt")
            viewModel.sendPrompt(prompt)
        }
    }

    private fun startAgentForegroundServiceSafely() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                return
            }
        }
        AgentForegroundService.start(this)
    }

    private fun openAllFilesAccessSettings() {
        val intent = Intent(
            Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
            Uri.parse("package:$packageName")
        )
        runCatching { startActivity(intent) }.onFailure {
            startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
        }
    }

    private fun openOverlayPermissionSettings() {
        val intent = Intent(
            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            Uri.parse("package:$packageName")
        )
        runCatching { startActivity(intent) }
    }

    private fun openAccessibilitySettings() {
        runCatching { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
    }
}
