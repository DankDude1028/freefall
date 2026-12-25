package com.foldharness.app.overlay

import android.annotation.SuppressLint
import android.app.Service
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.GradientDrawable
import android.os.IBinder
import android.provider.Settings
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import com.foldharness.app.FoldHarnessApp
import com.foldharness.app.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.util.Locale
import kotlin.math.abs

/**
 * 1:1 Android floating-bar port of Freefall PC's `bar_dark.png` + `overlay_dark.png`:
 *  - One clean matte dark charcoal capsule (#17181A, #1AFFFFFF hairline) floating over ANY app
 *  - Exact Freefall falling double-chevron mark (state-colored: muted idle, #38BDF8 active, #E3A94B paused/confirm)
 *  - Inline "Ask Freefall" / "Change or add something" / "Listening" input with minimal 5-bar waveform
 *  - Circular white Send (↑) / Stop (■) button + Mic + Close (×)
 *  - Inline status/reply line with expandable Step History (✓ Opened Settings · 0.4s)
 *  - Inline amber Paused banner with [Continue] button
 *  - Inline consequence approval card with [Cancel] + primary white [Send]/[Delete]/[Pay]/[Allow] button
 */
class FreefallOverlayService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var windowManager: WindowManager
    private var auroraView: AuroraOverlayView? = null
    private var barRoot: LinearLayout? = null
    private var barParams: WindowManager.LayoutParams? = null

    private lateinit var markView: FreefallMarkView
    private lateinit var commandInput: EditText
    private lateinit var waveView: MiniWaveView
    private lateinit var micBtn: TextView
    private lateinit var actionBtn: TextView
    private lateinit var statusRow: LinearLayout
    private lateinit var statusText: TextView
    private lateinit var continueBtn: TextView
    private lateinit var chevronBtn: TextView
    private lateinit var stepsContainer: LinearLayout
    private lateinit var confirmContainer: LinearLayout
    private lateinit var confirmHeadline: TextView
    private lateinit var confirmActionText: TextView
    private lateinit var confirmAcceptBtn: TextView

    private var stepsExpanded = false
    private var isInputFocused = false
    private var lastHeaderTapMs = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        if (!Settings.canDrawOverlays(this)) {
            Log.w(TAG, "Overlay permission not granted; stopping FreefallOverlayService")
            stopSelf()
            return
        }

        windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
        attachOverlayLayer()
        attachFloatingBar()
        OverlayBus.setOverlayRunning(true)

        val app = application as? FoldHarnessApp
        scope.launch {
            OverlayBus.state.collectLatest { snap ->
                auroraView?.renderSnapshot(snap)
                updateBarUi(snap, app)
            }
        }
        if (app != null) {
            scope.launch {
                app.container.harness.stepHistory.collectLatest { steps ->
                    renderStepHistory(steps)
                }
            }
            scope.launch {
                app.container.harness.isPaused.collectLatest {
                    updateBarUi(OverlayBus.state.value, app)
                }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        return START_STICKY
    }

    override fun onDestroy() {
        OverlayBus.setOverlayRunning(false)
        scope.cancel()
        auroraView?.let { runCatching { windowManager.removeView(it) } }
        barRoot?.let { runCatching { windowManager.removeView(it) } }
        auroraView = null
        barRoot = null
        super.onDestroy()
    }

    private fun attachOverlayLayer() {
        val view = AuroraOverlayView(this)
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT
        )
        runCatching {
            windowManager.addView(view, params)
            auroraView = view
        }.onFailure {
            Log.e(TAG, "Failed to attach AuroraOverlayView", it)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun attachFloatingBar() {
        val app = application as? FoldHarnessApp
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dpInt(14f), dpInt(10f), dpInt(12f), dpInt(10f))
            elevation = dp(14f)
            background = GradientDrawable().apply {
                cornerRadius = dp(18f)
                setColor(COLOR_SURFACE)
                setStroke(dpInt(1f), COLOR_LINE)
            }
        }

        // Row 1: [Mark »] [Ask Freefall input] [5-bar wave] [Mic] [↑ / ■] [×]
        val topRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }

        markView = FreefallMarkView(this).apply {
            setPadding(dpInt(4f), dpInt(4f), dpInt(4f), dpInt(4f))
            setOnClickListener {
                val launch = Intent(this@FreefallOverlayService, MainActivity::class.java).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                }
                startActivity(launch)
            }
        }
        topRow.addView(markView, LinearLayout.LayoutParams(dpInt(26f), dpInt(26f)))

        commandInput = EditText(this).apply {
            hint = "Ask Freefall"
            setHintTextColor(COLOR_MUTED)
            setTextColor(COLOR_TEXT)
            textSize = 14f
            isSingleLine = true
            background = null
            imeOptions = EditorInfo.IME_ACTION_SEND
            setPadding(dpInt(10f), dpInt(4f), dpInt(6f), dpInt(4f))
            setOnTouchListener { _, event ->
                if (event.action == MotionEvent.ACTION_DOWN && !isInputFocused) {
                    setBarFocusable(true)
                }
                false
            }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
                override fun afterTextChanged(s: Editable?) {
                    updateActionButtonVisibility(OverlayBus.state.value)
                }
            })
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_SEND) {
                    submitCommand(app)
                    true
                } else false
            }
        }
        topRow.addView(commandInput, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        waveView = MiniWaveView(this).apply { visibility = View.GONE }
        topRow.addView(waveView, LinearLayout.LayoutParams(dpInt(26f), dpInt(18f)).apply { marginEnd = dpInt(6f) })

        micBtn = TextView(this).apply {
            text = "●"
            setTextColor(COLOR_MUTED)
            textSize = 14f
            gravity = Gravity.CENTER
            setPadding(dpInt(7f), dpInt(4f), dpInt(7f), dpInt(4f))
            contentDescription = "Voice input"
            setOnClickListener { app?.container?.toggleVoiceListening() }
        }
        topRow.addView(micBtn)

        actionBtn = TextView(this).apply {
            text = "↑"
            setTextColor(COLOR_SURFACE)
            textSize = 14f
            paint.isFakeBoldText = true
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(COLOR_TEXT)
            }
            visibility = View.GONE
            setOnClickListener {
                val running = app?.container?.harness?.isRunning?.value == true
                val hasText = !commandInput.text.isNullOrBlank()
                if (hasText) {
                    submitCommand(app)
                } else if (running) {
                    scope.launch {
                        app.container.voiceEngine.stopAll()
                        app.container.harness.stopRun()
                    }
                }
            }
        }
        topRow.addView(actionBtn, LinearLayout.LayoutParams(dpInt(28f), dpInt(28f)).apply { marginStart = dpInt(4f) })

        val closeBtn = TextView(this).apply {
            text = "×"
            setTextColor(COLOR_MUTED)
            textSize = 18f
            gravity = Gravity.CENTER
            setPadding(dpInt(8f), dpInt(2f), dpInt(4f), dpInt(2f))
            setOnClickListener {
                if (isInputFocused) {
                    setBarFocusable(false)
                } else {
                    stopSelf()
                }
            }
        }
        topRow.addView(closeBtn)

        root.addView(topRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        // Row 2: Inline status/reply/paused row + Continue button + Step History chevron
        statusRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            visibility = View.GONE
            setPadding(dpInt(4f), dpInt(8f), dpInt(2f), dpInt(2f))
        }
        statusText = TextView(this).apply {
            setTextColor(COLOR_SECONDARY)
            textSize = 13f
            maxLines = 3
            ellipsize = TextUtils.TruncateAt.END
        }
        statusRow.addView(statusText, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        continueBtn = TextView(this).apply {
            text = "Continue"
            setTextColor(COLOR_TEXT)
            textSize = 12.5f
            visibility = View.GONE
            setPadding(dpInt(12f), dpInt(5f), dpInt(12f), dpInt(5f))
            background = GradientDrawable().apply {
                cornerRadius = dp(8f)
                setColor(COLOR_RAISED)
                setStroke(dpInt(1f), COLOR_LINE)
            }
            setOnClickListener { app?.container?.harness?.resumeRun() }
        }
        statusRow.addView(continueBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { marginStart = dpInt(8f) })

        chevronBtn = TextView(this).apply {
            text = "⌄"
            setTextColor(COLOR_MUTED)
            textSize = 15f
            visibility = View.GONE
            setPadding(dpInt(8f), 0, dpInt(4f), 0)
            setOnClickListener {
                stepsExpanded = !stepsExpanded
                chevronBtn.text = if (stepsExpanded) "⌃" else "⌄"
                stepsContainer.visibility = if (stepsExpanded) View.VISIBLE else View.GONE
            }
        }
        statusRow.addView(chevronBtn)
        root.addView(statusRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        // Row 3: Expandable Step History (matches bar_dark.png: ✓ Opened Settings  0.4s)
        stepsContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setPadding(dpInt(4f), dpInt(6f), dpInt(4f), dpInt(2f))
        }
        root.addView(stepsContainer, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        // Row 4: Consequence-Based Inline Approval Gate (matches bar_dark.png)
        confirmContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setPadding(dpInt(4f), dpInt(10f), dpInt(4f), dpInt(2f))
        }
        confirmHeadline = TextView(this).apply {
            setTextColor(COLOR_TEXT)
            textSize = 13.5f
            paint.isFakeBoldText = true
            maxLines = 2
        }
        confirmActionText = TextView(this).apply {
            setTextColor(COLOR_SECONDARY)
            textSize = 12.5f
            maxLines = 2
            setPadding(0, dpInt(3f), 0, dpInt(10f))
        }
        val confirmFooter = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val waitingLabel = TextView(this).apply {
            text = "Freefall is waiting for you"
            setTextColor(COLOR_MUTED)
            textSize = 12f
        }
        confirmFooter.addView(waitingLabel, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

        val cancelBtn = TextView(this).apply {
            text = "Cancel"
            setTextColor(COLOR_TEXT)
            textSize = 13f
            setPadding(dpInt(14f), dpInt(6f), dpInt(14f), dpInt(6f))
            background = GradientDrawable().apply {
                cornerRadius = dp(8f)
                setColor(COLOR_RAISED)
                setStroke(dpInt(1f), COLOR_LINE)
            }
            setOnClickListener { app?.container?.harness?.resolveApproval(false) }
        }
        confirmFooter.addView(cancelBtn)

        confirmAcceptBtn = TextView(this).apply {
            text = "Allow"
            setTextColor(COLOR_SURFACE)
            textSize = 13f
            paint.isFakeBoldText = true
            setPadding(dpInt(16f), dpInt(6f), dpInt(16f), dpInt(6f))
            background = GradientDrawable().apply {
                cornerRadius = dp(8f)
                setColor(COLOR_TEXT)
            }
            setOnClickListener { app?.container?.harness?.resolveApproval(true) }
        }
        confirmFooter.addView(confirmAcceptBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { marginStart = dpInt(8f) })

        confirmContainer.addView(confirmHeadline)
        confirmContainer.addView(confirmActionText)
        confirmContainer.addView(confirmFooter)
        root.addView(confirmContainer, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        val savedPos = app?.container?.memory?.getHudPos()
        val barWidth = (resources.displayMetrics.widthPixels * 0.92f).toInt().coerceAtMost(dpInt(460f))
        val params = WindowManager.LayoutParams(
            barWidth,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL
            x = savedPos?.first ?: 0
            y = savedPos?.second ?: dpInt(48f)
        }

        // Drag the bar smoothly via the Freefall mark or top row; double-tap to re-center
        var startX = 0
        var startY = 0
        var touchX = 0f
        var touchY = 0f
        var dragged = false
        markView.setOnTouchListener { _, event ->
            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    startX = params.x; startY = params.y
                    touchX = event.rawX; touchY = event.rawY
                    dragged = false
                    false
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (event.rawX - touchX).toInt()
                    val dy = (touchY - event.rawY).toInt()
                    if (abs(dx) > 6 || abs(dy) > 6) {
                        dragged = true
                        params.x = startX + dx
                        params.y = (startY + dy).coerceAtLeast(dpInt(16f))
                        runCatching { windowManager.updateViewLayout(root, params) }
                        true
                    } else false
                }
                MotionEvent.ACTION_UP -> {
                    if (dragged) {
                        app?.container?.memory?.saveHudPos(params.x, params.y)
                        true
                    } else {
                        val now = System.currentTimeMillis()
                        if (now - lastHeaderTapMs < 320L) {
                            params.x = 0; params.y = dpInt(48f)
                            runCatching { windowManager.updateViewLayout(root, params) }
                            app?.container?.memory?.saveHudPos(0, dpInt(48f))
                        }
                        lastHeaderTapMs = now
                        false
                    }
                }
                else -> false
            }
        }

        runCatching {
            windowManager.addView(root, params)
            barRoot = root
            barParams = params
        }.onFailure {
            Log.e(TAG, "Failed to attach floating Freefall bar", it)
        }
    }

    private fun setBarFocusable(focusable: Boolean) {
        val params = barParams ?: return
        val root = barRoot ?: return
        isInputFocused = focusable
        params.flags = if (focusable) {
            params.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv()
        } else {
            params.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        }
        runCatching { windowManager.updateViewLayout(root, params) }
        if (focusable) commandInput.requestFocus() else commandInput.clearFocus()
    }

    private fun submitCommand(app: FoldHarnessApp?) {
        val text = commandInput.text?.toString()?.trim().orEmpty()
        if (text.isBlank()) return
        commandInput.setText("")
        setBarFocusable(false)
        scope.launch {
            app?.container?.launchOverlayPrompt(text)
        }
    }

    private fun updateActionButtonVisibility(snap: OverlaySnapshot) {
        val hasText = !commandInput.text.isNullOrBlank()
        val running = snap.hudState in setOf(HudState.THINKING, HudState.ACTING, HudState.PAUSED, HudState.CONFIRM)
        when {
            hasText -> {
                actionBtn.visibility = View.VISIBLE
                actionBtn.text = "↑"
            }
            running -> {
                actionBtn.visibility = View.VISIBLE
                actionBtn.text = "■"
            }
            else -> {
                actionBtn.visibility = View.GONE
            }
        }
    }

    private fun updateBarUi(snap: OverlaySnapshot, app: FoldHarnessApp?) {
        val markColor = when (snap.hudState) {
            HudState.IDLE -> COLOR_MUTED
            HudState.LISTENING, HudState.THINKING, HudState.ACTING -> COLOR_CYAN
            HudState.PAUSED, HudState.CONFIRM, HudState.OVERRIDE -> COLOR_AMBER
        }
        markView.setMarkColor(markColor)

        val isListening = snap.hudState == HudState.LISTENING
        val isPaused = snap.hudState == HudState.PAUSED || app?.container?.harness?.isPaused?.value == true
        val isRunning = snap.hudState in setOf(HudState.THINKING, HudState.ACTING, HudState.PAUSED, HudState.CONFIRM)
        val asking = app?.container?.harness?.askingQuestion?.value

        commandInput.hint = when {
            isListening -> "Listening"
            !asking.isNullOrBlank() -> "Your answer"
            isRunning -> "Change or add something"
            else -> "Ask Freefall"
        }

        waveView.visibility = if (isListening) View.VISIBLE else View.GONE
        if (isListening) waveView.updateEnergy(snap.voiceEnergy, snap.fftBands)
        micBtn.setTextColor(if (isListening) COLOR_CYAN else COLOR_MUTED)
        updateActionButtonVisibility(snap)

        val banner = snap.confirmBanner
        if (banner != null) {
            confirmContainer.visibility = View.VISIBLE
            confirmHeadline.text = banner.summary
            confirmActionText.text = banner.plainAction.ifBlank { banner.toolName }
            confirmAcceptBtn.text = banner.confirmVerb.ifBlank { "Allow" }
            statusRow.visibility = View.GONE
            return
        } else {
            confirmContainer.visibility = View.GONE
        }

        val detail = when {
            isListening && snap.partialTranscript.isNotBlank() -> snap.partialTranscript
            isPaused -> app?.container?.harness?.pauseReason?.value?.ifBlank { "Paused while you use the screen" }
                ?: "Paused while you use the screen"
            snap.statusDetail.isNotBlank() && snap.statusDetail != "Ask Freefall" -> snap.statusDetail
            else -> ""
        }
        val hasSteps = (app?.container?.harness?.stepHistory?.value?.isNotEmpty() == true)
        if (detail.isNotBlank() || hasSteps) {
            statusRow.visibility = View.VISIBLE
            statusText.text = detail.ifBlank { "Done" }
            statusText.setTextColor(if (isPaused) COLOR_AMBER else if (isListening) COLOR_TEXT else COLOR_SECONDARY)
            continueBtn.visibility = if (isPaused) View.VISIBLE else View.GONE
            chevronBtn.visibility = if (hasSteps && !isListening) View.VISIBLE else View.GONE
        } else {
            statusRow.visibility = View.GONE
        }
    }

    private fun renderStepHistory(steps: List<com.foldharness.app.harness.StepHistoryItem>) {
        if (!::stepsContainer.isInitialized) return
        stepsContainer.removeAllViews()
        for (item in steps.takeLast(6)) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dpInt(3f), 0, dpInt(3f))
            }
            val check = TextView(this).apply {
                text = if (item.ok) "✓" else "!"
                setTextColor(if (item.ok) COLOR_MUTED else COLOR_AMBER)
                textSize = 12f
                setPadding(0, 0, dpInt(8f), 0)
            }
            val label = TextView(this).apply {
                text = item.label
                setTextColor(COLOR_SECONDARY)
                textSize = 12.5f
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            val time = TextView(this).apply {
                text = String.format(Locale.US, "%.1fs", item.elapsedSec)
                setTextColor(COLOR_MUTED)
                textSize = 12f
                setPadding(dpInt(8f), 0, 0, 0)
            }
            row.addView(check)
            row.addView(label, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            row.addView(time)
            stepsContainer.addView(row)
        }
        chevronBtn.visibility = if (steps.isNotEmpty()) View.VISIBLE else View.GONE
    }

    private fun dp(v: Float): Float = v * resources.displayMetrics.density
    private fun dpInt(v: Float): Int = (v * resources.displayMetrics.density).toInt()

    /** Exact Freefall two falling chevrons vector mark (`theme.py:_mark`). */
    private class FreefallMarkView(context: Context) : View(context) {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = COLOR_MUTED
        }
        fun setMarkColor(color: Int) {
            paint.color = color
            invalidate()
        }
        override fun onDraw(canvas: Canvas) {
            val size = minOf(width - paddingLeft - paddingRight, height - paddingTop - paddingBottom).toFloat()
            if (size <= 0f) return
            val s = size / 16f
            canvas.save()
            canvas.translate(paddingLeft.toFloat(), paddingTop.toFloat())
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
                canvas.drawPath(path, paint)
            }
            canvas.restore()
        }
    }

    /** Clean minimal 5-bar sky-blue waveform matching `bar_dark.png` Listening state. */
    private class MiniWaveView(context: Context) : View(context) {
        private var levels = floatArrayOf(0.35f, 0.7f, 1f, 0.7f, 0.35f)
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = COLOR_CYAN
        }
        fun updateEnergy(energy: Float, bands: List<Float>) {
            val e = energy.coerceIn(0.15f, 1f)
            for (i in 0 until 5) {
                val b = bands.getOrNull(i * 6)?.coerceIn(0.15f, 1f) ?: e
                val env = if (i == 2) 1f else if (i == 1 || i == 3) 0.75f else 0.45f
                levels[i] = ((b * 0.65f + e * 0.35f) * env).coerceIn(0.2f, 1f)
            }
            invalidate()
        }
        override fun onDraw(canvas: Canvas) {
            val w = width.toFloat()
            val h = height.toFloat()
            val barW = w / 9f
            for (i in 0 until 5) {
                val bh = (levels[i] * h).coerceAtLeast(barW)
                val x = i * (barW * 2f)
                val y = (h - bh) / 2f
                canvas.drawRoundRect(RectF(x, y, x + barW, y + bh), barW / 2f, barW / 2f, paint)
            }
        }
    }

    companion object {
        private const val TAG = "FreefallOverlay"
        private const val ACTION_STOP = "com.foldharness.app.overlay.STOP"

        private val COLOR_SURFACE = Color.parseColor("#17181A")
        private val COLOR_RAISED = Color.parseColor("#232427")
        private val COLOR_LINE = 0x1AFFFFFF
        private val COLOR_TEXT = Color.parseColor("#ECEDED")
        private val COLOR_SECONDARY = Color.parseColor("#A4A6AA")
        private val COLOR_MUTED = Color.parseColor("#8B8D92")

        fun start(context: Context) {
            if (!Settings.canDrawOverlays(context)) return
            context.startService(Intent(context, FreefallOverlayService::class.java))
        }

        fun stop(context: Context) {
            context.startService(
                Intent(context, FreefallOverlayService::class.java).apply {
                    action = ACTION_STOP
                }
            )
        }
    }
}
