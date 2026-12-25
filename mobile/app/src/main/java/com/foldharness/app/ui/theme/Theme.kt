package com.foldharness.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

// Exact 1:1 Freefall PC visual tokens (from src/freefall/ui/theme.py DARK palette)
val FreefallBg = Color(0xFF0E0F11)
val FreefallSurface = Color(0xFF17181A)
val FreefallRaised = Color(0xFF232427)
val FreefallHover = Color(0xFF2C2D31)
val FreefallLine = Color(0x1AFFFFFF)
val FreefallText = Color(0xFFECEDED)
val FreefallSecondary = Color(0xFFA4A6AA)
val FreefallMuted = Color(0xFF8B8D92)
val FreefallAccent = Color(0xFF38BDF8)
val FreefallAccentInk = Color(0xFF06202D)
val FreefallStrong = Color(0xFFECEDED)
val FreefallStrongInk = Color(0xFF17181A)
val FreefallWarn = Color(0xFFE3A94B)
val FreefallDanger = Color(0xFFEF6A6E)

// Compatibility aliases so existing Telemetry / Workspace / Trace panes inherit the unified Freefall theme
val ObsidianBg = FreefallBg
val SlateSurface = FreefallSurface
val SlateSurfaceElevated = FreefallRaised
val SlateSurfaceHighest = FreefallHover
val SlateBorder = Color(0xFF2D2F34)
val TerminalBg = Color(0xFF121316)

val NpuEmerald = FreefallAccent
val NpuEmeraldDim = Color(0xFF0E2938)
val ToolCobalt = FreefallAccent
val ToolCobaltDim = Color(0xFF0E2938)
val ApprovalAmber = FreefallWarn
val DestructiveCrimson = FreefallDanger
val TextPrimary = FreefallText
val TextMuted = FreefallSecondary

private val FoldHarnessDarkScheme = darkColorScheme(
    primary = FreefallAccent,
    onPrimary = FreefallAccentInk,
    primaryContainer = Color(0xFF163242),
    onPrimaryContainer = Color(0xFFD6F2FF),
    secondary = FreefallStrong,
    onSecondary = FreefallStrongInk,
    secondaryContainer = FreefallRaised,
    onSecondaryContainer = FreefallText,
    tertiary = FreefallWarn,
    onTertiary = Color(0xFF2B1C00),
    background = FreefallBg,
    onBackground = FreefallText,
    surface = FreefallSurface,
    onSurface = FreefallText,
    surfaceVariant = FreefallRaised,
    onSurfaceVariant = FreefallSecondary,
    outline = SlateBorder,
    error = FreefallDanger,
    onError = Color(0xFF2D040A)
)

private val FoldHarnessTypography = Typography(
    titleLarge = TextStyle(fontWeight = FontWeight.SemiBold, fontSize = 20.sp, letterSpacing = (-0.3).sp),
    titleMedium = TextStyle(fontWeight = FontWeight.Medium, fontSize = 15.5.sp, letterSpacing = (-0.15).sp),
    titleSmall = TextStyle(fontWeight = FontWeight.Medium, fontSize = 14.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp),
    bodySmall = TextStyle(fontSize = 13.sp, lineHeight = 18.sp),
    labelLarge = TextStyle(fontWeight = FontWeight.Medium, fontSize = 13.5.sp),
    labelMedium = TextStyle(fontWeight = FontWeight.Medium, fontSize = 12.sp),
    labelSmall = TextStyle(fontWeight = FontWeight.Medium, fontSize = 11.sp, letterSpacing = 0.1.sp)
)

@Composable
fun FoldHarnessTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = FoldHarnessDarkScheme,
        typography = FoldHarnessTypography,
        content = content
    )
}
