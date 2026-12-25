package com.foldharness.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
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
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.CloudDownload
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.FileOpen
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Speed
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.inference.BundledModelBootstrapper
import com.foldharness.app.inference.ComputeUnit
import com.foldharness.app.inference.DeviceHardwareInfo
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.GenieRuntime
import com.foldharness.app.inference.MemoryGuardrails
import com.foldharness.app.inference.MemoryPressureSeverity
import com.foldharness.app.inference.MemoryPressureState
import com.foldharness.app.inference.ModelCatalog
import com.foldharness.app.inference.ModelPreset
import com.foldharness.app.inference.ProfilingMetrics
import com.foldharness.app.ui.ModelConfigUiState
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.DestructiveCrimson
import com.foldharness.app.ui.theme.NpuEmerald
import com.foldharness.app.ui.theme.SlateBorder
import com.foldharness.app.ui.theme.SlateSurfaceElevated
import com.foldharness.app.ui.theme.SlateSurfaceHighest
import com.foldharness.app.ui.theme.TerminalBg
import com.foldharness.app.ui.theme.TextMuted
import com.foldharness.app.ui.theme.TextPrimary
import com.foldharness.app.ui.theme.ToolCobalt
import java.util.Locale

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ModelTelemetryPane(
    engineStatus: EngineStatus,
    metrics: ProfilingMetrics,
    computeUtilization: com.foldharness.app.inference.ComputeUtilizationSnapshot,
    hardwareInfo: DeviceHardwareInfo,
    memoryPressure: MemoryPressureState,
    configState: ModelConfigUiState,
    onSelectRuntime: (GenieRuntime) -> Unit,
    onSelectComputeUnit: (ComputeUnit) -> Unit,
    onChangeContextLength: (Int) -> Unit,
    onPullPreset: (ModelPreset) -> Unit,
    onSelectPreset: (ModelPreset) -> Unit,
    onSelectDownloaded: (String) -> Unit,
    onLoadSelected: () -> Unit,
    onUnloadModel: () -> Unit,
    onImportLocalGguf: () -> Unit,
    onRemoveModel: (String) -> Unit,
    onRefreshTelemetry: () -> Unit,
    onDismissMemoryWarning: () -> Unit,
    remoteBrainConfig: com.foldharness.app.inference.RemoteBrainConfig = com.foldharness.app.inference.RemoteBrainConfig(),
    onUpdateRemoteBrainConfig: (com.foldharness.app.inference.RemoteBrainConfig) -> Unit = {},
    modifier: Modifier = Modifier
) {
    LazyColumn(
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        modifier = modifier.fillMaxSize()
    ) {
        // Live ComponentCallbacks2 onTrimMemory warning banner
        if (memoryPressure.severity != MemoryPressureSeverity.NOMINAL && memoryPressure.warningMessage != null) {
            item {
                val warnColor = if (memoryPressure.severity == MemoryPressureSeverity.CRITICAL) DestructiveCrimson else ApprovalAmber
                Card(
                    colors = CardDefaults.cardColors(containerColor = warnColor.copy(alpha = 0.14f)),
                    border = BorderStroke(1.5.dp, warnColor),
                    shape = RoundedCornerShape(16.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Warning, contentDescription = null, tint = warnColor)
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = "RAM Pressure Guardrail (${memoryPressure.severity.name})",
                                style = MaterialTheme.typography.labelLarge,
                                color = warnColor,
                                fontWeight = FontWeight.Bold
                            )
                        }
                        Spacer(Modifier.height(6.dp))
                        Text(memoryPressure.warningMessage, style = MaterialTheme.typography.bodySmall, color = TextPrimary)
                        Spacer(Modifier.height(8.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                text = "Pruned turns: ${memoryPressure.totalTrimmedTurns}",
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                color = TextMuted
                            )
                            OutlinedButton(onClick = onDismissMemoryWarning, shape = RoundedCornerShape(10.dp)) {
                                Text("Acknowledge", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
            }
        }

        // Live NPU % / GPU % / CPU % Utilization Gauges & Sparkline
        item {
            LiveAcceleratorCard(snapshot = computeUtilization)
        }

        // Hero NPU Profiling & Segmented 12 GB RAM Telemetry Dashboard
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                border = BorderStroke(1.dp, SlateBorder),
                shape = RoundedCornerShape(18.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Speed, contentDescription = null, tint = NpuEmerald, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(8.dp))
                            Text(
                                text = "Hexagon NPU & 12 GB RAM HUD",
                                style = MaterialTheme.typography.titleSmall,
                                color = TextPrimary
                            )
                        }
                        IconButton(onClick = onRefreshTelemetry) {
                            Icon(Icons.Default.Refresh, contentDescription = "Refresh telemetry", tint = NpuEmerald)
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        KpiStatCard(
                            label = "PREFILL",
                            value = String.format(Locale.US, "%.1f", metrics.prefillTokPerSec),
                            unit = "tok/s",
                            accent = ToolCobalt,
                            modifier = Modifier.weight(1f)
                        )
                        KpiStatCard(
                            label = "DECODE",
                            value = String.format(Locale.US, "%.1f", metrics.decodeTokPerSec),
                            unit = "tok/s",
                            accent = NpuEmerald,
                            modifier = Modifier.weight(1f)
                        )
                        KpiStatCard(
                            label = "TTFT",
                            value = String.format(Locale.US, "%.0f", metrics.ttftMs),
                            unit = "ms",
                            accent = ApprovalAmber,
                            modifier = Modifier.weight(1f)
                        )
                    }

                    Spacer(Modifier.height(12.dp))
                    val totalMb = hardwareInfo.totalRamMb.coerceAtLeast(1L)
                    val availGb = hardwareInfo.availableRamMb / 1024.0
                    val totalGb = totalMb / 1024.0
                    val readyStatus = engineStatus as? EngineStatus.Ready
                    val footprintBytes = readyStatus?.weightSizeBytes ?: configState.contextPolicy.weightSizeBytes
                    val kvMb = MemoryGuardrails.estimateKvCacheMb(
                        contextTokens = readyStatus?.contextLength ?: configState.contextLength,
                        weightBytes = footprintBytes,
                        q8KvCache = (readyStatus?.kvCacheQuantization == MemoryGuardrails.KV_CACHE_Q8_0) ||
                            configState.contextPolicy.enableQ8KvCache
                    )
                    val modelMb = (footprintBytes / (1024L * 1024L)).coerceAtLeast(0L)
                    val osOtherMb = (hardwareInfo.usedRamMb - modelMb).coerceAtLeast(0L)

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(
                            text = "availMem ${String.format(Locale.US, "%.2f", availGb)} / ${String.format(Locale.US, "%.1f", totalGb)} GB",
                            style = MaterialTheme.typography.labelMedium.copy(fontFamily = FontFamily.Monospace),
                            color = if (hardwareInfo.isLowMemory) DestructiveCrimson else NpuEmerald
                        )
                        Surface(
                            color = (if (hardwareInfo.isLowMemory) DestructiveCrimson else NpuEmerald).copy(alpha = 0.14f),
                            shape = RoundedCornerShape(6.dp)
                        ) {
                            Text(
                                text = "lowMemory=${hardwareInfo.isLowMemory}",
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                color = if (hardwareInfo.isLowMemory) DestructiveCrimson else NpuEmerald,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }

                    Spacer(Modifier.height(6.dp))
                    // Segmented Memory Bar: OS + Model Weights + KV Cache + Free
                    val osFrac = (osOtherMb.toFloat() / totalMb.toFloat()).coerceIn(0f, 1f)
                    val modelFrac = (modelMb.toFloat() / totalMb.toFloat()).coerceIn(0f, (1f - osFrac).coerceAtLeast(0f))
                    val kvFrac = (kvMb.toFloat() / totalMb.toFloat()).coerceIn(0f, (1f - osFrac - modelFrac).coerceAtLeast(0f))
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(10.dp)
                            .clip(RoundedCornerShape(999.dp))
                            .background(TerminalBg)
                    ) {
                        if (osFrac > 0.005f) {
                            Box(Modifier.fillMaxHeight().weight(osFrac).background(SlateBorder))
                        }
                        if (modelFrac > 0.005f) {
                            Box(Modifier.fillMaxHeight().weight(modelFrac).background(NpuEmerald))
                        }
                        if (kvFrac > 0.005f) {
                            Box(Modifier.fillMaxHeight().weight(kvFrac).background(ToolCobalt))
                        }
                        val freeFrac = (1f - osFrac - modelFrac - kvFrac).coerceAtLeast(0.01f)
                        Box(Modifier.fillMaxHeight().weight(freeFrac).background(Color.Transparent))
                    }

                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = "Weights: ${MemoryGuardrails.formatBytesGb(footprintBytes)} / ${MemoryGuardrails.SAFE_WEIGHT_CAP_GB} GB cap • KV: ~${kvMb} MB (${readyStatus?.kvCacheQuantization ?: configState.contextPolicy.kvCacheQuantization})",
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = ToolCobalt
                    )
                    Text(
                        text = "SoC ${hardwareInfo.socModel} • Target ${configState.chipset} • API ${hardwareInfo.androidApi} • ${metrics.activeComputeUnit.label}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = TextMuted
                    )
                }
            }
        }

        // Bundled Zero-Setup Model Banner
        if (configState.bootstrap.bundledModelPresent) {
            item {
                val isSelected = configState.selectedModelName == BundledModelBootstrapper.MODEL_KEY
                Card(
                    colors = CardDefaults.cardColors(containerColor = NpuEmerald.copy(alpha = 0.09f)),
                    border = BorderStroke(1.2.dp, NpuEmerald.copy(alpha = 0.65f)),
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
                                Icon(Icons.Default.Bolt, contentDescription = null, tint = NpuEmerald, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    text = BundledModelBootstrapper.DISPLAY_NAME,
                                    style = MaterialTheme.typography.labelLarge,
                                    color = TextPrimary,
                                    fontWeight = FontWeight.Bold
                                )
                            }
                            Surface(
                                color = NpuEmerald.copy(alpha = 0.2f),
                                shape = RoundedCornerShape(6.dp)
                            ) {
                                Text(
                                    text = "BUNDLED • 1.06 GB",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = NpuEmerald,
                                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                )
                            }
                        }
                        Spacer(Modifier.height(4.dp))
                        Text(
                            text = "Pre-packaged Q4_0 GGUF tuned for Hexagon NPU + native <tool_call> execution with zero setup.",
                            style = MaterialTheme.typography.bodySmall,
                            color = TextMuted
                        )
                        if (!isSelected) {
                            Spacer(Modifier.height(8.dp))
                            OutlinedButton(
                                onClick = { onSelectDownloaded(BundledModelBootstrapper.MODEL_KEY) },
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Text("Switch to Bundled Model", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
            }
        }

        // Runtime, Compute Unit & Dynamic Context Slider Card
        item {
            val policy = configState.contextPolicy
            val stepCount = ((policy.maxTokens - policy.minTokens) / 1024 - 1).coerceAtLeast(0)

            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                border = BorderStroke(1.dp, SlateBorder),
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Memory, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = "GenieX Runtime & Context Guardrails",
                            style = MaterialTheme.typography.titleSmall,
                            color = TextPrimary
                        )
                    }

                    Spacer(Modifier.height(10.dp))
                    Text("RUNTIME", style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace), color = TextMuted)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        GenieRuntime.entries.forEach { rt ->
                            FilterChip(
                                selected = configState.selectedRuntime == rt,
                                onClick = { onSelectRuntime(rt) },
                                label = { Text(rt.label, style = MaterialTheme.typography.labelSmall) }
                            )
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = if (configState.selectedRuntime == GenieRuntime.QAIRT) {
                            "COMPUTE UNIT (QAIRT IS HEXAGON NPU-ONLY)"
                        } else {
                            "COMPUTE UNIT (LLAMA.CPP GGUF)"
                        },
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = TextMuted
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ComputeUnit.entries.forEach { unit ->
                            val enabled = configState.selectedRuntime == GenieRuntime.LLAMA_CPP || unit == ComputeUnit.NPU
                            FilterChip(
                                selected = configState.selectedComputeUnit == unit,
                                enabled = enabled,
                                onClick = { onSelectComputeUnit(unit) },
                                label = { Text(unit.label, style = MaterialTheme.typography.labelSmall) }
                            )
                        }
                    }

                    Spacer(Modifier.height(10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "Context: ${configState.contextLength} tokens",
                            style = MaterialTheme.typography.labelLarge.copy(fontFamily = FontFamily.Monospace),
                            color = TextPrimary
                        )
                        Surface(
                            color = (if (policy.enableQ8KvCache) ApprovalAmber else NpuEmerald).copy(alpha = 0.14f),
                            shape = RoundedCornerShape(6.dp)
                        ) {
                            Text(
                                text = policy.tierLabel,
                                style = MaterialTheme.typography.labelSmall,
                                color = if (policy.enableQ8KvCache) ApprovalAmber else NpuEmerald,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                        }
                    }

                    @Suppress("DEPRECATION")
                    Slider(
                        value = configState.contextLength.toFloat().coerceIn(policy.minTokens.toFloat(), policy.maxTokens.toFloat()),
                        onValueChange = { onChangeContextLength(it.toInt()) },
                        valueRange = policy.minTokens.toFloat()..policy.maxTokens.toFloat(),
                        steps = stepCount,
                        enabled = configState.selectedRuntime == GenieRuntime.LLAMA_CPP
                    )
                    Text(
                        text = if (configState.selectedRuntime == GenieRuntime.QAIRT) {
                            "QAIRT bundles use compile-time fixed context; slider applies to llama.cpp GGUF models."
                        } else {
                            "Range: ${policy.minTokens}–${policy.maxTokens} • Default: ${policy.defaultTokens} • KV: ${policy.kvCacheQuantization}"
                        },
                        style = MaterialTheme.typography.labelSmall,
                        color = TextMuted
                    )

                    Spacer(Modifier.height(12.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        Button(
                            onClick = onLoadSelected,
                            colors = ButtonDefaults.buttonColors(containerColor = NpuEmerald, contentColor = Color(0xFF031F16)),
                            shape = RoundedCornerShape(12.dp),
                            modifier = Modifier.weight(1f)
                        ) {
                            Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Load Selected", fontWeight = FontWeight.Bold)
                        }
                        OutlinedButton(onClick = onUnloadModel, shape = RoundedCornerShape(12.dp)) {
                            Text("Unload")
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    OutlinedButton(
                        onClick = onImportLocalGguf,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.Default.FileOpen, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Import Local .gguf (HubSource.LOCALFS)")
                    }
                }
            }
        }

        if (configState.activePullModel != null) {
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = ToolCobalt.copy(alpha = 0.12f)),
                    border = BorderStroke(1.dp, ToolCobalt),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(Modifier.padding(12.dp)) {
                        Text(
                            text = "Pulling ${configState.activePullModel} (resumable)",
                            style = MaterialTheme.typography.labelLarge,
                            color = ToolCobalt,
                            fontWeight = FontWeight.Bold
                        )
                        Spacer(Modifier.height(6.dp))
                        LinearProgressIndicator(
                            progress = { configState.pullProgress },
                            color = ToolCobalt,
                            trackColor = SlateSurfaceHighest,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(6.dp)
                                .clip(RoundedCornerShape(999.dp))
                        )
                        Spacer(Modifier.height(4.dp))
                        Text(configState.pullStatusText, style = MaterialTheme.typography.labelSmall, color = TextMuted)
                    }
                }
            }
        }

        item {
            Text(
                text = "OPTIONAL UPGRADE CATALOG (SM8850 QAIRT & Q4_0)",
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                color = NpuEmerald,
                fontWeight = FontWeight.Bold
            )
        }

        items(ModelCatalog.presets, key = { it.id }) { preset ->
            val isDownloaded = configState.downloadedModels.contains(preset.modelName)
            val isSelected = configState.selectedModelName == preset.modelName
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                border = BorderStroke(if (isSelected) 1.5.dp else 1.dp, if (isSelected) NpuEmerald else SlateBorder),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(preset.displayName, style = MaterialTheme.typography.labelLarge, color = TextPrimary)
                            Text(
                                text = "${preset.runtime.wireValue} • ${preset.approxSizeLabel}" +
                                    (preset.chipset?.let { " • $it" } ?: " • ${preset.precision ?: "Q4_0"}"),
                                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                color = ToolCobalt
                            )
                        }
                        if (isDownloaded) {
                            Surface(color = NpuEmerald.copy(alpha = 0.14f), shape = RoundedCornerShape(6.dp)) {
                                Text(
                                    text = "ON DISK",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = NpuEmerald,
                                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                                )
                            }
                        }
                    }
                    Spacer(Modifier.height(4.dp))
                    Text(preset.description, style = MaterialTheme.typography.bodySmall, color = TextMuted)
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { onSelectPreset(preset) }, shape = RoundedCornerShape(10.dp)) {
                            Text(if (isSelected) "Selected" else "Select", style = MaterialTheme.typography.labelSmall)
                        }
                        Button(
                            onClick = { onPullPreset(preset) },
                            enabled = configState.activePullModel == null,
                            shape = RoundedCornerShape(10.dp)
                        ) {
                            Icon(Icons.Default.CloudDownload, contentDescription = null, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(4.dp))
                            Text(if (isDownloaded) "Verify" else "Pull", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }

        if (configState.downloadedModels.isNotEmpty()) {
            item {
                Text(
                    text = "CACHED ON DEVICE (${configState.downloadedModels.size})",
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = ToolCobalt,
                    fontWeight = FontWeight.Bold
                )
            }
            items(configState.downloadedModels, key = { "cached_$it" }) { name ->
                Surface(
                    color = TerminalBg,
                    border = BorderStroke(1.dp, SlateBorder),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = name,
                            style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                            color = TextPrimary,
                            modifier = Modifier.weight(1f)
                        )
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedButton(onClick = { onSelectDownloaded(name) }, shape = RoundedCornerShape(8.dp)) {
                                Text("Use", style = MaterialTheme.typography.labelSmall)
                            }
                            IconButton(onClick = { onRemoveModel(name) }) {
                                Icon(Icons.Default.Delete, contentDescription = "Delete model", tint = DestructiveCrimson)
                            }
                        }
                    }
                }
            }
        }

        // Optional PC Freefall Bridge (connect over Wi-Fi to desktop Gemma 4 E4B llama-server or OpenAI endpoint)
        item {
            RemoteBrainBridgeCard(
                config = remoteBrainConfig,
                onUpdate = onUpdateRemoteBrainConfig
            )
        }
    }
}

@Composable
private fun RemoteBrainBridgeCard(
    config: com.foldharness.app.inference.RemoteBrainConfig,
    onUpdate: (com.foldharness.app.inference.RemoteBrainConfig) -> Unit
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
        border = BorderStroke(
            1.dp,
            if (config.enabled) ToolCobalt else SlateBorder
        ),
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        text = "PC Freefall / Remote Brain (Optional)",
                        style = MaterialTheme.typography.titleSmall,
                        color = if (config.enabled) ToolCobalt else TextPrimary
                    )
                    Text(
                        text = "Keep OFF for 100% local SM8850 NPU. Flip ON to route complex reasoning over Wi-Fi to your PC's Freefall Gemma 4 E4B llama-server.",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextMuted
                    )
                }
                androidx.compose.material3.Switch(
                    checked = config.enabled,
                    onCheckedChange = { onUpdate(config.copy(enabled = it)) }
                )
            }
            if (config.enabled) {
                androidx.compose.material3.OutlinedTextField(
                    value = config.baseUrl,
                    onValueChange = { onUpdate(config.copy(baseUrl = it)) },
                    label = { Text("Endpoint URL (e.g. http://192.168.1.50:8080/v1)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                androidx.compose.material3.OutlinedTextField(
                    value = config.modelId,
                    onValueChange = { onUpdate(config.copy(modelId = it)) },
                    label = { Text("Model ID (e.g. gemma-4-E4B-it)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                androidx.compose.material3.OutlinedTextField(
                    value = config.apiKey,
                    onValueChange = { onUpdate(config.copy(apiKey = it)) },
                    label = { Text("API Key (optional for local PC llama-server)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
            }
        }
    }
}

@Composable
private fun LiveAcceleratorCard(
    snapshot: com.foldharness.app.inference.ComputeUtilizationSnapshot
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
        border = BorderStroke(1.dp, NpuEmerald.copy(alpha = 0.35f)),
        shape = RoundedCornerShape(18.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Bolt, contentDescription = null, tint = NpuEmerald, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(
                        text = "Live Compute Load",
                        style = MaterialTheme.typography.titleSmall,
                        color = TextPrimary
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Surface(
                        color = TerminalBg,
                        shape = RoundedCornerShape(6.dp),
                        border = BorderStroke(1.dp, SlateBorder)
                    ) {
                        Text(
                            text = snapshot.activePhase.name,
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = if (snapshot.activePhase == com.foldharness.app.inference.InferencePhase.IDLE) TextMuted else NpuEmerald,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                        )
                    }
                    Surface(
                        color = TerminalBg,
                        shape = RoundedCornerShape(6.dp),
                        border = BorderStroke(1.dp, SlateBorder)
                    ) {
                        Text(
                            text = snapshot.thermalStatusLabel,
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = if (snapshot.thermalStatusLabel == "Cool") ToolCobalt else ApprovalAmber,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                        )
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            UtilizationBarRow(
                label = "Hexagon NPU",
                percent = snapshot.npuPercent,
                sourceTag = snapshot.npuSource,
                accent = NpuEmerald
            )
            Spacer(Modifier.height(8.dp))
            UtilizationBarRow(
                label = "Adreno GPU",
                percent = snapshot.gpuPercent,
                sourceTag = snapshot.gpuSource,
                accent = ToolCobalt
            )
            Spacer(Modifier.height(8.dp))
            UtilizationBarRow(
                label = "Kryo CPU (App)",
                percent = snapshot.cpuPercent,
                sourceTag = "Proc",
                accent = ApprovalAmber
            )

            Spacer(Modifier.height(10.dp))
            // Mini real-time sparkline comparing NPU (emerald) and GPU (cyan) over last 20 polls
            androidx.compose.foundation.Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(42.dp)
                    .clip(RoundedCornerShape(8.dp))
                    .background(TerminalBg)
            ) {
                val npuPts = snapshot.npuHistory
                val gpuPts = snapshot.gpuHistory
                val count = npuPts.size.coerceAtLeast(2)
                val stepX = size.width / (count - 1).toFloat()

                for (i in 0 until count - 1) {
                    val x1 = i * stepX
                    val x2 = (i + 1) * stepX
                    val ny1 = size.height - (npuPts[i] / 100f) * (size.height - 6f) - 3f
                    val ny2 = size.height - (npuPts[i + 1] / 100f) * (size.height - 6f) - 3f
                    drawLine(
                        color = NpuEmerald,
                        start = androidx.compose.ui.geometry.Offset(x1, ny1),
                        end = androidx.compose.ui.geometry.Offset(x2, ny2),
                        strokeWidth = 3f
                    )
                    val gy1 = size.height - (gpuPts[i] / 100f) * (size.height - 6f) - 3f
                    val gy2 = size.height - (gpuPts[i + 1] / 100f) * (size.height - 6f) - 3f
                    drawLine(
                        color = ToolCobalt.copy(alpha = 0.8f),
                        start = androidx.compose.ui.geometry.Offset(x1, gy1),
                        end = androidx.compose.ui.geometry.Offset(x2, gy2),
                        strokeWidth = 2.5f
                    )
                }
            }
        }
    }
}

@Composable
private fun UtilizationBarRow(
    label: String,
    percent: Int,
    sourceTag: String,
    accent: Color
) {
    Column {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(label, style = MaterialTheme.typography.labelMedium, color = TextPrimary)
                Text(
                    text = "[$sourceTag]",
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = TextMuted
                )
            }
            Text(
                text = "$percent%",
                style = MaterialTheme.typography.labelLarge.copy(fontFamily = FontFamily.Monospace),
                color = accent,
                fontWeight = FontWeight.Bold
            )
        }
        Spacer(Modifier.height(4.dp))
        LinearProgressIndicator(
            progress = { (percent / 100f).coerceIn(0f, 1f) },
            color = accent,
            trackColor = TerminalBg,
            modifier = Modifier
                .fillMaxWidth()
                .height(7.dp)
                .clip(RoundedCornerShape(999.dp))
        )
    }
}

@Composable
private fun KpiStatCard(
    label: String,
    value: String,
    unit: String,
    accent: Color,
    modifier: Modifier = Modifier
) {
    Surface(
        color = TerminalBg,
        border = BorderStroke(1.dp, accent.copy(alpha = 0.35f)),
        shape = RoundedCornerShape(12.dp),
        modifier = modifier
    ) {
        Column(Modifier.padding(10.dp)) {
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                color = TextMuted
            )
            Spacer(Modifier.height(3.dp))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    text = value,
                    style = MaterialTheme.typography.titleMedium.copy(fontFamily = FontFamily.Monospace),
                    color = accent,
                    fontWeight = FontWeight.Bold
                )
                Spacer(Modifier.width(3.dp))
                Text(
                    text = unit,
                    style = MaterialTheme.typography.labelSmall,
                    color = TextMuted
                )
            }
        }
    }
}
