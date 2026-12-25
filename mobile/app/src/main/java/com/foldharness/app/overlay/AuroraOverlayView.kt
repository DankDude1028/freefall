package com.foldharness.app.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.View
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin

/**
 * 1:1 Android port of Freefall PC's `docs/ui_previews/overlay_dark.png`:
 *  - Clean rounded sky-blue (#38BDF8) control highlight + sky-blue pill label + crisp Freefall pointer
 *  - Clean warm-amber (#E3A94B) waiting highlight + dark matte "Waiting for you" pill
 *  - Guide Mode persistent sky-blue oval/circle, rounded box, and straight arrow with dark tooltip pills
 *  - Subtle screen perimeter accent only while actively running (zero idle repaints / battery drain)
 */
class AuroraOverlayView(context: Context) : View(context) {

    private var snapshot: OverlaySnapshot = OverlaySnapshot()

    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.FILL
    }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFECEDED.toInt()
        textSize = dp(13f)
    }

    fun renderSnapshot(next: OverlaySnapshot) {
        snapshot = next
        if (shouldAnimate(next, System.currentTimeMillis())) {
            postInvalidateOnAnimation()
        } else {
            invalidate()
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val now = System.currentTimeMillis()
        val snap = snapshot

        // 1. Subtle 2dp screen-edge indicator only while acting/listening/confirming/paused
        if (snap.hudState != HudState.IDLE) {
            val edgeColor = when (snap.hudState) {
                HudState.CONFIRM, HudState.PAUSED, HudState.OVERRIDE -> COLOR_AMBER
                else -> COLOR_CYAN
            }
            strokePaint.color = withAlpha(edgeColor, 130)
            strokePaint.strokeWidth = dp(2.2f)
            val inset = dp(1.5f)
            canvas.drawRoundRect(inset, inset, w - inset, h - inset, dp(22f), dp(22f), strokePaint)
        }

        // 2. Clean target highlights matching overlay_dark.png (rounded box + solid accent or matte dark pill)
        snap.highlights.forEach { hl ->
            val p = ((now - hl.createdMs).toFloat() / hl.durationMs).coerceIn(0f, 1f)
            if (p < 1f) drawControlHighlight(canvas, hl, p)
        }

        // 3. Minimal expanding sky-blue tap ripple + crisp Freefall pointer arrow
        snap.reticles.forEach { ret ->
            val p = ((now - ret.createdMs).toFloat() / ret.durationMs).coerceIn(0f, 1f)
            if (p < 1f) drawTapPointer(canvas, ret, p)
        }

        // 4. Guide Mode annotations matching overlay_dark.png (circle/oval, arrow, box + dark matte tooltip)
        snap.annotations.forEach { ann ->
            val p = ((now - ann.createdMs).toFloat() / ann.durationMs).coerceIn(0f, 1f)
            if (p < 1f) drawGuideAnnotation(canvas, ann, p)
        }

        if (shouldAnimate(snap, now)) {
            postInvalidateOnAnimation()
        }
    }

    private fun drawControlHighlight(canvas: Canvas, hl: HighlightEffect, p: Float) {
        val fadeIn = min(1f, p / 0.10f)
        val fadeOut = if (p > 0.80f) ((1f - p) / 0.20f).coerceIn(0f, 1f) else 1f
        val alphaFactor = fadeIn * fadeOut

        val pad = dp(4f)
        val rect = RectF(
            hl.bounds.left - pad,
            hl.bounds.top - pad,
            hl.bounds.right + pad,
            hl.bounds.bottom + pad
        )
        val r = dp(10f)

        // Subtle tinted fill + clean 2.2dp rounded outline (matches overlay_dark.png)
        fillPaint.color = withAlpha(hl.color, (22 * alphaFactor).toInt())
        canvas.drawRoundRect(rect, r, r, fillPaint)

        strokePaint.color = withAlpha(hl.color, (245 * alphaFactor).toInt())
        strokePaint.strokeWidth = dp(2.2f)
        canvas.drawRoundRect(rect, r, r, strokePaint)

        // Draw Freefall pointer cursor on active blue highlights (matches overlay_dark.png)
        val isWaiting = hl.color == COLOR_AMBER
        if (!isWaiting) {
            drawCursorArrow(canvas, rect.centerX(), rect.centerY(), alphaFactor)
        }

        // Crisp pill label directly below the control (solid sky-blue with dark ink for active, matte dark for "Waiting for you")
        if (hl.label.isNotBlank()) {
            val tag = hl.label.take(40)
            textPaint.textSize = dp(12.5f)
            textPaint.isFakeBoldText = !isWaiting
            val tw = textPaint.measureText(tag)
            val padH = dp(12f)
            val pillH = dp(28f)
            val pillLeft = (if (isWaiting) rect.left else rect.centerX() + dp(10f))
                .coerceIn(dp(8f), max(dp(8f), width - tw - padH * 2 - dp(8f)))
            val pillTop = (rect.bottom + dp(8f)).coerceAtMost(height - pillH - dp(12f))
            val pill = RectF(pillLeft, pillTop, pillLeft + tw + padH * 2, pillTop + pillH)

            if (isWaiting) {
                fillPaint.color = withAlpha(0xFF17181A.toInt(), (242 * alphaFactor).toInt())
                canvas.drawRoundRect(pill, dp(9f), dp(9f), fillPaint)
                strokePaint.color = withAlpha(0xFFFFFFFF.toInt(), (36 * alphaFactor).toInt())
                strokePaint.strokeWidth = dp(1f)
                canvas.drawRoundRect(pill, dp(9f), dp(9f), strokePaint)
                textPaint.color = withAlpha(0xFFECEDED.toInt(), (255 * alphaFactor).toInt())
            } else {
                fillPaint.color = withAlpha(COLOR_CYAN, (250 * alphaFactor).toInt())
                canvas.drawRoundRect(pill, dp(9f), dp(9f), fillPaint)
                textPaint.color = withAlpha(0xFF06202D.toInt(), (255 * alphaFactor).toInt())
            }
            canvas.drawText(tag, pill.left + padH, pill.centerY() + dp(4.5f), textPaint)
        }
    }

    private fun drawTapPointer(canvas: Canvas, ret: ReticleEffect, p: Float) {
        val alpha = ((1f - p).pow(1.2f) * 235f).toInt().coerceIn(0, 255)
        val radius = dp(10f) + dp(20f) * p
        strokePaint.color = withAlpha(ret.color, alpha)
        strokePaint.strokeWidth = dp(2.2f)
        canvas.drawCircle(ret.x, ret.y, radius, strokePaint)
        drawCursorArrow(canvas, ret.x, ret.y, 1f - p * 0.6f)
    }

    private fun drawCursorArrow(canvas: Canvas, x: Float, y: Float, alphaFactor: Float) {
        val s = dp(1f)
        val path = Path().apply {
            moveTo(x, y)
            lineTo(x, y + 18f * s)
            lineTo(x + 5f * s, y + 13.5f * s)
            lineTo(x + 12f * s, y + 13.5f * s)
            close()
        }
        fillPaint.color = withAlpha(Color.WHITE, (250 * alphaFactor).toInt())
        canvas.drawPath(path, fillPaint)
        strokePaint.color = withAlpha(COLOR_CYAN, (255 * alphaFactor).toInt())
        strokePaint.strokeWidth = dp(2f)
        canvas.drawPath(path, strokePaint)
    }

    private fun drawGuideAnnotation(canvas: Canvas, ann: AnnotationEffect, p: Float) {
        val fadeOut = if (p > 0.88f) ((1f - p) / 0.12f).coerceIn(0f, 1f) else 1f
        val alpha = (248 * fadeOut).toInt().coerceIn(0, 255)
        val pad = dp(6f)
        val rect = RectF(
            ann.bounds.left - pad,
            ann.bounds.top - pad,
            ann.bounds.right + pad,
            ann.bounds.bottom + pad
        )
        strokePaint.color = withAlpha(ann.color, alpha)
        strokePaint.strokeWidth = dp(2.5f)

        when (ann.shape) {
            "circle" -> {
                val oval = RectF(
                    rect.left - dp(6f),
                    rect.top - dp(4f),
                    rect.right + dp(6f),
                    rect.bottom + dp(4f)
                )
                canvas.drawOval(oval, strokePaint)
            }
            "arrow" -> {
                canvas.drawLine(rect.left, rect.bottom, rect.right, rect.top, strokePaint)
                val angle = atan2((rect.top - rect.bottom).toDouble(), (rect.right - rect.left).toDouble())
                val headLen = dp(12f)
                canvas.drawLine(
                    rect.right, rect.top,
                    rect.right - headLen * cos(angle - 0.55).toFloat(),
                    rect.top - headLen * sin(angle - 0.55).toFloat(),
                    strokePaint
                )
                canvas.drawLine(
                    rect.right, rect.top,
                    rect.right - headLen * cos(angle + 0.55).toFloat(),
                    rect.top - headLen * sin(angle + 0.55).toFloat(),
                    strokePaint
                )
            }
            else -> {
                fillPaint.color = withAlpha(ann.color, (20 * fadeOut).toInt())
                canvas.drawRoundRect(rect, dp(10f), dp(10f), fillPaint)
                canvas.drawRoundRect(rect, dp(10f), dp(10f), strokePaint)
            }
        }

        // Clean matte dark tooltip pill directly below annotation (matches overlay_dark.png)
        if (ann.text.isNotBlank()) {
            val label = ann.text.take(48)
            textPaint.textSize = dp(13f)
            textPaint.isFakeBoldText = false
            val tw = textPaint.measureText(label)
            val padH = dp(14f)
            val pillH = dp(32f)
            val pillLeft = (rect.centerX() - (tw + padH * 2) / 2f)
                .coerceIn(dp(10f), max(dp(10f), width - tw - padH * 2 - dp(10f)))
            val pillTop = (rect.bottom + dp(10f)).coerceAtMost(height - pillH - dp(12f))
            val pill = RectF(pillLeft, pillTop, pillLeft + tw + padH * 2, pillTop + pillH)

            fillPaint.color = withAlpha(0xFF17181A.toInt(), (242 * fadeOut).toInt())
            canvas.drawRoundRect(pill, dp(10f), dp(10f), fillPaint)
            strokePaint.color = withAlpha(0xFFFFFFFF.toInt(), (36 * fadeOut).toInt())
            strokePaint.strokeWidth = dp(1f)
            canvas.drawRoundRect(pill, dp(10f), dp(10f), strokePaint)

            textPaint.color = withAlpha(0xFFECEDED.toInt(), alpha)
            canvas.drawText(label, pill.left + padH, pill.centerY() + dp(4.5f), textPaint)
        }
    }

    private fun shouldAnimate(snap: OverlaySnapshot, now: Long): Boolean {
        if (snap.hudState != HudState.IDLE) return true
        if (snap.reticles.any { now - it.createdMs < it.durationMs }) return true
        if (snap.highlights.any { now - it.createdMs < it.durationMs }) return true
        if (snap.annotations.any { now - it.createdMs < it.durationMs }) return true
        return false
    }

    private fun withAlpha(color: Int, alpha: Int): Int =
        Color.argb(alpha.coerceIn(0, 255), Color.red(color), Color.green(color), Color.blue(color))

    private fun dp(value: Float): Float = value * resources.displayMetrics.density
}
