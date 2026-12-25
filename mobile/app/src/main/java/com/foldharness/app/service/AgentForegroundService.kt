package com.foldharness.app.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ComponentCallbacks2
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Binder
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat
import com.foldharness.app.FoldHarnessApp
import com.foldharness.app.MainActivity
import com.foldharness.app.inference.EngineStatus
import com.foldharness.app.inference.MemoryPressureSeverity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Foreground Service (`foregroundServiceType="specialUse"`) that keeps GenieX NPU/GGUF weights
 * resident in RAM and monitors [ComponentCallbacks2.onTrimMemory] to trim oldest non-system chat
 * turns and surface a live memory-pressure warning before Android's LMKD terminates the process.
 */
class AgentForegroundService : Service(), ComponentCallbacks2 {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val binder = LocalBinder()
    private var wakeLock: PowerManager.WakeLock? = null

    inner class LocalBinder : Binder() {
        fun getService(): AgentForegroundService = this@AgentForegroundService
    }

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        startForegroundCompat("NPU harness ready — weights stay resident in RAM")

        val container = (application as FoldHarnessApp).container
        serviceScope.launch {
            container.inferenceEngine.status.collect { status ->
                val text = when (status) {
                    EngineStatus.Idle -> "Standby — load a QAIRT or GGUF model"
                    EngineStatus.InitializingSdk -> "Initializing Qualcomm GenieX SDK..."
                    is EngineStatus.PullingModel -> "Pulling ${status.modelName}: ${status.detail}"
                    is EngineStatus.LoadingModel -> "Loading ${status.modelName} on ${status.computeUnit.label}..."
                    is EngineStatus.Ready -> "${status.modelName} resident on ${status.computeUnit.label} (${status.contextLength} ctx)"
                    is EngineStatus.Error -> "Engine error: ${status.message}"
                }
                updateNotification(text)
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_ACQUIRE_WAKELOCK -> {
                startForegroundCompat("Freefall NPU active")
                acquireInferenceWakeLock()
            }
            ACTION_RELEASE_WAKELOCK -> {
                startForegroundCompat("Freefall ready — weights resident in RAM")
                releaseInferenceWakeLock()
            }
            else -> {
                startForegroundCompat("Freefall ready — weights resident in RAM")
            }
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder = binder

    @Suppress("DEPRECATION")
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        val container = (application as? FoldHarnessApp)?.container ?: return
        when (level) {
            ComponentCallbacks2.TRIM_MEMORY_RUNNING_CRITICAL,
            ComponentCallbacks2.TRIM_MEMORY_COMPLETE -> {
                Log.w(TAG, "onTrimMemory CRITICAL (level=$level) — aggressively trimming chat history & resetting KV")
                serviceScope.launch {
                    val trimmed = container.harness.trimOldestNonSystemTurns(keepRecentTurns = 2)
                    container.inferenceEngine.resetContext()
                    container.reportMemoryPressure(
                        severity = MemoryPressureSeverity.CRITICAL,
                        trimLevel = level,
                        trimmedCount = trimmed,
                        message = "CRITICAL RAM pressure (trim=$level): trimmed $trimmed oldest chat turn(s) and reset KV cache to avoid LMKD kill."
                    )
                    updateNotification("RAM Critical — trimmed $trimmed turns to stay resident")
                }
            }

            ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW,
            ComponentCallbacks2.TRIM_MEMORY_RUNNING_MODERATE -> {
                Log.w(TAG, "onTrimMemory LOW (level=$level) — trimming oldest non-system chat turns")
                serviceScope.launch {
                    val trimmed = container.harness.trimOldestNonSystemTurns(keepRecentTurns = 6)
                    container.reportMemoryPressure(
                        severity = MemoryPressureSeverity.LOW,
                        trimLevel = level,
                        trimmedCount = trimmed,
                        message = "Memory pressure warning (trim=$level): trimmed $trimmed oldest non-system chat turn(s) before LMKD."
                    )
                    updateNotification("Memory pressure — trimmed $trimmed oldest turns")
                }
            }
        }
    }

    override fun onDestroy() {
        releaseInferenceWakeLock()
        serviceScope.cancel()
        super.onDestroy()
    }

    fun acquireInferenceWakeLock() {
        if (wakeLock?.isHeld == true) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "FoldHarness:NpuInference").apply {
            acquire(10 * 60 * 1000L)
        }
    }

    fun releaseInferenceWakeLock() {
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
    }

    private fun startForegroundCompat(contentText: String) {
        val notification = buildNotification(contentText)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun updateNotification(contentText: String) {
        val manager = getSystemService(NotificationManager::class.java)
        manager.notify(NOTIFICATION_ID, buildNotification(contentText))
    }

    private fun buildNotification(contentText: String): Notification {
        val launchIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pendingLaunch = PendingIntent.getActivity(
            this,
            0,
            launchIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val stopIntent = Intent(this, AgentForegroundService::class.java).apply {
            action = ACTION_STOP
        }
        val pendingStop = PendingIntent.getService(
            this,
            1,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("FoldHarness Local NPU Agent")
            .setContentText(contentText)
            .setSmallIcon(android.R.drawable.ic_menu_manage)
            .setOngoing(true)
            .setContentIntent(pendingLaunch)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Unload & Stop", pendingStop)
            .build()
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "On-Device NPU Agent Service",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Keeps local GenieX LLM weights resident in RAM across app switches"
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    companion object {
        private const val TAG = "AgentForegroundService"
        const val CHANNEL_ID = "foldharness_agent_fgs"
        const val NOTIFICATION_ID = 4088
        const val ACTION_START = "com.foldharness.app.action.START"
        const val ACTION_STOP = "com.foldharness.app.action.STOP"
        const val ACTION_ACQUIRE_WAKELOCK = "com.foldharness.app.action.ACQUIRE_WAKELOCK"
        const val ACTION_RELEASE_WAKELOCK = "com.foldharness.app.action.RELEASE_WAKELOCK"

        fun start(context: Context) {
            val intent = Intent(context, AgentForegroundService::class.java).apply {
                action = ACTION_START
            }
            context.startForegroundService(intent)
        }
    }
}
