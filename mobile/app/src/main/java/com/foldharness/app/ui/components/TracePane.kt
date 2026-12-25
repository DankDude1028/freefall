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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.EditNote
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.HourglassTop
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.ToolTraceEntry
import com.foldharness.app.harness.TraceStatus
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.DestructiveCrimson
import com.foldharness.app.ui.theme.NpuEmerald
import com.foldharness.app.ui.theme.SlateBorder
import com.foldharness.app.ui.theme.SlateSurfaceElevated
import com.foldharness.app.ui.theme.TerminalBg
import com.foldharness.app.ui.theme.TextMuted
import com.foldharness.app.ui.theme.TextPrimary
import com.foldharness.app.ui.theme.ToolCobalt

@Composable
fun TracePane(
    traces: List<ToolTraceEntry>,
    pendingApproval: PendingToolApproval?,
    onApproveTool: (Boolean) -> Unit,
    onOpenRulesEditor: () -> Unit,
    modifier: Modifier = Modifier
) {
    Column(modifier = modifier.fillMaxSize()) {
        // Header + SOUL.md Harness Rules action
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(ToolCobalt.copy(alpha = 0.14f)),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(Icons.Default.Terminal, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(16.dp))
                }
                Spacer(Modifier.width(8.dp))
                Column {
                    Text(
                        text = "ReAct Execution Trace",
                        style = MaterialTheme.typography.titleSmall,
                        color = TextPrimary
                    )
                    Text(
                        text = "${traces.size} recorded tool call(s)",
                        style = MaterialTheme.typography.labelSmall,
                        color = TextMuted
                    )
                }
            }
            OutlinedButton(
                onClick = onOpenRulesEditor,
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, ToolCobalt.copy(alpha = 0.5f))
            ) {
                Icon(Icons.Default.EditNote, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(4.dp))
                Text("SOUL.md", style = MaterialTheme.typography.labelSmall, color = ToolCobalt)
            }
        }

        LazyColumn(
            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.weight(1f)
        ) {
            if (pendingApproval != null) {
                item(key = "trace_pending_${pendingApproval.traceId}") {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                        border = BorderStroke(1.dp, ApprovalAmber),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(
                            modifier = Modifier.padding(14.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            Text(
                                text = pendingApproval.riskReason.ifBlank { "Confirm ${pendingApproval.toolName}" },
                                style = MaterialTheme.typography.titleSmall,
                                color = TextPrimary
                            )
                            Text(
                                text = pendingApproval.plainAction.ifBlank { pendingApproval.argumentsJson.take(96) },
                                style = MaterialTheme.typography.bodySmall,
                                color = TextMuted
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedButton(onClick = { onApproveTool(false) }) {
                                    Text("Cancel")
                                }
                                OutlinedButton(onClick = { onApproveTool(true) }) {
                                    Text(pendingApproval.confirmVerb.ifBlank { "Allow" })
                                }
                            }
                        }
                    }
                }
            }

            if (traces.isEmpty()) {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
                        border = BorderStroke(1.dp, SlateBorder),
                        shape = RoundedCornerShape(16.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(Modifier.padding(16.dp)) {
                            Text(
                                text = "Awaiting <tool_call> Interception",
                                style = MaterialTheme.typography.labelLarge,
                                color = ToolCobalt
                            )
                            Spacer(Modifier.height(6.dp))
                            Text(
                                text = "When the model emits a structured <tool_call>{...}</tool_call>, GenieX halts on the closing stop-word, routes it through the approval gate, and streams every step's JSON payload and latency here.",
                                style = MaterialTheme.typography.bodySmall,
                                color = TextMuted
                            )
                        }
                    }
                }
            }

            items(traces, key = { it.id }) { trace ->
                TraceEntryCard(trace)
            }
        }
    }
}

@Composable
private fun TraceEntryCard(trace: ToolTraceEntry) {
    val (accent, icon) = when (trace.status) {
        TraceStatus.SUCCEEDED -> NpuEmerald to Icons.Default.CheckCircle
        TraceStatus.EXECUTING -> ToolCobalt to Icons.Default.PlayArrow
        TraceStatus.PENDING_APPROVAL -> ApprovalAmber to Icons.Default.HourglassTop
        TraceStatus.REJECTED, TraceStatus.FAILED -> DestructiveCrimson to Icons.Default.Error
    }

    Row(modifier = Modifier.fillMaxWidth()) {
        // Timeline rail
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.padding(top = 12.dp, end = 10.dp)
        ) {
            Box(
                modifier = Modifier
                    .size(10.dp)
                    .clip(CircleShape)
                    .background(accent)
            )
            Box(
                modifier = Modifier
                    .width(2.dp)
                    .height(64.dp)
                    .background(SlateBorder)
            )
        }

        Card(
            colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
            border = BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier.weight(1f)
        ) {
            Column(Modifier.padding(12.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(icon, contentDescription = null, tint = accent, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = "Step ${trace.stepNumber} • ${trace.toolName}",
                            style = MaterialTheme.typography.labelLarge.copy(fontFamily = FontFamily.Monospace),
                            color = accent,
                            fontWeight = FontWeight.Bold
                        )
                    }
                    Surface(
                        color = TerminalBg,
                        shape = RoundedCornerShape(6.dp)
                    ) {
                        Text(
                            text = if (trace.durationMs > 0) "${trace.durationMs}ms" else trace.status.name,
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = TextMuted,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp)
                        )
                    }
                }

                Spacer(Modifier.height(8.dp))
                Surface(
                    color = TerminalBg,
                    shape = RoundedCornerShape(8.dp),
                    border = BorderStroke(1.dp, SlateBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = trace.argumentsJson,
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = TextPrimary,
                        modifier = Modifier.padding(8.dp)
                    )
                }

                if (trace.resultSummary.isNotBlank()) {
                    Spacer(Modifier.height(6.dp))
                    Text(
                        text = trace.resultSummary,
                        style = MaterialTheme.typography.bodySmall,
                        color = accent,
                        fontWeight = FontWeight.Medium
                    )
                }

                if (trace.outputJson.isNotBlank()) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = trace.outputJson.take(360) + if (trace.outputJson.length > 360) "…" else "",
                        style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                        color = TextMuted
                    )
                }
            }
        }
    }
}
