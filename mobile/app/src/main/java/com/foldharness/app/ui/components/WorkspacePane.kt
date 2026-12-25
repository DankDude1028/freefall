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
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.automirrored.filled.Undo
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.SdStorage
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.data.TransactionEntity
import com.foldharness.app.tools.WorkspaceEntry
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.DestructiveCrimson
import com.foldharness.app.ui.theme.NpuEmerald
import com.foldharness.app.ui.theme.SlateBorder
import com.foldharness.app.ui.theme.SlateSurfaceElevated
import com.foldharness.app.ui.theme.TerminalBg
import com.foldharness.app.ui.theme.TextMuted
import com.foldharness.app.ui.theme.TextPrimary
import com.foldharness.app.ui.theme.ToolCobalt
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun WorkspacePane(
    workspaceLabel: String,
    workspaceModeLabel: String,
    entries: List<WorkspaceEntry>,
    transactions: List<TransactionEntity>,
    useAllFilesMode: Boolean,
    allFilesGranted: Boolean,
    onPickSafFolder: () -> Unit,
    onToggleAllFiles: (Boolean) -> Unit,
    onRequestAllFilesPermission: () -> Unit,
    onRefresh: () -> Unit,
    onUndoTransaction: (TransactionEntity) -> Unit,
    modifier: Modifier = Modifier
) {
    val folderCount = entries.count { it.isDirectory }
    val fileCount = entries.size - folderCount

    LazyColumn(
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
        modifier = modifier.fillMaxSize()
    ) {
        item {
            Card(
                colors = CardDefaults.cardColors(containerColor = SlateSurfaceElevated),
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
                        Column(Modifier.weight(1f)) {
                            Text(
                                text = workspaceLabel,
                                style = MaterialTheme.typography.titleSmall,
                                color = TextPrimary
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = "$workspaceModeLabel • $folderCount folder(s), $fileCount file(s)",
                                style = MaterialTheme.typography.labelSmall,
                                color = ToolCobalt
                            )
                        }
                        IconButton(onClick = onRefresh) {
                            Icon(Icons.Default.Refresh, contentDescription = "Refresh files", tint = NpuEmerald)
                        }
                    }

                    Spacer(Modifier.height(10.dp))
                    Button(
                        onClick = onPickSafFolder,
                        colors = ButtonDefaults.buttonColors(containerColor = NpuEmerald, contentColor = Color(0xFF031F16)),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Icon(Icons.Default.FolderOpen, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("Pick Real Phone Folder (SAF)", fontWeight = FontWeight.Bold)
                    }

                    Spacer(Modifier.height(12.dp))
                    HorizontalDivider(color = SlateBorder)
                    Spacer(Modifier.height(10.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(Modifier.weight(1f)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.SdStorage, contentDescription = null, tint = ApprovalAmber, modifier = Modifier.size(15.dp))
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    text = "Sideload All-Files Mode",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = TextPrimary
                                )
                            }
                            Text(
                                text = if (allFilesGranted) "MANAGE_EXTERNAL_STORAGE active" else "Optional: full /sdcard access",
                                style = MaterialTheme.typography.labelSmall,
                                color = TextMuted
                            )
                        }
                        if (allFilesGranted) {
                            Switch(checked = useAllFilesMode, onCheckedChange = onToggleAllFiles)
                        } else {
                            OutlinedButton(
                                onClick = onRequestAllFilesPermission,
                                shape = RoundedCornerShape(10.dp)
                            ) {
                                Text("Grant", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
            }
        }

        item {
            Text(
                text = "LIVE WORKSPACE TREE",
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                color = NpuEmerald,
                fontWeight = FontWeight.Bold
            )
        }

        if (entries.isEmpty()) {
            item {
                Text(
                    text = "Workspace is empty. Ask the agent to create folders or write files.",
                    style = MaterialTheme.typography.bodySmall,
                    color = TextMuted
                )
            }
        } else {
            items(entries, key = { "entry_${it.relativePath}" }) { entry ->
                val extBadge = if (entry.isDirectory) "DIR" else entry.name.substringAfterLast('.', "FILE").uppercase().take(4)
                val badgeColor = when {
                    entry.isDirectory -> ApprovalAmber
                    extBadge == "MD" -> NpuEmerald
                    extBadge == "TXT" -> ToolCobalt
                    else -> Color(0xFFA78BFA)
                }
                Surface(
                    color = SlateSurfaceElevated,
                    border = BorderStroke(1.dp, SlateBorder),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.weight(1f)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(28.dp)
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(badgeColor.copy(alpha = 0.14f)),
                                contentAlignment = Alignment.Center
                            ) {
                                Icon(
                                    imageVector = if (entry.isDirectory) Icons.Default.Folder else Icons.AutoMirrored.Filled.InsertDriveFile,
                                    contentDescription = null,
                                    tint = badgeColor,
                                    modifier = Modifier.size(16.dp)
                                )
                            }
                            Spacer(Modifier.width(10.dp))
                            Text(
                                text = entry.relativePath,
                                style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                                color = TextPrimary
                            )
                        }
                        Spacer(Modifier.width(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            if (!entry.isDirectory) {
                                Text(
                                    text = formatSize(entry.sizeBytes),
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = TextMuted
                                )
                            }
                            Surface(
                                color = badgeColor.copy(alpha = 0.14f),
                                shape = RoundedCornerShape(6.dp)
                            ) {
                                Text(
                                    text = extBadge,
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = badgeColor,
                                    modifier = Modifier.padding(horizontal = 5.dp, vertical = 2.dp)
                                )
                            }
                        }
                    }
                }
            }
        }

        item {
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.History, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text(
                    text = "ROOM UNDO LEDGER (${transactions.size})",
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = ToolCobalt,
                    fontWeight = FontWeight.Bold
                )
            }
        }

        if (transactions.isEmpty()) {
            item {
                Text(
                    text = "File moves, renames, folder creations, and writes are persisted in Room here with one-tap Undo.",
                    style = MaterialTheme.typography.bodySmall,
                    color = TextMuted
                )
            }
        } else {
            items(transactions, key = { "tx_${it.id}" }) { tx ->
                TransactionRowCard(tx = tx, onUndo = { onUndoTransaction(tx) })
            }
        }
    }
}

@Composable
private fun TransactionRowCard(
    tx: TransactionEntity,
    onUndo: () -> Unit
) {
    val canUndo = tx.success && !tx.undone && tx.undoActionType != null
    val timeStr = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date(tx.timestampMs))
    val accent = when {
        tx.undone -> TextMuted
        tx.success -> NpuEmerald
        else -> DestructiveCrimson
    }

    Card(
        colors = CardDefaults.cardColors(containerColor = TerminalBg),
        border = BorderStroke(1.dp, accent.copy(alpha = 0.4f)),
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(11.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Column(Modifier.weight(1f)) {
                Text(
                    text = "${tx.toolName} • $timeStr" + if (tx.undone) " • UNDONE" else "",
                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                    color = accent,
                    fontWeight = FontWeight.Bold
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    text = tx.resultSummary,
                    style = MaterialTheme.typography.bodySmall,
                    color = if (tx.undone) TextMuted else TextPrimary
                )
            }

            if (canUndo) {
                Spacer(Modifier.width(8.dp))
                OutlinedButton(
                    onClick = onUndo,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, ToolCobalt.copy(alpha = 0.6f))
                ) {
                    Icon(Icons.AutoMirrored.Filled.Undo, contentDescription = "Undo", tint = ToolCobalt, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("Undo", style = MaterialTheme.typography.labelSmall, color = ToolCobalt)
                }
            }
        }
    }
}

private fun formatSize(bytes: Long): String = when {
    bytes >= 1024L * 1024L -> String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0))
    bytes >= 1024L -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
    else -> "$bytes B"
}
