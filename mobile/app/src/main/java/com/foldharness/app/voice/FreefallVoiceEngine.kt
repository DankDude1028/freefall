package com.foldharness.app.voice

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.util.Log
import androidx.core.content.ContextCompat
import com.foldharness.app.overlay.COLOR_AMBER
import com.foldharness.app.overlay.COLOR_CYAN
import com.foldharness.app.overlay.COLOR_EMERALD
import com.foldharness.app.overlay.HudState
import com.foldharness.app.overlay.OverlayBus
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

enum class VoiceInputMode(val label: String) {
    PTT("PTT"),
    HANDS_FREE("LIVE")
}

data class VoiceUiState(
    val isListening: Boolean = false,
    val isSpeaking: Boolean = false,
    val ttsEnabled: Boolean = true,
    val voiceMode: VoiceInputMode = VoiceInputMode.PTT,
    val partialTranscript: String = "",
    val lastFinalTranscript: String = "",
    val lastSttLatencyMs: Long = 0L,
    val lastError: String? = null
)

/**
 * 1:1 Android counterpart to Freefall's VoicePipeline + LocalTTS:
 * - On-device SpeechRecognizer (`EXTRA_PREFER_OFFLINE = true`, streaming partials)
 * - Supports both `PTT` (tap to speak) and `LIVE` (Hands-Free continuous re-arming)
 * - 32-band symmetric spectrum envelope driven by live microphone RMS dB
 * - Local Android TextToSpeech with instant barge-in mute
 */
class FreefallVoiceEngine(
    private val context: Context,
    private val onTranscriptReady: (String, Long) -> Unit
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var textToSpeech: TextToSpeech? = null
    private var ttsReady = false
    private var speechStartedAtMs = 0L

    private val _state = MutableStateFlow(VoiceUiState())
    val state: StateFlow<VoiceUiState> = _state.asStateFlow()

    private val smoothedBands = FloatArray(BAND_COUNT)
    private var phaseCounter = 0f

    init {
        mainHandler.post { initTts() }
    }

    private fun initTts() {
        runCatching {
            textToSpeech = TextToSpeech(context.applicationContext) { status ->
                if (status == TextToSpeech.SUCCESS) {
                    textToSpeech?.language = Locale.US
                    textToSpeech?.setSpeechRate(1.08f)
                    ttsReady = true
                }
            }
        }.onFailure { err ->
            Log.w(TAG, "TTS init skipped: ${err.message}")
        }
    }

    fun hasRecordAudioPermission(): Boolean {
        return ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
    }

    fun setTtsEnabled(enabled: Boolean) {
        _state.value = _state.value.copy(ttsEnabled = enabled)
        if (!enabled) stopSpeaking()
    }

    fun toggleVoiceMode(): VoiceInputMode {
        val next = if (_state.value.voiceMode == VoiceInputMode.PTT) {
            VoiceInputMode.HANDS_FREE
        } else {
            VoiceInputMode.PTT
        }
        _state.value = _state.value.copy(voiceMode = next)
        if (next == VoiceInputMode.HANDS_FREE) {
            startListening()
        } else if (_state.value.isListening) {
            stopListening()
        }
        return next
    }

    fun speak(message: String) {
        val cleaned = message.trim()
        if (cleaned.isEmpty() || !_state.value.ttsEnabled || !ttsReady) return
        mainHandler.post {
            runCatching {
                _state.value = _state.value.copy(isSpeaking = true)
                textToSpeech?.speak(cleaned.take(360), TextToSpeech.QUEUE_FLUSH, null, "ff_utt")
            }
        }
    }

    fun stopSpeaking() {
        mainHandler.post {
            runCatching { textToSpeech?.stop() }
            if (_state.value.isSpeaking) {
                _state.value = _state.value.copy(isSpeaking = false)
            }
        }
    }

    fun toggleListening(): Boolean {
        return if (_state.value.isListening) {
            stopListening()
            false
        } else {
            startListening()
        }
    }

    fun startListening(): Boolean {
        if (!hasRecordAudioPermission()) {
            _state.value = _state.value.copy(lastError = "Microphone permission required")
            OverlayBus.showSubtitle("Grant Microphone permission for Voice", COLOR_AMBER, tag = "WARN")
            return false
        }

        // Barge-in: immediately interrupt any spoken TTS reply
        stopSpeaking()

        mainHandler.post {
            if (!SpeechRecognizer.isRecognitionAvailable(context)) {
                _state.value = _state.value.copy(lastError = "Speech recognition unavailable")
                OverlayBus.showSubtitle("Speech recognition unavailable", COLOR_AMBER, tag = "WARN")
                return@post
            }

            runCatching {
                recognizer?.destroy()
                val sr = SpeechRecognizer.createSpeechRecognizer(context.applicationContext)
                sr.setRecognitionListener(listener)
                recognizer = sr

                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                    putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                }

                speechStartedAtMs = System.currentTimeMillis()
                _state.value = _state.value.copy(
                    isListening = true,
                    partialTranscript = "",
                    lastError = null
                )
                OverlayBus.setHudState(HudState.LISTENING, "Listening… speak naturally")
                OverlayBus.setPartialTranscript("")
                sr.startListening(intent)
            }.onFailure { err ->
                Log.e(TAG, "Failed to start SpeechRecognizer", err)
                _state.value = _state.value.copy(isListening = false, lastError = err.message)
                OverlayBus.setHudState(HudState.IDLE, "Ready")
            }
        }
        return true
    }

    fun stopListening() {
        mainHandler.post {
            runCatching { recognizer?.stopListening() }
            finishListeningUi()
        }
    }

    fun stopAll() {
        stopSpeaking()
        if (_state.value.voiceMode == VoiceInputMode.HANDS_FREE) {
            _state.value = _state.value.copy(voiceMode = VoiceInputMode.PTT)
        }
        mainHandler.post {
            runCatching { recognizer?.cancel() }
            finishListeningUi()
        }
    }

    fun rearmIfHandsFree() {
        if (_state.value.voiceMode == VoiceInputMode.HANDS_FREE && !_state.value.isListening) {
            mainHandler.postDelayed({
                if (_state.value.voiceMode == VoiceInputMode.HANDS_FREE && !_state.value.isListening) {
                    startListening()
                }
            }, 650L)
        }
    }

    fun release() {
        stopAll()
        mainHandler.post {
            runCatching { recognizer?.destroy() }
            recognizer = null
            runCatching { textToSpeech?.shutdown() }
            textToSpeech = null
        }
    }

    private fun finishListeningUi() {
        _state.value = _state.value.copy(isListening = false, partialTranscript = "")
        OverlayBus.setPartialTranscript("")
        OverlayBus.clearAudioSpectrum()
        if (OverlayBus.state.value.hudState == HudState.LISTENING) {
            OverlayBus.setHudState(HudState.IDLE)
        }
    }

    private fun publishSpectrumFromRms(rmsdB: Float) {
        val normalized = ((rmsdB + 2f) / 12f).coerceIn(0.06f, 1f)
        phaseCounter += 0.42f
        val half = BAND_COUNT / 2
        for (i in 0 until BAND_COUNT) {
            val distFromCenter = abs(i - (half - 0.5f)) / half.toFloat()
            val bell = (1f - distFromCenter * 0.65f).coerceIn(0.20f, 1f)
            val ripple = 0.62f + 0.38f * sin(phaseCounter + i * 0.52f + PI.toFloat() * 0.25f)
            val target = (normalized * bell * ripple).coerceIn(0.06f, 1f)
            smoothedBands[i] = smoothedBands[i] * 0.42f + target * 0.58f
        }
        OverlayBus.updateAudioSpectrum(normalized, smoothedBands)
    }

    private val listener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) {
            speechStartedAtMs = System.currentTimeMillis()
        }

        override fun onBeginningOfSpeech() {
            speechStartedAtMs = System.currentTimeMillis()
        }

        override fun onRmsChanged(rmsdB: Float) {
            publishSpectrumFromRms(rmsdB)
        }

        override fun onBufferReceived(buffer: ByteArray?) = Unit

        override fun onEndOfSpeech() {
            OverlayBus.clearAudioSpectrum()
        }

        override fun onError(error: Int) {
            val message = when (error) {
                SpeechRecognizer.ERROR_NO_MATCH -> "No speech detected"
                SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Listening timed out"
                SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Mic permission denied"
                SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Offline speech pack unavailable"
                else -> "Voice error ($error)"
            }
            _state.value = _state.value.copy(isListening = false, lastError = message, partialTranscript = "")
            OverlayBus.setPartialTranscript("")
            OverlayBus.clearAudioSpectrum()
            if (OverlayBus.state.value.hudState == HudState.LISTENING) {
                OverlayBus.setHudState(HudState.IDLE, "Ready")
            }
            if (_state.value.voiceMode == VoiceInputMode.HANDS_FREE &&
                error in listOf(SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT)
            ) {
                rearmIfHandsFree()
            }
        }

        override fun onResults(results: Bundle?) {
            val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
            val finalTranscript = matches?.firstOrNull()?.trim().orEmpty()
            val latencyMs = (System.currentTimeMillis() - speechStartedAtMs).coerceIn(25L, 9999L)
            finishListeningUi()
            if (finalTranscript.isNotBlank()) {
                _state.value = _state.value.copy(
                    lastFinalTranscript = finalTranscript,
                    lastSttLatencyMs = latencyMs
                )
                OverlayBus.setPartialTranscript(finalTranscript, latencyMs)
                OverlayBus.showSubtitle(finalTranscript, COLOR_EMERALD, durationMs = 3200L, tag = "YOU")
                onTranscriptReady(finalTranscript, latencyMs)
            } else {
                rearmIfHandsFree()
            }
        }

        override fun onPartialResults(partialResults: Bundle?) {
            val partial = partialResults
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
                .orEmpty()
            if (partial.isNotBlank()) {
                _state.value = _state.value.copy(partialTranscript = partial)
                OverlayBus.setPartialTranscript(partial)
            }
        }

        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }

    companion object {
        private const val TAG = "FreefallVoice"
        const val BAND_COUNT = 32
    }
}
