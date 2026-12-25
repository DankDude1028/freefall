package com.foldharness.app.ui.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.foldharness.app.harness.PendingToolApproval
import com.foldharness.app.harness.RiskCategory
import com.foldharness.app.overlay.HudState
import com.foldharness.app.tools.ToolCategory
import kotlinx.coroutines.delay
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin

// Exact Freefall `hud.py` color tokens
val FreefallObsidianTop = Color(0xF511192A)
val FreefallObsidianMid = Color(0xF80B111E)
val FreefallObsidianBot = Color(0xFC070B16)
val FreefallCyan = Color(0xFF38BDF8)
val FreefallCyanBright = Color(0xFF22D3EE)
val FreefallTeal = Color(0xFF2DD4BF)
val FreefallEmerald = Color(0xFF10B981)
val FreefallIndigo = Color(0xFF818CF8)
val FreefallAmber = Color(0xFFF59E0B)
val FreefallAmberBright = Color(0xFFFBBF24)
val FreefallCrimson = Color(0xFFF43F5E)
val FreefallRose = Color(0xFFFB7185)
val FreefallSlateDark = Color(0xFF1E293B)

/**
 * 1:1 Compose port of Freefall `hud.py` `StatusOrb`:
 * Anti-aliased glowing radial halo + bright luminous core + specular highlight dot.
 */
@Composable
fun FreefallStatusOrb(
    hudState: HudState,
    voiceEnergy: Float = 0f,
    size: Dp = 18.dp,
    modifier: Modifier = Modifier
) {
    val transition = rememberInfiniteTransition(label = "ff_orb")
    val breath by transition.animateFloat(
        initialValue = 0f,
        targetValue = 6.283185f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = if (hudState == HudState.IDLE) 2850 else 1140,
                easing = LinearEasing
            )
        ),
        label = "orb_breath"
    )

    val coreColor = when (hudState) {
        HudState.IDLE -> FreefallCyan
        HudState.LISTENING -> FreefallCyanBright
        HudState.THINKING, HudState.ACTING -> FreefallEmerald
        HudState.CONFIRM, HudState.PAUSED -> FreefallAmber
        HudState.OVERRIDE -> FreefallCrimson
    }

    Canvas(modifier = modifier.size(size)) {
        val cx = this.size.width / 2f
        val cy = this.size.height / 2f
        val r = this.size.minDimension / 2f
        val pulse = if (hudState == HudState.LISTENING) {
            (0.65f + voiceEnergy * 0.5f).coerceIn(0.65f, 1f)
        } else {
            0.72f + 0.28f * sin(breath)
        }

        // Outer radial halo
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(coreColor.copy(alpha = 0.57f * pulse), Color.Transparent),
                center = Offset(cx, cy),
                radius = r
            ),
            radius = r,
            center = Offset(cx, cy)
        )
        // Bright luminous core
        drawCircle(
            color = coreColor,
            radius = r * 0.48f,
            center = Offset(cx, cy)
        )
        // Specular highlight dot
        drawCircle(
            color = Color.White.copy(alpha = 0.76f),
            radius = r * 0.16f,
            center = Offset(cx - r * 0.14f, cy - r * 0.14f)
        )
    }
}

/**
 * 1:1 Compose port of Freefall `hud.py` `GlowingDockFrame`:
 * Midnight obsidian frosted-glass dock with soft floating drop halo, subtle top specular glass sheen,
 * and traveling conical aurora perimeter synced to live agent/voice state.
 */
@Composable
fun SkyDiveAuroraDockBox(
    active: Boolean,
    danger: Boolean = false,
    hudState: HudState = if (danger) HudState.CONFIRM else if (active) HudState.ACTING else HudState.IDLE,
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit
) {
    val effectiveState = when {
        danger -> HudState.CONFIRM
        hudState != HudState.IDLE -> hudState
        active -> HudState.ACTING
        else -> HudState.IDLE
    }

    val transition = rememberInfiniteTransition(label = "ff_dock_rim")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (effectiveState) {
                    HudState.ACTING, HudState.THINKING -> 1600
                    HudState.LISTENING -> 2100
                    HudState.CONFIRM, HudState.PAUSED, HudState.OVERRIDE -> 1800
                    HudState.IDLE -> 5400
                },
                easing = LinearEasing
            )
        ),
        label = "rim_phase"
    )

    val rimPalette = when (effectiveState) {
        HudState.IDLE -> listOf(FreefallCyan, FreefallSlateDark, Color(0xFF0EA5E9), FreefallCyan)
        HudState.LISTENING -> listOf(FreefallCyan, FreefallIndigo, FreefallTeal, FreefallCyan)
        HudState.THINKING, HudState.ACTING -> listOf(FreefallEmerald, Color(0xFF06B6D4), FreefallCyan, FreefallEmerald)
        HudState.CONFIRM, HudState.PAUSED -> listOf(FreefallAmber, FreefallCrimson, Color(0xFFFB923C), FreefallAmber)
        HudState.OVERRIDE -> listOf(FreefallCrimson, FreefallRose, Color(0xFFE11D48), FreefallCrimson)
    }

    val rimAlpha = if (effectiveState != HudState.IDLE) 0.95f else 0.55f

    Box(
        modifier = modifier
            .clip(RoundedCornerShape(20.dp))
            .background(
                Brush.verticalGradient(listOf(FreefallObsidianTop, FreefallObsidianMid, FreefallObsidianBot))
            )
    ) {
        Canvas(modifier = Modifier.matchParentSize()) {
            val strokePx = if (effectiveState != HudState.IDLE) 2.4.dp.toPx() else 1.35.dp.toPx()
            val radiusPx = 20.dp.toPx()

            // Specular top-edge glass sheen (exact hud.py line 295)
            drawLine(
                brush = Brush.horizontalGradient(
                    0f to Color.Transparent,
                    0.25f to Color.White.copy(alpha = 0.14f),
                    0.75f to Color.White.copy(alpha = 0.14f),
                    1f to Color.Transparent
                ),
                start = Offset(radiusPx, 1.2.dp.toPx()),
                end = Offset(size.width - radiusPx, 1.2.dp.toPx()),
                strokeWidth = 1.dp.toPx()
            )

            // Rotating conical aurora perimeter (rotates ONLY the shader matrix, keeping the rounded border crisp!)
            val sweepShader = android.graphics.SweepGradient(
                center.x,
                center.y,
                rimPalette.map { it.copy(alpha = rimAlpha).toArgb() }.toIntArray(),
                floatArrayOf(0f, 0.35f, 0.7f, 1f)
            ).apply {
                val m = android.graphics.Matrix()
                m.setRotate(phase, center.x, center.y)
                setLocalMatrix(m)
            }
            drawRoundRect(
                brush = androidx.compose.ui.graphics.ShaderBrush(sweepShader),
                topLeft = Offset(strokePx / 2f, strokePx / 2f),
                size = Size(size.width - strokePx, size.height - strokePx),
                cornerRadius = CornerRadius(radiusPx, radiusPx),
                style = Stroke(width = strokePx)
            )
        }
        Box(modifier = Modifier.padding(2.dp)) {
            content()
        }
    }
}

/**
 * 1:1 Compose port of Freefall `hud.py` `AuroraVoiceBar`:
 * 32-bar mirrored organic voice visualizer with frosted `#070B16` bed, radial ambient vocal nebula,
 * spring-damped attack/decay, dual-harmonic acting wave, and floating white gravity peak-hold dots!
 */
@Composable
fun AuroraVoiceBar(
    bands: List<Float>,
    active: Boolean,
    hudState: HudState = if (active) HudState.LISTENING else HudState.IDLE,
    modifier: Modifier = Modifier
) {
    val nHalf = 16
    val display = remember { FloatArray(nHalf) { 0.09f } }
    val peaks = remember { FloatArray(nHalf) { 0.09f } }
    var frameTick by remember { mutableLongStateOf(0L) }

    // 30 FPS smooth spring animation loop (matches hud.py tick() attack=0.52, decay=0.21, peak gravity=0.014)
    LaunchedEffect(active, hudState) {
        val t0 = System.nanoTime()
        while (true) {
            val now = (System.nanoTime() - t0) / 1_000_000_000f
            for (i in 0 until nHalf) {
                val tgt = when {
                    active && bands.isNotEmpty() -> {
                        val srcIdx = ((i.toFloat() / (nHalf - 1)) * (bands.size - 1)).toInt().coerceIn(0, bands.lastIndex)
                        bands[srcIdx].coerceIn(0.08f, 1f)
                    }
                    hudState == HudState.ACTING || hudState == HudState.THINKING -> {
                        val w1 = abs(sin(now * 6.8f - i * 0.36f))
                        val w2 = abs(cos(now * 3.9f + i * 0.24f))
                        0.22f + 0.38f * (0.65f * w1 + 0.35f * w2)
                    }
                    hudState == HudState.LISTENING -> {
                        0.18f + 0.18f * abs(sin(now * 4.2f - i * 0.30f))
                    }
                    hudState == HudState.CONFIRM -> {
                        0.18f + 0.20f * abs(sin(now * 5.0f - i * 0.25f))
                    }
                    else -> {
                        0.09f + 0.06f * sin(now * 2.0f + i * 0.42f)
                    }
                }
                val k = if (tgt > display[i]) 0.52f else 0.21f
                display[i] += (tgt - display[i]) * k
                if (display[i] >= peaks[i]) {
                    peaks[i] = display[i]
                } else {
                    peaks[i] = maxOf(display[i], peaks[i] - 0.014f)
                }
            }
            frameTick++
            delay(33L)
        }
    }

    val isLive = active || hudState in listOf(HudState.LISTENING, HudState.ACTING, HudState.THINKING)
    val barBrush = when {
        active || hudState == HudState.LISTENING -> Brush.horizontalGradient(
            0f to FreefallCyan,
            0.28f to FreefallCyanBright,
            0.50f to FreefallEmerald,
            0.72f to FreefallIndigo,
            1f to FreefallCyan
        )
        hudState == HudState.ACTING || hudState == HudState.THINKING -> Brush.horizontalGradient(
            0f to FreefallEmerald,
            0.50f to Color(0xFF06B6D4),
            1f to FreefallCyan
        )
        hudState == HudState.CONFIRM -> Brush.horizontalGradient(
            0f to FreefallAmberBright,
            0.50f to FreefallCrimson,
            1f to FreefallAmberBright
        )
        else -> Brush.horizontalGradient(
            0f to Color(0xFF334155),
            0.50f to FreefallCyan,
            1f to Color(0xFF334155)
        )
    }

    val nebulaColor = when (hudState) {
        HudState.ACTING, HudState.THINKING -> FreefallEmerald
        HudState.CONFIRM -> FreefallAmber
        else -> FreefallCyanBright
    }

    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(36.dp)
    ) {
        // Read frameTick so Compose redraws on spring updates
        val unusedTick = frameTick
        if (unusedTick < 0L) return@Canvas

        val w = size.width
        val h = size.height
        val bedRadius = 13.dp.toPx()

        // Frosted obsidian bed
        drawRoundRect(
            color = Color(0xE0070B16),
            topLeft = Offset(0.5f, 1.dp.toPx()),
            size = Size(w - 1f, h - 2.dp.toPx()),
            cornerRadius = CornerRadius(bedRadius, bedRadius)
        )
        drawRoundRect(
            color = FreefallCyan.copy(alpha = if (active) 0.52f else if (isLive) 0.34f else 0.18f),
            topLeft = Offset(0.5f, 1.dp.toPx()),
            size = Size(w - 1f, h - 2.dp.toPx()),
            cornerRadius = CornerRadius(bedRadius, bedRadius),
            style = Stroke(width = 1.dp.toPx())
        )

        // Ambient vocal nebula glow
        drawRoundRect(
            brush = Brush.radialGradient(
                colors = listOf(
                    nebulaColor.copy(alpha = if (active) 0.27f else if (isLive) 0.18f else 0.08f),
                    Color.Transparent
                ),
                center = Offset(w / 2f, h / 2f),
                radius = (w * 0.46f).coerceAtLeast(1f)
            ),
            topLeft = Offset(1.dp.toPx(), 2.dp.toPx()),
            size = Size((w - 2.dp.toPx()).coerceAtLeast(1f), (h - 4.dp.toPx()).coerceAtLeast(1f)),
            cornerRadius = CornerRadius(bedRadius, bedRadius)
        )

        // 32 mirrored bars (reversed 16 + forward 16)
        val totalBars = nHalf * 2
        val padX = 9.dp.toPx()
        val usableW = (w - 2f * padX).coerceAtLeast(24f)
        val slotW = usableW / totalBars.toFloat()
        val barW = (slotW * 0.54f).coerceAtLeast(2.0f)
        val maxBh = h - 10.dp.toPx()

        for (idx in 0 until totalBars) {
            val halfIdx = if (idx < nHalf) (nHalf - 1 - idx) else (idx - nHalf)
            val valAmp = display[halfIdx]
            val peakAmp = peaks[halfIdx]

            val distCenter = abs(idx - (totalBars - 1) / 2f) / (totalBars / 2f)
            val envelope = 1f - 0.34f * distCenter.pow(1.55f)
            val bh = maxOf(3.dp.toPx(), valAmp * maxBh * envelope)
            val x = padX + idx * slotW + (slotW - barW) / 2f
            val y = (h - bh) / 2f

            drawRoundRect(
                brush = barBrush,
                topLeft = Offset(x, y),
                size = Size(barW, bh),
                cornerRadius = CornerRadius(barW / 2f, barW / 2f)
            )

            // Floating white gravity peak-hold shimmer dot (exact hud.py line 456)
            if (isLive) {
                val pkH = maxOf(3.dp.toPx(), peakAmp * maxBh * envelope)
                if (pkH > bh + 1.5.dp.toPx()) {
                    val pyTop = (h - pkH) / 2f - 1.2.dp.toPx()
                    drawCircle(
                        color = Color(0xB4F0FDFF),
                        radius = 1.15.dp.toPx(),
                        center = Offset(x + barW / 2f, pyTop)
                    )
                }
            }
        }
    }
}

/**
 * 1:1 Compose port of Freefall `hud.py` `ConfirmBanner` (`hud_confirm_guard.png`):
 * Deep crimson gradient `#450A1A -> #781826`, rose border `#FB7185`, `[GUARD]` label,
 * emerald `Approve` button (`#059669`), crimson `Cancel` button (`#BE123C`),
 * and live animated amber-to-rose (`#FBBF24 -> #FB7185`) countdown bar underneath.
 */
@Composable
fun FreefallConfirmGuardBanner(
    approval: PendingToolApproval,
    onApprove: () -> Unit,
    onDeny: () -> Unit,
    modifier: Modifier = Modifier
) {
    val badgeLabel = approval.riskCategory.bannerTag.ifBlank {
        if (approval.category == ToolCategory.DESTRUCTIVE_MUTATION) "DESTRUCTIVE GUARD" else "APPROVAL GUARD"
    }
    var progress by remember(approval.traceId) { mutableFloatStateOf(1f) }

    // Smooth breathing/countdown bar matching `hud.py` line 719
    LaunchedEffect(approval.traceId) {
        val t0 = System.nanoTime()
        while (true) {
            val elapsed = (System.nanoTime() - t0) / 1_000_000_000f
            progress = 0.55f + 0.45f * abs(sin(elapsed * 2.2f))
            delay(40L)
        }
    }

    Card(
        colors = CardDefaults.cardColors(containerColor = Color.Transparent),
        border = BorderStroke(1.2.dp, FreefallRose.copy(alpha = 0.85f)),
        shape = RoundedCornerShape(12.dp),
        modifier = modifier
            .fillMaxWidth()
            .testTag("confirm_guard_banner")
    ) {
        Column(
            modifier = Modifier
                .background(
                    Brush.horizontalGradient(listOf(Color(0xEE450A1A), Color(0xE4781826)))
                )
                .padding(horizontal = 12.dp, vertical = 9.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "[$badgeLabel]",
                        style = MaterialTheme.typography.labelSmall,
                        color = FreefallAmberBright,
                        fontWeight = FontWeight.Bold
                    )
                    val desc = approval.riskReason.ifBlank {
                        "${approval.toolName} ${approval.argumentsJson}"
                    }
                    Text(
                        text = desc,
                        style = MaterialTheme.typography.bodySmall.copy(fontSize = 12.sp),
                        color = Color(0xFFFFE4E6),
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 2
                    )
                }
                Spacer(Modifier.width(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = onApprove,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFF059669),
                            contentColor = Color.White
                        ),
                        border = BorderStroke(1.dp, Color(0xFF34D399)),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                        modifier = Modifier.testTag("guard_approve_button")
                    ) {
                        Text("Approve", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                    }
                    Button(
                        onClick = onDeny,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFFBE123C),
                            contentColor = Color.White
                        ),
                        border = BorderStroke(1.dp, FreefallRose),
                        shape = RoundedCornerShape(9.dp),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                        modifier = Modifier.testTag("guard_deny_button")
                    ) {
                        Text("Cancel", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                    }
                }
            }

            // Signature Freefall amber-to-rose animated progress bar (hud.py:181-190)
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(4.dp)
                    .clip(RoundedCornerShape(2.dp))
                    .background(Color(0xA00F172A))
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(progress.coerceIn(0.08f, 1f))
                        .height(4.dp)
                        .clip(RoundedCornerShape(2.dp))
                        .background(Brush.horizontalGradient(listOf(FreefallAmberBright, FreefallRose)))
                )
            }
        }
    }
}
