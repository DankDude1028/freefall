package com.foldharness.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.harness.PlannerMode
import com.foldharness.app.harness.SpeedPreset
import com.foldharness.app.inference.RemoteBrainConfig
import com.foldharness.app.ui.theme.FreefallAccent
import com.foldharness.app.ui.theme.FreefallHover
import com.foldharness.app.ui.theme.FreefallLine
import com.foldharness.app.ui.theme.FreefallMuted
import com.foldharness.app.ui.theme.FreefallRaised
import com.foldharness.app.ui.theme.FreefallSecondary
import com.foldharness.app.ui.theme.FreefallSurface
import com.foldharness.app.ui.theme.FreefallText

/**
 * Exact 1:1 Android Compose port of Freefall PC's `docs/ui_previews/settings_dark.png`:
 *  - Action speed segmented control (Careful | Balanced | Fast)
 *  - Voice (Keep listening, Spoken replies, Sounds)
 *  - Web (Look things up — sends only search words, never your screen)
 *  - Your instructions (auto-saved standing instructions)
 *  - Model selector + Plan long tasks first
 *  - Phone access (Accessibility, Floating Bar, All-Files Storage, Mic)
 *  - Always asks first (plain-language safety summary)
 */
@Composable
fun FreefallSettingsPane(
    speedPreset: SpeedPreset,
    onSelectSpeed: (SpeedPreset) -> Unit,
    keepListening: Boolean,
    onToggleKeepListening: () -> Unit,
    spokenReplies: Boolean,
    onToggleSpokenReplies: (Boolean) -> Unit,
    soundsEnabled: Boolean,
    onToggleSounds: (Boolean) -> Unit,
    webLookupEnabled: Boolean,
    onToggleWebLookup: (Boolean) -> Unit,
    userInstructions: String,
    onUpdateUserInstructions: (String) -> Unit,
    activeModelTitle: String,
    remoteBrainConfig: RemoteBrainConfig,
    plannerMode: PlannerMode,
    onTogglePlanFirst: (Boolean) -> Unit,
    a11yConnected: Boolean,
    overlayGranted: Boolean,
    overlayRunning: Boolean,
    allFilesGranted: Boolean,
    micGranted: Boolean,
    onOpenAccessibilitySettings: () -> Unit,
    onToggleFloatingBar: () -> Unit,
    onRequestAllFiles: () -> Unit,
    onRequestMic: () -> Unit,
    onOpenAdvancedNpu: () -> Unit,
    onOpenWorkspaceAndUndo: () -> Unit,
    onEditSystemRules: () -> Unit,
    modifier: Modifier = Modifier
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(FreefallSurface)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(18.dp)
    ) {
        // 1. Action speed (3-way segmented control matching settings_dark.png)
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            SettingsHeading("Action speed")
            Surface(
                color = FreefallRaised,
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(4.dp),
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    val options = listOf(
                        Triple(SpeedPreset.CAREFUL, "Careful", "Slower moves you can follow"),
                        Triple(SpeedPreset.FAST, "Balanced", "Quick, with visible movement"),
                        Triple(SpeedPreset.TURBO, "Fast", "Instant actions, no delay")
                    )
                    options.forEach { (preset, label, _) ->
                        val selected = speedPreset == preset
                        Box(
                            modifier = Modifier
                                .weight(1f)
                                .clip(RoundedCornerShape(7.dp))
                                .background(if (selected) Color(0xFF3A3B40) else Color.Transparent)
                                .clickable { onSelectSpeed(preset) }
                                .padding(vertical = 8.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                text = label,
                                style = MaterialTheme.typography.labelLarge,
                                color = if (selected) FreefallText else FreefallSecondary
                            )
                        }
                    }
                }
            }
            val speedCaption = when (speedPreset) {
                SpeedPreset.CAREFUL -> "Slower moves you can follow"
                SpeedPreset.FAST -> "Quick, with visible movement"
                SpeedPreset.TURBO -> "Instant actions, no delay"
            }
            SettingsNote(speedCaption)
        }

        // 2. Voice
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            SettingsHeading("Voice")
            SettingsSwitchRow(
                title = "Keep listening",
                subtitle = "Off: tap the mic to talk",
                checked = keepListening,
                onCheckedChange = { onToggleKeepListening() }
            )
            SettingsSwitchRow(
                title = "Spoken replies",
                subtitle = "",
                checked = spokenReplies,
                onCheckedChange = onToggleSpokenReplies
            )
            SettingsSwitchRow(
                title = "Sounds",
                subtitle = "",
                checked = soundsEnabled,
                onCheckedChange = onToggleSounds
            )
        }

        // 3. Web
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            SettingsHeading("Web")
            SettingsSwitchRow(
                title = "Look things up",
                subtitle = "Sends only the search words, never your screen",
                checked = webLookupEnabled,
                onCheckedChange = onToggleWebLookup
            )
        }

        // 4. Your instructions
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            SettingsHeading("Your instructions")
            OutlinedTextField(
                value = userInstructions,
                onValueChange = onUpdateUserInstructions,
                placeholder = {
                    Text(
                        "Use Chrome for links. Save files to Downloads.",
                        style = MaterialTheme.typography.bodySmall,
                        color = FreefallMuted
                    )
                },
                minLines = 3,
                maxLines = 4,
                textStyle = MaterialTheme.typography.bodySmall.copy(color = FreefallText),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedContainerColor = FreefallRaised,
                    unfocusedContainerColor = FreefallRaised,
                    focusedBorderColor = FreefallAccent,
                    unfocusedBorderColor = FreefallLine,
                    cursorColor = FreefallAccent
                ),
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier.fillMaxWidth()
            )
            SettingsNote("Freefall reads these with every request. Saved as you type.")
        }

        // 5. Model
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            SettingsHeading("Model")
            Surface(
                color = FreefallRaised,
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { onOpenAdvancedNpu() }
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 11.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.Check,
                        contentDescription = null,
                        tint = FreefallAccent,
                        modifier = Modifier.size(16.dp)
                    )
                    Text(
                        text = if (remoteBrainConfig.enabled) {
                            "${remoteBrainConfig.modelId}  ·  PC bridge"
                        } else {
                            "$activeModelTitle  ·  2.3 GB, on-device NPU"
                        },
                        style = MaterialTheme.typography.bodyMedium,
                        color = FreefallText
                    )
                }
            }
            SettingsNote("Models run on this phone's Snapdragon NPU. Tap above for NPU telemetry, context cap, or PC bridge.")
            SettingsSwitchRow(
                title = "Plan long tasks first",
                subtitle = "Slower to start, steadier on long requests",
                checked = plannerMode != PlannerMode.OFF,
                onCheckedChange = onTogglePlanFirst
            )
        }

        // 6. Phone control permissions
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            SettingsHeading("Phone control")
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                PermissionTile(
                    label = if (a11yConnected) "Screen control on" else "Enable screen control",
                    active = a11yConnected,
                    onClick = onOpenAccessibilitySettings,
                    modifier = Modifier.weight(1f)
                )
                PermissionTile(
                    label = if (overlayRunning) "Floating bar on" else if (overlayGranted) "Show floating bar" else "Allow floating bar",
                    active = overlayRunning,
                    onClick = onToggleFloatingBar,
                    modifier = Modifier.weight(1f)
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                PermissionTile(
                    label = if (allFilesGranted) "All files on" else "Allow all files",
                    active = allFilesGranted,
                    onClick = onRequestAllFiles,
                    modifier = Modifier.weight(1f)
                )
                PermissionTile(
                    label = if (micGranted) "Microphone on" else "Allow microphone",
                    active = micGranted,
                    onClick = onRequestMic,
                    modifier = Modifier.weight(1f)
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                PlainActionButton("Files & Undo", onOpenWorkspaceAndUndo)
                PlainActionButton("NPU & Models", onOpenAdvancedNpu)
                PlainActionButton("Rules", onEditSystemRules)
            }
        }

        // 7. Always asks first (exact wording from settings_dark.png)
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            SettingsHeading("Always asks first")
            SettingsNote(
                "Paying, sending messages, deleting, and typing passwords. " +
                    "Touch the screen at any time to pause Freefall."
            )
        }

        Spacer(Modifier.height(16.dp))
    }
}

@Composable
private fun SettingsHeading(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Medium),
        color = FreefallText
    )
}

@Composable
private fun SettingsNote(text: String) {
    Text(
        text = text,
        style = MaterialTheme.typography.bodySmall,
        color = FreefallSecondary
    )
}

@Composable
private fun SettingsSwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyMedium,
                color = FreefallText
            )
            if (subtitle.isNotBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = FreefallSecondary
                )
            }
        }
        Switch(
            checked = checked,
            onCheckedChange = onCheckedChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = Color.White,
                checkedTrackColor = FreefallAccent,
                uncheckedThumbColor = Color.White,
                uncheckedTrackColor = FreefallMuted.copy(alpha = 0.55f),
                uncheckedBorderColor = Color.Transparent
            )
        )
    }
}

@Composable
private fun PermissionTile(
    label: String,
    active: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    Surface(
        color = if (active) FreefallAccent.copy(alpha = 0.14f) else FreefallRaised,
        border = BorderStroke(1.dp, if (active) FreefallAccent.copy(alpha = 0.5f) else FreefallLine),
        shape = RoundedCornerShape(8.dp),
        modifier = modifier.clickable { onClick() }
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = if (active) FreefallAccent else FreefallText,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 9.dp)
        )
    }
}

@Composable
private fun PlainActionButton(label: String, onClick: () -> Unit) {
    Surface(
        color = FreefallRaised,
        border = BorderStroke(1.dp, FreefallLine),
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.clickable { onClick() }
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = FreefallText,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp)
        )
    }
}
