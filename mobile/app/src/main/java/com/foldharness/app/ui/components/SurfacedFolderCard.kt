package com.foldharness.app.ui.components

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.SportsEsports
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.foldharness.app.tools.SurfacedFileItem
import com.foldharness.app.tools.SurfacedFolderState
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.NpuEmerald
import com.foldharness.app.ui.theme.SlateBorder
import com.foldharness.app.ui.theme.TerminalBg
import com.foldharness.app.ui.theme.TextMuted
import com.foldharness.app.ui.theme.TextPrimary
import com.foldharness.app.ui.theme.ToolCobalt
import java.util.Locale

private val ROM_EXTENSIONS = setOf(
    "gba", "gbc", "gb", "nds", "3ds", "cia", "nsp", "xci", "iso", "cso", "chd",
    "rvz", "wbfs", "n64", "z64", "sfc", "smc", "nes", "bin", "cue", "zip", "7z"
)

/**
 * Interactive in-app Surfaced Phone Folder Card displayed whenever Freefall finds or opens
 * any folder on the device (e.g. `/storage/emulated/0/ROMs`). Users can drill into subfolders,
 * tap any file to launch it in its native Android app/emulator, or open in Samsung My Files.
 */
@Composable
fun SurfacedFolderCard(
    folder: SurfacedFolderState,
    onOpenSubfolder: (String) -> Unit,
    onOpenFile: (String) -> Unit,
    onOpenInSystemFiles: (String) -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier
) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Color.Transparent),
        border = BorderStroke(
            1.4.dp,
            Brush.linearGradient(listOf(ToolCobalt, Color(0xFF818CF8), NpuEmerald))
        ),
        shape = RoundedCornerShape(18.dp),
        modifier = modifier
            .fillMaxWidth()
            .testTag("surfaced_folder_card")
    ) {
        Column(
            modifier = Modifier
                .background(
                    Brush.verticalGradient(listOf(Color(0xFF0A1424), Color(0xFF070C15)))
                )
                .padding(14.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                    Box(
                        modifier = Modifier
                            .size(34.dp)
                            .clip(RoundedCornerShape(10.dp))
                            .background(Brush.linearGradient(listOf(ToolCobalt, NpuEmerald))),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(
                            imageVector = Icons.Default.FolderOpen,
                            contentDescription = null,
                            tint = Color(0xFF041C14),
                            modifier = Modifier.size(19.dp)
                        )
                    }
                    Spacer(Modifier.width(10.dp))
                    Column(modifier = Modifier.weight(1f)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                text = folder.title,
                                style = MaterialTheme.typography.titleSmall,
                                color = TextPrimary,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                            Spacer(Modifier.width(8.dp))
                            Surface(
                                color = NpuEmerald.copy(alpha = 0.16f),
                                border = BorderStroke(1.dp, NpuEmerald.copy(alpha = 0.5f)),
                                shape = RoundedCornerShape(999.dp)
                            ) {
                                Text(
                                    text = "${folder.entries.size} items",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                                    color = NpuEmerald,
                                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp)
                                )
                            }
                        }
                        Text(
                            text = "/${folder.relativePath.trimStart('/')}",
                            style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                            color = ToolCobalt,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }

                IconButton(onClick = onDismiss, modifier = Modifier.size(30.dp)) {
                    Icon(Icons.Default.Close, contentDescription = "Close folder view", tint = TextMuted, modifier = Modifier.size(16.dp))
                }
            }

            Spacer(Modifier.height(10.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (folder.parentAbsolutePath != null) {
                    Surface(
                        color = TerminalBg,
                        border = BorderStroke(1.dp, SlateBorder),
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.clickable { onOpenSubfolder(folder.parentAbsolutePath) }
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Icon(Icons.Default.ArrowUpward, contentDescription = null, tint = ToolCobalt, modifier = Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Up", style = MaterialTheme.typography.labelSmall, color = TextPrimary)
                        }
                    }
                }
                Button(
                    onClick = { onOpenInSystemFiles(folder.absolutePath) },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Color(0xFF0EA5E9),
                        contentColor = Color.White
                    ),
                    shape = RoundedCornerShape(10.dp),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                    modifier = Modifier.testTag("open_in_files_button")
                ) {
                    Icon(Icons.AutoMirrored.Filled.OpenInNew, contentDescription = null, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Open in Files App", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
                }
            }

            Spacer(Modifier.height(10.dp))

            if (folder.entries.isEmpty()) {
                Surface(
                    color = TerminalBg,
                    shape = RoundedCornerShape(10.dp),
                    border = BorderStroke(1.dp, SlateBorder),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = "Folder is empty",
                        style = MaterialTheme.typography.bodySmall,
                        color = TextMuted,
                        modifier = Modifier.padding(12.dp)
                    )
                }
            } else {
                LazyColumn(
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 220.dp)
                ) {
                    items(folder.entries, key = { it.absolutePath }) { item ->
                        SurfacedFileRow(
                            item = item,
                            onClick = {
                                if (item.isDirectory) onOpenSubfolder(item.absolutePath)
                                else onOpenFile(item.absolutePath)
                            }
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SurfacedFileRow(
    item: SurfacedFileItem,
    onClick: () -> Unit
) {
    val ext = item.name.substringAfterLast('.', "").lowercase(Locale.US)
    val isRom = !item.isDirectory && ext in ROM_EXTENSIONS
    val icon = when {
        item.isDirectory -> Icons.Default.Folder
        isRom -> Icons.Default.SportsEsports
        else -> Icons.AutoMirrored.Filled.InsertDriveFile
    }
    val tint = when {
        item.isDirectory -> ApprovalAmber
        isRom -> NpuEmerald
        else -> ToolCobalt
    }

    Surface(
        color = TerminalBg.copy(alpha = 0.88f),
        border = BorderStroke(1.dp, SlateBorder.copy(alpha = 0.7f)),
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.weight(1f)) {
                Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(8.dp))
                Text(
                    text = item.name,
                    style = MaterialTheme.typography.bodySmall,
                    color = TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Spacer(Modifier.width(8.dp))
            Text(
                text = if (item.isDirectory) "${item.childCount} items" else formatBytes(item.sizeBytes),
                style = MaterialTheme.typography.labelSmall.copy(fontFamily = FontFamily.Monospace),
                color = TextMuted
            )
        }
    }
}

private fun formatBytes(bytes: Long): String = when {
    bytes >= 1024L * 1024L * 1024L -> String.format(Locale.US, "%.1f GB", bytes / (1024.0 * 1024.0 * 1024.0))
    bytes >= 1024L * 1024L -> String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0))
    bytes >= 1024L -> String.format(Locale.US, "%.0f KB", bytes / 1024.0)
    else -> "$bytes B"
}
