package com.foldharness.app.ui.components

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.StepHistoryItem
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.overlay.HudState
import com.foldharness.app.ui.BootstrapUiState
import com.foldharness.app.ui.theme.FreefallAccent
import com.foldharness.app.ui.theme.FreefallLine
import com.foldharness.app.ui.theme.FreefallMuted
import com.foldharness.app.ui.theme.FreefallRaised
import com.foldharness.app.ui.theme.FreefallSecondary
import com.foldharness.app.ui.theme.FreefallStrong
import com.foldharness.app.ui.theme.FreefallStrongInk
import com.foldharness.app.ui.theme.FreefallSurface
import com.foldharness.app.ui.theme.FreefallText
import com.foldharness.app.ui.theme.FreefallWarn
import java.util.Locale

/**
 * Exact 1:1 Compose vector port of Freefall PC's two falling solid chevrons (`src/freefall/ui/theme.py:_mark`).
 */
@Composable
fun FreefallMarkIcon(
    color: Color,
    size: Dp = 18.dp,
    modifier: Modifier = Modifier
) {
    Canvas(modifier = modifier.size(size)) {
        val s = this.size.minDimension / 16f
        for (y in floatArrayOf(3.2f, 7.8f)) {
            val path = Path().apply {
                moveTo(2.4f * s, y * s)
                lineTo(8f * s, (y + 3.6f) * s)
                lineTo(13.6f * s, y * s)
                lineTo(13.6f * s, (y + 2.5f) * s)
                lineTo(8f * s, (y + 6.1f) * s)
                lineTo(2.4f * s, (y + 2.5f) * s)
                close()
            }
            drawPath(path = path, color = color)
        }
    }
}

/**
 * Minimal 5-bar sky-blue waveform matching `bar_dark.png` Listening state.
 */
@Composable
fun FreefallListeningWave(
    energy: Float,
    fftBands: List<Float>,
    modifier: Modifier = Modifier
) {
    Canvas(modifier = modifier.size(width = 24.dp, height = 16.dp)) {
        val barW = size.width / 9f
        val clampedE = energy.coerceIn(0.18f, 1f)
        for (i in 0 until 5) {
            val band = fftBands.getOrNull(i * 6)?.coerceIn(0.18f, 1f) ?: clampedE
            val env = when (i) {
                2 -> 1f
                1, 3 -> 0.72f
                else -> 0.44f
            }
            val bh = ((band * 0.65f + clampedE * 0.35f) * env * size.height).coerceAtLeast(barW)
            val x = i * barW * 2f
            val y = (size.height - bh) / 2f
            drawRoundRect(
                color = FreefallAccent,
                topLeft = Offset(x, y),
                size = Size(barW, bh),
                cornerRadius = CornerRadius(barW / 2f, barW / 2f)
            )
        }
    }
}

/**
 * Exact 1:1 Compose implementation of Freefall PC's unified command bar (`docs/ui_previews/bar_dark.png`).
 */
@Composable
fun FreefallOneBar(
    inputText: String,
    onInputChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onStop: () -> Unit,
    onContinue: () -> Unit,
    onToggleVoice: () -> Unit,
    onOpenSettings: () -> Unit,
    onClearOrClose: () -> Unit,
    onApproveTool: (Boolean) -> Unit,
    onRetryBootstrap: () -> Unit,
    hudState: HudState,
    isRunning: Boolean,
    isPaused: Boolean,
    pauseReason: String,
    isListening: Boolean,
    partialTranscript: String,
    voiceEnergy: Float,
    fftBands: List<Float>,
    askingQuestion: String?,
    statusLine: String,
    stepHistory: List<StepHistoryItem>,
    pendingApproval: PendingToolApproval?,
    engineStatus: EngineStatus,
    bootstrapState: BootstrapUiState,
    modifier: Modifier = Modifier
) {
    var stepsExpanded by rememberSaveable { mutableStateOf(false) }

    val markColor = when {
        pendingApproval != null || isPaused || bootstrapState.errorMessage != null || engineStatus is EngineStatus.Error -> FreefallWarn
        isListening || isRunning || hudState in setOf(HudState.LISTENING, HudState.THINKING, HudState.ACTING) -> FreefallAccent
        else -> FreefallMuted
    }

    val placeholder = when {
        isListening -> "Listening"
        !askingQuestion.isNullOrBlank() -> "Your answer"
        isRunning -> "Change or add something"
        else -> "Ask Freefall"
    }

    Surface(
        modifier = modifier.fillMaxWidth(),
        color = FreefallSurface,
        shape = RoundedCornerShape(20.dp),
        border = BorderStroke(1.dp, FreefallLine),
        shadowElevation = 10.dp
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 11.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // Top bar row: [Freefall » Mark] [Input] [Wave?] [Mic] [Send/Stop] [×]
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .clickable { onOpenSettings() },
                    contentAlignment = Alignment.Center
                ) {
                    FreefallMarkIcon(color = markColor, size = 18.dp)
                }

                Box(
                    modifier = Modifier.weight(1f),
                    contentAlignment = Alignment.CenterStart
                ) {
                    if (inputText.isEmpty()) {
                        Text(
                            text = placeholder,
                            style = MaterialTheme.typography.bodyMedium,
                            color = FreefallMuted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                    BasicTextField(
                        value = inputText,
                        onValueChange = onInputChange,
                        singleLine = true,
                        textStyle = MaterialTheme.typography.bodyMedium.copy(color = FreefallText),
                        cursorBrush = SolidColor(FreefallAccent),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                        keyboardActions = KeyboardActions(onSend = { onSubmit() }),
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag("chat_input")
                    )
                }

                if (isListening) {
                    FreefallListeningWave(energy = voiceEnergy, fftBands = fftBands)
                }

                Box(
                    modifier = Modifier
                        .size(30.dp)
                        .clip(CircleShape)
                        .clickable { onToggleVoice() },
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        imageVector = Icons.Default.Mic,
                        contentDescription = "Voice",
                        tint = if (isListening) FreefallAccent else FreefallMuted,
                        modifier = Modifier.size(18.dp)
                    )
                }

                if (inputText.isNotBlank()) {
                    Box(
                        modifier = Modifier
                            .size(30.dp)
                            .clip(CircleShape)
                            .background(FreefallStrong)
                            .clickable { onSubmit() }
                            .testTag("send_button"),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(
                            imageVector = Icons.Default.ArrowUpward,
                            contentDescription = "Send",
                            tint = FreefallStrongInk,
                            modifier = Modifier.size(17.dp)
                        )
                    }
                } else if (isRunning) {
                    Box(
                        modifier = Modifier
                            .size(30.dp)
                            .clip(CircleShape)
                            .background(FreefallStrong)
                            .clickable { onStop() }
                            .testTag("stop_button"),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(
                            imageVector = Icons.Default.Stop,
                            contentDescription = "Stop",
                            tint = FreefallStrongInk,
                            modifier = Modifier.size(16.dp)
                        )
                    }
                }

                Box(
                    modifier = Modifier
                        .size(28.dp)
                        .clip(CircleShape)
                        .clickable { onClearOrClose() },
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        imageVector = Icons.Default.Close,
                        contentDescription = "Clear",
                        tint = FreefallMuted,
                        modifier = Modifier.size(16.dp)
                    )
                }
            }

            // State 1: Model bootstrap / error inline banner (matches bottom two cards of bar_dark.png)
            if (bootstrapState.isActive) {
                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(
                        text = bootstrapState.stageLabel.ifBlank { "Starting the model" },
                        style = MaterialTheme.typography.bodySmall,
                        color = FreefallSecondary
                    )
                    LinearProgressIndicator(
                        progress = { bootstrapState.progress.coerceIn(0.05f, 1f) },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(3.dp)
                            .clip(RoundedCornerShape(999.dp)),
                        color = FreefallAccent,
                        trackColor = FreefallRaised
                    )
                }
            } else if (bootstrapState.errorMessage != null || engineStatus is EngineStatus.Error) {
                val errMsg = bootstrapState.errorMessage ?: (engineStatus as? EngineStatus.Error)?.message.orEmpty()
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Text(
                        text = errMsg.ifBlank { "The model couldn't start." },
                        style = MaterialTheme.typography.bodySmall,
                        color = FreefallWarn,
                        modifier = Modifier.weight(1f)
                    )
                    Surface(
                        color = FreefallRaised,
                        border = BorderStroke(1.dp, FreefallLine),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.clickable { onRetryBootstrap() }
                    ) {
                        Text(
                            text = "Fix",
                            style = MaterialTheme.typography.labelMedium,
                            color = FreefallText,
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                        )
                    }
                }
            }

            // State 2: Consequence-based inline approval gate (matches bar_dark.png row 3 right)
            if (pendingApproval != null) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 2.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    Text(
                        text = pendingApproval.riskReason.ifBlank { "Confirm ${pendingApproval.toolName}" },
                        style = MaterialTheme.typography.titleSmall,
                        color = FreefallText
                    )
                    val actionLine = pendingApproval.plainAction.ifBlank { pendingApproval.argumentsJson.take(96) }
                    if (actionLine.isNotBlank()) {
                        Text(
                            text = actionLine,
                            style = MaterialTheme.typography.bodySmall,
                            color = FreefallSecondary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                    Spacer(Modifier.height(4.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text(
                            text = "Freefall is waiting for you",
                            style = MaterialTheme.typography.labelSmall,
                            color = FreefallMuted,
                            modifier = Modifier.weight(1f)
                        )
                        Surface(
                            color = FreefallRaised,
                            border = BorderStroke(1.dp, FreefallLine),
                            shape = RoundedCornerShape(8.dp),
                            modifier = Modifier.clickable { onApproveTool(false) }
                        ) {
                            Text(
                                text = "Cancel",
                                style = MaterialTheme.typography.labelLarge,
                                color = FreefallText,
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp)
                            )
                        }
                        Surface(
                            color = FreefallStrong,
                            shape = RoundedCornerShape(8.dp),
                            modifier = Modifier.clickable { onApproveTool(true) }
                        ) {
                            Text(
                                text = pendingApproval.confirmVerb.ifBlank { "Allow" },
                                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                                color = FreefallStrongInk,
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 7.dp)
                            )
                        }
                    }
                }
            } else if (isPaused) {
                // State 3: Paused while user interacts (matches bar_dark.png row 3 left)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = pauseReason.ifBlank { "Paused while you use the screen" },
                        style = MaterialTheme.typography.bodySmall,
                        color = FreefallWarn,
                        modifier = Modifier.weight(1f)
                    )
                    Surface(
                        color = FreefallRaised,
                        border = BorderStroke(1.dp, FreefallLine),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.clickable { onContinue() }
                    ) {
                        Text(
                            text = "Continue",
                            style = MaterialTheme.typography.labelLarge,
                            color = FreefallText,
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 6.dp)
                        )
                    }
                }
            } else if (isListening && partialTranscript.isNotBlank()) {
                Text(
                    text = partialTranscript,
                    style = MaterialTheme.typography.bodySmall,
                    color = FreefallText,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis
                )
            } else if (statusLine.isNotBlank() || stepHistory.isNotEmpty()) {
                // State 4: Calm status / reply line + expandable step history (matches bar_dark.png rows 2 & 4)
                val displayStatus = statusLine.ifBlank { stepHistory.lastOrNull()?.label.orEmpty() }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable(enabled = stepHistory.isNotEmpty()) { stepsExpanded = !stepsExpanded },
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = displayStatus,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (displayStatus.contains("nothing on screen confirms", true)) FreefallSecondary else FreefallText.copy(alpha = 0.88f),
                        maxLines = 3,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f)
                    )
                    if (stepHistory.isNotEmpty()) {
                        Spacer(Modifier.width(6.dp))
                        Icon(
                            imageVector = if (stepsExpanded) Icons.Default.KeyboardArrowUp else Icons.Default.KeyboardArrowDown,
                            contentDescription = "Steps",
                            tint = FreefallMuted,
                            modifier = Modifier.size(18.dp)
                        )
                    }
                }

                AnimatedVisibility(visible = stepsExpanded && stepHistory.isNotEmpty()) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 4.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        stepHistory.takeLast(8).forEach { step ->
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                Icon(
                                    imageVector = Icons.Default.Check,
                                    contentDescription = null,
                                    tint = if (step.ok) FreefallMuted else FreefallWarn,
                                    modifier = Modifier.size(13.dp)
                                )
                                Text(
                                    text = step.label,
                                    style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.5.sp),
                                    color = FreefallSecondary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f)
                                )
                                Text(
                                    text = String.format(Locale.US, "%.1fs", step.elapsedSec),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = FreefallMuted
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
