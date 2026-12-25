package com.foldharness.app.inference

import android.app.ActivityManager
import android.content.Context
import android.os.Build

data class DeviceHardwareInfo(
    val modelName: String,
    val socModel: String,
    val androidApi: Int,
    val totalRamMb: Long,
    val usedRamMb: Long,
    val availableRamMb: Long,
    val lowMemoryThresholdMb: Long,
    val isLowMemory: Boolean,
    val hasHardwareNpuFeature: Boolean,
    val recommendedChipset: String
)

object HardwareTelemetry {
    fun snapshot(context: Context): DeviceHardwareInfo {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val memInfo = ActivityManager.MemoryInfo()
        am.getMemoryInfo(memInfo)

        val totalMb = memInfo.totalMem / (1024L * 1024L)
        val availMb = memInfo.availMem / (1024L * 1024L)
        val usedMb = (totalMb - availMb).coerceAtLeast(0L)
        val thresholdMb = memInfo.threshold / (1024L * 1024L)

        val rawSoc = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            Build.SOC_MODEL.orEmpty()
        } else {
            Build.HARDWARE.orEmpty()
        }.uppercase()

        val chipset = when {
            rawSoc.contains("SM8850") -> "SM8850"
            rawSoc.contains("SM8750") -> "SM8750"
            rawSoc.contains("SM8650") -> "SM8650"
            else -> ModelCatalog.DEFAULT_CHIPSET
        }

        val hasNpuFeature = runCatching {
            context.packageManager.hasSystemFeature("android.hardware.npu")
        }.getOrDefault(false)

        return DeviceHardwareInfo(
            modelName = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            socModel = rawSoc.ifBlank { ModelCatalog.DEFAULT_CHIPSET },
            androidApi = Build.VERSION.SDK_INT,
            totalRamMb = totalMb,
            usedRamMb = usedMb,
            availableRamMb = availMb,
            lowMemoryThresholdMb = thresholdMb,
            isLowMemory = memInfo.lowMemory,
            hasHardwareNpuFeature = hasNpuFeature,
            recommendedChipset = chipset
        )
    }
}
