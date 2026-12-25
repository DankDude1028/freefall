package com.foldharness.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccessibilityNew
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material.icons.filled.Layers
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Science
import androidx.compose.material.icons.filled.SdStorage
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.accessibility.AndroidUiSnapshot
import com.foldharness.app.harness.GauntletSuiteReport
import com.foldharness.app.harness.HarnessPerformanceMetrics
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.DestructiveCrimson
import com.foldharness.app.ui.theme.NpuEmerald
import com.foldharness.app.ui.theme.SlateBorder
import com.foldharness.app.ui.theme.SlateSurface
import com.foldharness.app.ui.theme.SlateSurfaceElevated
import com.foldharness.app.ui.theme.TerminalBg
import com.foldharness.app.ui.theme.TextMuted
import com.foldharness.app.ui.theme.TextPrimary
import com.foldharness.app.ui.theme.ToolCobalt
import java.util.Locale

/**
 * Freefall Mobile Cross-App Cockpit, Live UIA Tree Viewer, APM/TTFA Telemetry,
 * and 1-Tap 6-Scenario On-Device Gauntlet Runner.
 */
@Composable
fun ScreenAndGauntletPane(
    a11yConnected: Boolean,
    overlayPermissionGranted: Boolean,
    overlayServiceRunning: Boolean,
    micPermissionGranted: Boolean,
    allFilesGranted: Boolean,
    liveUiSnapshot: AndroidUiSnapshot?,
    performance: HarnessPerformanceMetrics,
    gauntletReport: GauntletSuiteReport,
    onOpenAccessibilitySettings: () -> Unit,
    onToggleOverlay: () -> Unit,
    onRequestMicPermission: () -> Unit,
    onRequestAllFilesPermission: () -> Unit,
    onCaptureScreenNow: () -> Unit,
    onRunGauntlet: () -> Unit,
    modifier: Modifier = Modifier
) {
    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        // 1. Freefall Skydive+ Capabilities Cockpit
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                border = BorderStroke(1.dp, SlateBorder),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = "Freefall Skydive+ Cockpit",
                        style = MaterialTheme.typography.titleSmall,
                        color = TextPrimary
                    )
                    Text(
                        text = "Enable these on-device capabilities to let Freefall float over any app, inspect UI trees, and respond to voice commands.",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextMuted
                    )

                    CapabilityRow(
                        icon = Icons.Default.Layers,
                        title = "Floating Aurora HUD & Voice Pill",
                        subtitle = when {
                            overlayServiceRunning -> "Active over all apps"
                            overlayPermissionGranted -> "Permission granted — tap Start"
                            else -> "Needs Display Over Other Apps"
                        },
                        isReady = overlayServiceRunning,
                        buttonLabel = when {
                            overlayServiceRunning -> "STOP HUD"
                            overlayPermissionGranted -> "START HUD"
                            else -> "ENABLE"
                        },
                        accent = if (overlayServiceRunning) NpuEmerald else ToolCobalt,
                        onClick = onToggleOverlay
                    )

                    CapabilityRow(
                        icon = Icons.Default.AccessibilityNew,
                        title = "Cross-App UIA Accessibility",
                        subtitle = if (a11yConnected) "Connected — inspect, tap, type, scroll & override active" else "Tap to enable Freefall in Accessibility Settings",
                        isReady = a11yConnected,
                        buttonLabel = if (a11yConnected) "ACTIVE" else "SETUP",
                        accent = NpuEmerald,
                        onClick = onOpenAccessibilitySettings
                    )

                    CapabilityRow(
                        icon = Icons.Default.Mic,
                        title = "Local Voice Push-To-Talk",
                        subtitle = if (micPermissionGranted) "Microphone ready for offline STT + FFT bar" else "Grant microphone for voice commands",
                        isReady = micPermissionGranted,
                        buttonLabel = if (micPermissionGranted) "READY" else "GRANT",
                        accent = ToolCobalt,
                        onClick = onRequestMicPermission
                    )

                    CapabilityRow(
                        icon = Icons.Default.SdStorage,
                        title = "All-Files Storage (/sdcard)",
                        subtitle = if (allFilesGranted) "Full internal storage access granted" else "Optional: unlock /sdcard beyond SAF folder",
                        isReady = allFilesGranted,
                        buttonLabel = if (allFilesGranted) "GRANTED" else "ENABLE",
                        accent = ApprovalAmber,
                        onClick = onRequestAllFilesPermission
                    )
                }
            }
        }

        // 2. Freefall Agent Throughput Telemetry (APM / TTFA / Guards)
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurface),
                border = BorderStroke(1.dp, SlateBorder),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp)) {
                    Text(
                        text = "Harness Telemetry",
                        style = MaterialTheme.typography.titleSmall,
                        color = TextPrimary
                    )
                    Spacer(Modifier.height(10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        MetricTile(
                            label = "APM",
                            value = String.format(Locale.US, "%.0f", performance.actionsPerMinute),
                            color = NpuEmerald,
                            modifier = Modifier.weight(1f)
                        )
                        MetricTile(
                            label = "TTFA",
                            value = if (performance.lastTurnTtfaMs > 0) "${performance.lastTurnTtfaMs}ms" else "--",
                            color = ToolCobalt,
                            modifier = Modifier.weight(1f)
                        )
                        MetricTile(
                            label = "ACTIONS",
                            value = "${performance.totalActionsExecuted}",
                            color = ApprovalAmber,
                            modifier = Modifier.weight(1f)
                        )
                        MetricTile(
                            label = "GUARDS",
                            value = "${performance.guardsTriggered}",
                            color = DestructiveCrimson,
                            modifier = Modifier.weight(1f)
                        )
                    }
                }
            }
        }

        // 3. Built-in 6-Scenario On-Device Gauntlet Runner
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                border = BorderStroke(
                    1.dp,
                    if (gauntletReport.allPassed) NpuEmerald.copy(alpha = 0.5f) else SlateBorder
                ),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Science, contentDescription = null, tint = NpuEmerald, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Column {
                                Text(
                                    text = "Freefall Self-Test Gauntlet",
                                    style = MaterialTheme.typography.titleSmall,
                                    color = TextPrimary
                                )
                                Text(
                                    text = if (gauntletReport.results.isEmpty()) {
                                        "6 automated file, undo, safety & parser checks"
                                    } else {
                                        "${gauntletReport.passedCount}/${gauntletReport.totalCount} scenarios passed"
                                    },
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (gauntletReport.allPassed) NpuEmerald else TextMuted
                                )
                            }
                        }

                        Button(
                            onClick = onRunGauntlet,
                            enabled = !gauntletReport.isRunning,
                            colors = ButtonDefaults.buttonColors(containerColor = NpuEmerald, contentColor = Color(0xFF041C14)),
                            shape = RoundedCornerShape(10.dp),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                            modifier = Modifier.testTag("run_gauntlet_button")
                        ) {
                            if (gauntletReport.isRunning) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(14.dp),
                                    strokeWidth = 2.dp,
                                    color = Color(0xFF041C14)
                                )
                            } else {
                                Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                                Spacer(Modifier.width(4.dp))
                                Text("Run", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                            }
                        }
                    }

                    if (gauntletReport.results.isNotEmpty()) {
                        Spacer(Modifier.height(10.dp))
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            gauntletReport.results.forEach { res ->
                                val accent = if (res.passed) NpuEmerald else DestructiveCrimson
                                Surface(
                                    color = TerminalBg,
                                    border = BorderStroke(1.dp, accent.copy(alpha = 0.35f)),
                                    shape = RoundedCornerShape(10.dp),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(horizontal = 10.dp, vertical = 8.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.SpaceBetween
                                    ) {
                                        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                                            Icon(
                                                imageVector = if (res.passed) Icons.Default.CheckCircle else Icons.Default.ErrorOutline,
                                                contentDescription = null,
                                                tint = accent,
                                                modifier = Modifier.size(15.dp)
                                            )
                                            Spacer(Modifier.width(8.dp))
                                            Column {
                                                Text(
                                                    text = res.title,
                                                    style = MaterialTheme.typography.labelMedium,
                                                    color = TextPrimary,
                                                    fontWeight = FontWeight.SemiBold
                                                )
                                                Text(
                                                    text = res.detail,
                                                    style = MaterialTheme.typography.labelSmall,
                                                    color = TextMuted
                                                )
                                            }
                                        }
                                        Spacer(Modifier.width(8.dp))
                                        Text(
                                            text = "${res.durationMs}ms",
                                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                            color = accent
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // 4. Live UIA Screen Snapshot Inspector
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurface),
                border = BorderStroke(1.dp, SlateBorder),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Visibility, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = "Live UIA Screen Inspector",
                                style = MaterialTheme.typography.titleSmall,
                                color = TextPrimary
                            )
                        }
                        OutlinedButton(
                            onClick = onCaptureScreenNow,
                            enabled = a11yConnected,
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                            shape = RoundedCornerShape(9.dp)
                        ) {
                            Icon(Icons.Default.Refresh, contentDescription = null, modifier = Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Capture", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                    Spacer(Modifier.height(8.dp))
                    if (liveUiSnapshot == null) {
                        Text(
                            text = if (a11yConnected) "Tap Capture or ask Freefall to inspect_screen to see numbered interactive UI nodes." else "Enable Cross-App UIA Accessibility above to inspect Android app screens.",
                            style = MaterialTheme.typography.bodySmall,
                            color = TextMuted
                        )
                    } else {
                        Text(
                            text = "${liveUiSnapshot.packageName} • ${liveUiSnapshot.elements.size} interactive nodes",
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = ToolCobalt
                        )
                    }
                }
            }
        }

        if (liveUiSnapshot != null && liveUiSnapshot.elements.isNotEmpty()) {
            items(liveUiSnapshot.elements.take(25), key = { it.id }) { el ->
                Surface(
                    color = TerminalBg,
                    border = BorderStroke(1.dp, SlateBorder),
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 7.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "#${el.id} [${el.role}] ${el.label}",
                                style = MaterialTheme.typography.labelMedium.copy(fontFamily = FontFamily.Monospace),
                                color = if (el.isPassword) DestructiveCrimson else TextPrimary,
                                maxLines = 1
                            )
                            if (el.resourceId.isNotBlank()) {
                                Text(
                                    text = "id/${el.resourceId}",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = TextMuted,
                                    maxLines = 1
                                )
                            }
                        }
                        Text(
                            text = "${el.bounds.centerX},${el.bounds.centerY}",
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = ToolCobalt
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CapabilityRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    isReady: Boolean,
    buttonLabel: String,
    accent: Color,
    onClick: () -> Unit
) {
    Surface(
        color = TerminalBg,
        border = BorderStroke(1.dp, if (isReady) accent.copy(alpha = 0.45f) else SlateBorder),
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                Box(
                    modifier = Modifier
                        .size(32.dp)
                        .clip(RoundedCornerShape(9.dp))
                        .background(accent.copy(alpha = 0.14f)),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(icon, contentDescription = null, tint = accent, modifier = Modifier.size(18.dp))
                }
                Spacer(Modifier.width(10.dp))
                Column {
                    Text(title, style = MaterialTheme.typography.labelLarge, color = TextPrimary)
                    Text(subtitle, style = MaterialTheme.typography.labelSmall, color = TextMuted)
                }
            }
            Spacer(Modifier.width(8.dp))
            OutlinedButton(
                onClick = onClick,
                border = BorderStroke(1.dp, accent.copy(alpha = 0.65f)),
                shape = RoundedCornerShape(9.dp),
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)
            ) {
                Text(
                    text = buttonLabel,
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = accent,
                    fontWeight = FontWeight.Bold
                )
            }
        }
    }
}

@Composable
private fun MetricTile(
    label: String,
    value: String,
    color: Color,
    modifier: Modifier = Modifier
) {
    Surface(
        color = TerminalBg,
        border = BorderStroke(1.dp, color.copy(alpha = 0.35f)),
        shape = RoundedCornerShape(10.dp),
        modifier = modifier
    ) {
        Column(
            modifier = Modifier.padding(vertical = 8.dp, horizontal = 6.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = value,
                style = MaterialTheme.typography.titleSmall.copy(fontFamily = FontFamily.Monospace),
                color = color,
                fontWeight = FontWeight.Bold,
                maxLines = 1
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                color = TextMuted,
                maxLines = 1
            )
        }
    }
}
