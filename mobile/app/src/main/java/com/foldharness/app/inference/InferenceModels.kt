package com.foldharness.app.inference

import com.geniex.sdk.bean.HubSource

enum class GenieRuntime(val wireValue: String, val label: String) {
    QAIRT("qairt", "QAIRT (AI Hub NPU)"),
    LLAMA_CPP("llama_cpp", "llama.cpp (GGUF)")
}

enum class ComputeUnit(val wireValue: String, val label: String) {
    NPU("npu", "Hexagon NPU"),
    GPU("gpu", "Adreno GPU"),
    CPU("cpu", "Kryo CPU")
}

data class ModelPreset(
    val id: String,
    val displayName: String,
    val modelName: String,
    val runtime: GenieRuntime,
    val hub: HubSource,
    val precision: String?,
    val chipset: String?,
    val approxSizeBytes: Long,
    val approxSizeLabel: String,
    val description: String,
    val recommended: Boolean = false
)

object ModelCatalog {
    const val DEFAULT_CHIPSET = "SM8850"

    val presets: List<ModelPreset> = listOf(
        ModelPreset(
            id = "qairt-qwen3-4b-sm8850",
            displayName = "Qwen3-4B Instruct (AI Hub NPU)",
            modelName = "ai-hub-models/Qwen3-4B-Instruct-2507",
            runtime = GenieRuntime.QAIRT,
            hub = HubSource.AUTO,
            precision = null,
            chipset = DEFAULT_CHIPSET,
            approxSizeBytes = (2.6 * MemoryGuardrails.BYTES_PER_GB).toLong(),
            approxSizeLabel = "~2.6 GB",
            description = "Pre-compiled QAIRT bundle for Snapdragon 8 Elite Gen 5 (SM8850) Hexagon NPU. Peak tok/s & tool accuracy.",
            recommended = true
        ),
        ModelPreset(
            id = "gguf-gemma4-e4b-q4_0",
            displayName = "Gemma 4 E4B (GGUF Q4_0)",
            modelName = "unsloth/gemma-4-E4B-it-GGUF",
            runtime = GenieRuntime.LLAMA_CPP,
            hub = HubSource.HUGGINGFACE,
            precision = "Q4_0",
            chipset = null,
            approxSizeBytes = (3.0 * MemoryGuardrails.BYTES_PER_GB).toLong(),
            approxSizeLabel = "~3.0 GB",
            description = "3B-4B Q4_0 tier (≤3.2 GB). Up to 16K context on NPU with 8192 default.",
            recommended = true
        ),
        ModelPreset(
            id = "gguf-qwen3-4b-q4_0",
            displayName = "Qwen3-4B Instruct (GGUF Q4_0)",
            modelName = "unsloth/Qwen3-4B-Instruct-2507-GGUF",
            runtime = GenieRuntime.LLAMA_CPP,
            hub = HubSource.HUGGINGFACE,
            precision = "Q4_0",
            chipset = null,
            approxSizeBytes = (2.4 * MemoryGuardrails.BYTES_PER_GB).toLong(),
            approxSizeLabel = "~2.4 GB",
            description = "Q4_0 GGUF optimized for llama.cpp Hexagon NPU backend with GPU/CPU fallback."
        ),
        ModelPreset(
            id = "gguf-qwen3-8b-q4_0",
            displayName = "Qwen3-8B (GGUF Q4_0 • Q8_0 KV)",
            modelName = "unsloth/Qwen3-8B-GGUF",
            runtime = GenieRuntime.LLAMA_CPP,
            hub = HubSource.HUGGINGFACE,
            precision = "Q4_0",
            chipset = null,
            approxSizeBytes = (4.6 * MemoryGuardrails.BYTES_PER_GB).toLong(),
            approxSizeLabel = "~4.6 GB",
            description = "7B-8B Q4_0 tier (>3.2 GB). Caps context at 8192 (4096 default) with Q8_0 KV cache quantization."
        ),
        ModelPreset(
            id = "gguf-qwen3-0.6b-q4_0",
            displayName = "Qwen3-0.6B (GGUF Q4_0 Smoke Test)",
            modelName = "unsloth/Qwen3-0.6B-GGUF",
            runtime = GenieRuntime.LLAMA_CPP,
            hub = HubSource.HUGGINGFACE,
            precision = "Q4_0",
            chipset = null,
            approxSizeBytes = (0.42 * MemoryGuardrails.BYTES_PER_GB).toLong(),
            approxSizeLabel = "~420 MB",
            description = "Smallest GGUF for quick NPU/harness smoke testing."
        )
    )
}

data class ModelPullRequest(
    val modelName: String,
    val runtime: GenieRuntime,
    val hub: HubSource = HubSource.AUTO,
    val precision: String? = "Q4_0",
    val chipset: String? = ModelCatalog.DEFAULT_CHIPSET,
    val localPath: String? = null,
    val hfToken: String? = null,
    val displayName: String? = null
)

data class ModelLoadSpec(
    val modelName: String,
    val runtime: GenieRuntime,
    val computeUnit: ComputeUnit = ComputeUnit.NPU,
    val contextLength: Int = MemoryGuardrails.DEFAULT_CONTEXT_LENGTH,
    val nThreads: Int = 6,
    val chipset: String = ModelCatalog.DEFAULT_CHIPSET,
    val kvCacheQ8: Boolean = false,
    val allowOverCapOverride: Boolean = false,
    val directModelPath: String? = null
)

data class InferenceMessage(
    val role: String, // "system" | "user" | "assistant"
    val content: String
)

data class GenerationParams(
    val maxTokens: Int = 1024,
    val temperature: Float = 0.25f,
    val topP: Float = 0.9f,
    val topK: Int = 40,
    val stopWords: List<String> = listOf("</tool_call>"),
    val enableThinking: Boolean = false
)

data class ProfilingMetrics(
    val ttftMs: Double = 0.0,
    val prefillTokPerSec: Double = 0.0,
    val decodeTokPerSec: Double = 0.0,
    val promptTokens: Long = 0L,
    val generatedTokens: Long = 0L,
    val stopReason: String = "",
    val activeComputeUnit: ComputeUnit = ComputeUnit.NPU,
    val activeRuntime: GenieRuntime = GenieRuntime.QAIRT,
    val contextLength: Int = MemoryGuardrails.DEFAULT_CONTEXT_LENGTH,
    val kvCacheQuantization: String = MemoryGuardrails.KV_CACHE_DEFAULT,
    val modelWeightBytes: Long = 0L,
    val ramUsedMb: Long = 0L,
    val ramAvailMb: Long = 0L,
    val ramTotalMb: Long = 0L,
    val lowMemoryFlag: Boolean = false,
    val deviceSoc: String = "SM8850",
    val npuFeatureDeclared: Boolean = true
)

sealed interface EngineStreamEvent {
    data class Token(val text: String) : EngineStreamEvent
    data class Completed(val metrics: ProfilingMetrics) : EngineStreamEvent
    data class Error(val message: String, val cause: Throwable? = null) : EngineStreamEvent
}

data class FileDownloadState(
    val fileName: String,
    val downloadedBytes: Long,
    val totalBytes: Long
)

sealed interface DownloadProgressEvent {
    data class Progress(
        val files: List<FileDownloadState>,
        val downloadedBytes: Long,
        val totalBytes: Long
    ) : DownloadProgressEvent {
        val fraction: Float
            get() = if (totalBytes > 0L) (downloadedBytes.toFloat() / totalBytes.toFloat()).coerceIn(0f, 1f) else 0f
    }

    data class Completed(val modelName: String) : DownloadProgressEvent
    data class Error(val code: Int, val message: String) : DownloadProgressEvent
}

sealed interface EngineStatus {
    data object Idle : EngineStatus
    data object InitializingSdk : EngineStatus
    data class PullingModel(val modelName: String, val progress: Float, val detail: String) : EngineStatus
    data class LoadingModel(val modelName: String, val runtime: GenieRuntime, val computeUnit: ComputeUnit) : EngineStatus
    data class Ready(
        val modelName: String,
        val runtime: GenieRuntime,
        val computeUnit: ComputeUnit,
        val weightSizeBytes: Long = 0L,
        val contextLength: Int = MemoryGuardrails.DEFAULT_CONTEXT_LENGTH,
        val kvCacheQuantization: String = MemoryGuardrails.KV_CACHE_DEFAULT
    ) : EngineStatus
    data class Error(val message: String) : EngineStatus
}

class ModelSizeCapExceededException(
    val modelName: String,
    val weightSizeBytes: Long,
    val safeCapBytes: Long = MemoryGuardrails.SAFE_WEIGHT_CAP_BYTES
) : IllegalStateException(
    "Model '$modelName' (${MemoryGuardrails.formatBytesGb(weightSizeBytes)}) exceeds the " +
        "${MemoryGuardrails.SAFE_WEIGHT_CAP_GB} GB safe RAM guardrail for 12 GB devices."
)
