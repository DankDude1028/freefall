package com.foldharness.app.overlay

import android.graphics.Color
import com.foldharness.app.accessibility.UiRect
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.util.UUID

enum class HudState(val label: String) {
    IDLE("READY"),
    LISTENING("LISTENING"),
    THINKING("THINKING"),
    ACTING("ACTING"),
    PAUSED("PAUSED"),
    CONFIRM("WAITING FOR YOU"),
    OVERRIDE("PAUSED")
}

data class ReticleEffect(
    val id: String = UUID.randomUUID().toString(),
    val x: Float,
    val y: Float,
    val color: Int = COLOR_CYAN,
    val createdMs: Long = System.currentTimeMillis(),
    val durationMs: Long = 850L
)

data class HighlightEffect(
    val id: String = UUID.randomUUID().toString(),
    val bounds: UiRect,
    val label: String,
    val color: Int = COLOR_CYAN,
    val createdMs: Long = System.currentTimeMillis(),
    val durationMs: Long = 1850L
)

data class TrailEffect(
    val id: String = UUID.randomUUID().toString(),
    val x1: Float,
    val y1: Float,
    val x2: Float,
    val y2: Float,
    val color: Int = COLOR_CYAN,
    val createdMs: Long = System.currentTimeMillis(),
    val durationMs: Long = 750L
)

data class AnnotationEffect(
    val id: String = UUID.randomUUID().toString(),
    val shape: String, // "box", "circle", "arrow"
    val bounds: UiRect,
    val text: String,
    val color: Int = COLOR_CYAN,
    val createdMs: Long = System.currentTimeMillis(),
    val durationMs: Long = 12_000L
)

data class SubtitleToast(
    val text: String,
    val accentColor: Int = COLOR_CYAN,
    val createdMs: Long = System.currentTimeMillis(),
    val durationMs: Long = 4200L,
    val tag: String = "FREEFALL"
)

data class ConfirmBannerState(
    val tag: String,
    val toolName: String,
    val summary: String,
    val targetRect: UiRect? = null,
    val plainAction: String = "",
    val confirmVerb: String = "Allow"
)

data class OverlaySnapshot(
    val hudState: HudState = HudState.IDLE,
    val isOverlayServiceRunning: Boolean = false,
    val voiceEnergy: Float = 0f,
    val fftBands: List<Float> = List(32) { 0f },
    val partialTranscript: String = "",
    val lastTranscriptMs: Long = 0L,
    val subtitle: SubtitleToast? = null,
    val statusDetail: String = "Ask Freefall",
    val reticles: List<ReticleEffect> = emptyList(),
    val highlights: List<HighlightEffect> = emptyList(),
    val trails: List<TrailEffect> = emptyList(),
    val annotations: List<AnnotationEffect> = emptyList(),
    val confirmBanner: ConfirmBannerState? = null,
    val lastCursorX: Float = -1f,
    val lastCursorY: Float = -1f
)

const val COLOR_CYAN: Int = 0xFF38BDF8.toInt()
const val COLOR_INDIGO: Int = 0xFF818CF8.toInt()
const val COLOR_TEAL: Int = 0xFF2DD4BF.toInt()
const val COLOR_EMERALD: Int = 0xFF38BDF8.toInt()
const val COLOR_AMBER: Int = 0xFFE3A94B.toInt()
const val COLOR_CRIMSON: Int = 0xFFEF6A6E.toInt()

/**
 * Shared reactive state bus synchronizing the 1:1 Freefall SkyDive+ Aurora Overlay,
 * floating CommandHUD, in-app CommandHUD, AccessibilityService gestures, and safety confirmations.
 */
object OverlayBus {
    private val _state = MutableStateFlow(OverlaySnapshot())
    val state: StateFlow<OverlaySnapshot> = _state.asStateFlow()

    fun setOverlayRunning(running: Boolean) {
        _state.update { it.copy(isOverlayServiceRunning = running) }
    }

    fun setHudState(hudState: HudState, detail: String? = null) {
        _state.update {
            it.copy(
                hudState = hudState,
                statusDetail = detail ?: it.statusDetail
            )
        }
    }

    fun updateAudioSpectrum(energy: Float, bands: FloatArray) {
        val clamped = energy.coerceIn(0f, 1f)
        val bandList = bands.map { it.coerceIn(0f, 1f) }
        _state.update { it.copy(voiceEnergy = clamped, fftBands = bandList) }
    }

    fun clearAudioSpectrum() {
        _state.update { it.copy(voiceEnergy = 0f, fftBands = List(32) { 0f }) }
    }

    fun setPartialTranscript(text: String, latencyMs: Long = 0L) {
        _state.update { it.copy(partialTranscript = text, lastTranscriptMs = latencyMs) }
    }

    fun showSubtitle(
        text: String,
        accentColor: Int = COLOR_CYAN,
        durationMs: Long = 3800L,
        tag: String = "FREEFALL"
    ) {
        if (text.isBlank()) return
        _state.update {
            it.copy(
                subtitle = SubtitleToast(
                    text = text.trim().take(140),
                    accentColor = accentColor,
                    durationMs = durationMs,
                    tag = tag.uppercase().take(12)
                )
            )
        }
    }

    fun pulseTap(x: Float, y: Float, label: String = "", bounds: UiRect? = null, color: Int = COLOR_CYAN) {
        val now = System.currentTimeMillis()
        _state.update { cur ->
            val newTrails = if (cur.lastCursorX >= 0f && cur.lastCursorY >= 0f) {
                (cur.trails.filter { now - it.createdMs < it.durationMs } +
                    TrailEffect(x1 = cur.lastCursorX, y1 = cur.lastCursorY, x2 = x, y2 = y, color = color, createdMs = now))
                    .takeLast(4)
            } else {
                cur.trails.filter { now - it.createdMs < it.durationMs }
            }
            val newReticles = (cur.reticles.filter { now - it.createdMs < it.durationMs } +
                ReticleEffect(x = x, y = y, color = color, createdMs = now)).takeLast(6)
            val newHighlights = if (bounds != null) {
                (cur.highlights.filter { now - it.createdMs < it.durationMs } +
                    HighlightEffect(bounds = bounds, label = label, color = COLOR_EMERALD, createdMs = now))
                    .takeLast(4)
            } else {
                cur.highlights.filter { now - it.createdMs < it.durationMs }
            }
            cur.copy(
                reticles = newReticles,
                highlights = newHighlights,
                trails = newTrails,
                lastCursorX = x,
                lastCursorY = y
            )
        }
    }

    fun pulseDrag(x1: Float, y1: Float, x2: Float, y2: Float, color: Int = COLOR_TEAL) {
        val now = System.currentTimeMillis()
        _state.update { cur ->
            val trails = (cur.trails.filter { now - it.createdMs < it.durationMs } +
                TrailEffect(x1 = x1, y1 = y1, x2 = x2, y2 = y2, color = color, createdMs = now, durationMs = 900L))
                .takeLast(4)
            val reticles = (cur.reticles.filter { now - it.createdMs < it.durationMs } +
                ReticleEffect(x = x2, y = y2, color = color, createdMs = now)).takeLast(6)
            cur.copy(trails = trails, reticles = reticles, lastCursorX = x2, lastCursorY = y2)
        }
    }

    fun addAnnotation(shape: String, bounds: UiRect, text: String, colorHex: String? = null) {
        val parsedColor = colorHex?.let {
            runCatching { Color.parseColor(it) }.getOrNull()
        } ?: COLOR_CYAN
        val now = System.currentTimeMillis()
        _state.update { cur ->
            val active = cur.annotations.filter { now - it.createdMs < it.durationMs }
            cur.copy(
                annotations = (active + AnnotationEffect(
                    shape = shape.lowercase(),
                    bounds = bounds,
                    text = text,
                    color = parsedColor,
                    createdMs = now
                )).takeLast(6)
            )
        }
    }

    fun clearAnnotations() {
        _state.update { it.copy(annotations = emptyList(), highlights = emptyList()) }
    }

    fun setConfirmBanner(banner: ConfirmBannerState?) {
        _state.update { cur ->
            val nextHighlights = if (banner?.targetRect != null) {
                cur.highlights + HighlightEffect(
                    bounds = banner.targetRect,
                    label = "Waiting for you",
                    color = COLOR_AMBER,
                    durationMs = 15_000L
                )
            } else cur.highlights
            cur.copy(
                confirmBanner = banner,
                hudState = if (banner != null) HudState.CONFIRM else if (cur.hudState == HudState.CONFIRM) HudState.IDLE else cur.hudState,
                highlights = nextHighlights
            )
        }
    }

    fun flashOverride(message: String = "Paused while you use the screen") {
        _state.update {
            it.copy(
                hudState = HudState.PAUSED,
                confirmBanner = null,
                statusDetail = message,
                subtitle = SubtitleToast(
                    text = message,
                    accentColor = COLOR_AMBER,
                    durationMs = 3600L
                )
            )
        }
    }

    fun pruneExpired(nowMs: Long = System.currentTimeMillis()) {
        _state.update { cur ->
            val sub = cur.subtitle?.takeIf { nowMs - it.createdMs < it.durationMs }
            cur.copy(
                subtitle = sub,
                reticles = cur.reticles.filter { nowMs - it.createdMs < it.durationMs },
                highlights = cur.highlights.filter { nowMs - it.createdMs < it.durationMs },
                trails = cur.trails.filter { nowMs - it.createdMs < it.durationMs },
                annotations = cur.annotations.filter { nowMs - it.createdMs < it.durationMs }
            )
        }
    }
}
