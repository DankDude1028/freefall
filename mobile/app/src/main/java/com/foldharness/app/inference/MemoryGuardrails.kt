package com.foldharness.app.inference

import java.io.File
import kotlin.math.roundToInt

/**
 * 12 GB RAM memory and model guardrails tuned for Samsung Galaxy Z Fold 8 Ultra (SM8850).
 */
object MemoryGuardrails {
    const val BYTES_PER_GB: Double = 1024.0 * 1024.0 * 1024.0
    const val BYTES_PER_MB: Double = 1024.0 * 1024.0

    /** Hard safe cap for resident model weights on a 12 GB RAM Android 17 device. */
    const val SAFE_WEIGHT_CAP_GB: Double = 5.5
    val SAFE_WEIGHT_CAP_BYTES: Long = (SAFE_WEIGHT_CAP_GB * BYTES_PER_GB).toLong()

    /** Boundary between 3B-4B Q4_0 tier and 7B-8B Q4_0 tier. */
    const val TIER_SPLIT_GB: Double = 3.2
    val TIER_SPLIT_BYTES: Long = (TIER_SPLIT_GB * BYTES_PER_GB).toLong()

    const val DEFAULT_CONTEXT_LENGTH: Int = 8192
    const val MIN_CONTEXT_LENGTH: Int = 2048
    const val SMALL_TIER_MAX_CONTEXT: Int = 16384
    const val LARGE_TIER_MAX_CONTEXT: Int = 8192
    const val LARGE_TIER_DEFAULT_CONTEXT: Int = 4096

    const val KV_CACHE_Q8_0: String = "Q8_0"
    const val KV_CACHE_DEFAULT: String = "F16"

    data class ContextWindowPolicy(
        val minTokens: Int,
        val maxTokens: Int,
        val defaultTokens: Int,
        val enableQ8KvCache: Boolean,
        val kvCacheQuantization: String,
        val tierLabel: String,
        val weightSizeBytes: Long,
        val exceedsSafeCap: Boolean
    ) {
        val weightSizeGb: Double get() = weightSizeBytes / BYTES_PER_GB
        val weightSizeMb: Long get() = (weightSizeBytes / BYTES_PER_MB).toLong()

        fun clamp(requestedTokens: Int): Int = requestedTokens.coerceIn(minTokens, maxTokens)
    }

    /**
     * Dynamically computes the allowed context slider bounds, default context length,
     * KV cache quantization mode, and 5.5 GB cap status from model weight size on disk.
     */
    fun policyForWeightBytes(weightSizeBytes: Long): ContextWindowPolicy {
        val isLargeTier = weightSizeBytes > TIER_SPLIT_BYTES
        val exceedsCap = weightSizeBytes > SAFE_WEIGHT_CAP_BYTES
        return if (!isLargeTier) {
            ContextWindowPolicy(
                minTokens = MIN_CONTEXT_LENGTH,
                maxTokens = SMALL_TIER_MAX_CONTEXT,
                defaultTokens = DEFAULT_CONTEXT_LENGTH,
                enableQ8KvCache = false,
                kvCacheQuantization = KV_CACHE_DEFAULT,
                tierLabel = "3B–4B Q4_0 Tier (≤ 3.2 GB)",
                weightSizeBytes = weightSizeBytes,
                exceedsSafeCap = exceedsCap
            )
        } else {
            ContextWindowPolicy(
                minTokens = MIN_CONTEXT_LENGTH,
                maxTokens = LARGE_TIER_MAX_CONTEXT,
                defaultTokens = LARGE_TIER_DEFAULT_CONTEXT,
                enableQ8KvCache = true,
                kvCacheQuantization = KV_CACHE_Q8_0,
                tierLabel = "7B–8B Q4_0 Tier (> 3.2 GB • Q8_0 KV)",
                weightSizeBytes = weightSizeBytes,
                exceedsSafeCap = exceedsCap
            )
        }
    }

    /**
     * Measures exact model weight footprint in bytes (supports single .gguf file or QAIRT bundle dir).
     */
    fun measureFootprintBytes(path: String?): Long {
        if (path.isNullOrBlank()) return 0L
        val target = File(path)
        if (!target.exists()) return 0L
        if (target.isFile) return target.length()
        return target.walkTopDown()
            .filter { it.isFile }
            .sumOf { it.length() }
    }

    fun formatBytesGb(bytes: Long): String {
        if (bytes <= 0L) return "0.00 GB"
        val gb = bytes / BYTES_PER_GB
        return String.format("%.2f GB", gb)
    }

    fun estimateKvCacheMb(contextTokens: Int, weightBytes: Long, q8KvCache: Boolean): Int {
        // Rough mobile transformer KV cache estimate: ~48 MB per 4K ctx for 4B F16, ~96 MB for 8B F16, ~55% with Q8_0
        val basePer4kMb = if (weightBytes > TIER_SPLIT_BYTES) 96.0 else 48.0
        val scale = contextTokens / 4096.0
        val quantFactor = if (q8KvCache) 0.55 else 1.0
        return (basePer4kMb * scale * quantFactor).roundToInt().coerceAtLeast(16)
    }
}

enum class MemoryPressureSeverity {
    NOMINAL,
    LOW,
    CRITICAL
}

data class MemoryPressureState(
    val severity: MemoryPressureSeverity = MemoryPressureSeverity.NOMINAL,
    val lastTrimLevel: Int = 0,
    val warningMessage: String? = null,
    val lastTrimTimestampMs: Long = 0L,
    val totalTrimmedTurns: Int = 0
)
