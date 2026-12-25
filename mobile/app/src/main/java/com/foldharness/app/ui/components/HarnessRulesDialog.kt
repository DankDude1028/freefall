package com.foldharness.app.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.foldharness.app.inference.MemoryGuardrails
import com.foldharness.app.ui.OverCapConfirmationRequest
import com.foldharness.app.ui.theme.ApprovalAmber
import com.foldharness.app.ui.theme.DestructiveCrimson

@Composable
fun HarnessRulesDialog(
    initialRules: String,
    onSave: (String) -> Unit,
    onResetDefault: () -> Unit,
    onDismiss: () -> Unit
) {
    var draft by remember(initialRules) { mutableStateOf(initialRules) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Harness Rules (SOUL.md)", fontWeight = FontWeight.Bold) },
        text = {
            Column {
                Text(
                    text = "Edit the system prompt and tool behavior rules live on-device without rebuilding.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Spacer(Modifier.height(10.dp))
                OutlinedTextField(
                    value = draft,
                    onValueChange = { draft = it },
                    textStyle = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 240.dp, max = 420.dp)
                )
            }
        },
        confirmButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = {
                    onResetDefault()
                    onDismiss()
                }) {
                    Text("Reset Default")
                }
                Button(onClick = {
                    onSave(draft)
                    onDismiss()
                }) {
                    Text("Save Rules")
                }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}

@Composable
fun ModelOverCapWarningDialog(
    request: OverCapConfirmationRequest,
    onConfirmLoadAnyway: () -> Unit,
    onDismiss: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = {
            Text(
                text = "Model Exceeds 5.5 GB Safe Cap",
                color = ApprovalAmber,
                fontWeight = FontWeight.Bold
            )
        },
        text = {
            Text(
                text = "Selected weights '${request.modelName}' measure ${MemoryGuardrails.formatBytesGb(request.weightSizeBytes)}, " +
                    "which exceeds the ${MemoryGuardrails.SAFE_WEIGHT_CAP_GB} GB safe guardrail for 12 GB RAM devices.\n\n" +
                    "Loading it risks Android LMKD termination during long multi-step tool runs. Context will be capped at 8192 tokens with Q8_0 KV cache enabled.",
                style = MaterialTheme.typography.bodyMedium
            )
        },
        confirmButton = {
            Button(
                onClick = onConfirmLoadAnyway,
                colors = ButtonDefaults.buttonColors(containerColor = DestructiveCrimson)
            ) {
                Text("Load Anyway")
            }
        },
        dismissButton = {
            OutlinedButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}
