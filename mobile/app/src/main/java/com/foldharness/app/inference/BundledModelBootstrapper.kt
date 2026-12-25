package com.foldharness.app.inference

import android.content.Context
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import java.io.File

sealed interface BootstrapEvent {
    data class Stage(val label: String, val detail: String, val progress: Float) : BootstrapEvent
    data class Ready(val modelName: String, val computeUnit: ComputeUnit) : BootstrapEvent
    data class Failed(val message: String) : BootstrapEvent
    data object NotBundled : BootstrapEvent
}

/**
 * Zero-setup first-launch bootstrapper:
 * Streams the uncompressed bundled `Qwen3-1.7B-Q4_0.gguf` directly into persistent
 * `filesDir/bundled_models/Qwen3-1.7B-Q4_0.gguf` (verifying exact byte count so subsequent launches
 * skip unpacking instantly) and loads it straight into GenieX `LlmWrapper` on the Snapdragon
 * Hexagon NPU with zero redundant cache duplication and automatic NPU -> GPU -> CPU fallback.
 */
object BundledModelBootstrapper {
    private const val TAG = "BundledBootstrapper"
    const val ASSET_PATH = "models/Qwen3-4B-Instruct-2507-Q4_0.gguf"
    const val FILE_NAME = "Qwen3-4B-Instruct-2507-Q4_0.gguf"
    const val MODEL_KEY = "local/qwen3-4b-instruct-2507-q4_0"
    const val DISPLAY_NAME = "Qwen3-4B Instruct (Q4_0 • Bundled NPU)"
    const val APPROX_BYTES = 2_375_773_280L

    fun persistentModelFile(context: Context): File =
        File(File(context.filesDir, "bundled_models"), FILE_NAME)

    fun hasBundledAsset(context: Context): Boolean = runCatching {
        context.assets.openFd(ASSET_PATH).use { it.length > 0L }
    }.getOrDefault(false)

    fun bootstrapAndLoad(
        context: Context,
        engine: InferenceEngine,
        preferredComputeUnit: ComputeUnit = ComputeUnit.NPU,
        contextLength: Int = MemoryGuardrails.DEFAULT_CONTEXT_LENGTH
    ): Flow<BootstrapEvent> = flow {
        emit(BootstrapEvent.Stage("Initializing GenieX SDK", "Starting Qualcomm Hexagon NPU runtime...", 0.05f))
        val initResult = engine.ensureInitialized(context)
        if (initResult.isFailure) {
            emit(BootstrapEvent.Failed(initResult.exceptionOrNull()?.message ?: "GenieX SDK init failed"))
            return@flow
        }

        val targetFile = persistentModelFile(context)
        // Clean up older bundled models (e.g. Qwen3-1.7B from v4.0) so upgrades never waste storage
        runCatching {
            targetFile.parentFile?.listFiles()?.forEach { old ->
                if (old.isFile && old.name != FILE_NAME && old.name != "$FILE_NAME.part") {
                    old.delete()
                }
            }
        }
        val expectedBytes = runCatching {
            context.assets.openFd(ASSET_PATH).use { it.length }
        }.getOrDefault(0L)

        val alreadyUnpacked = targetFile.exists() &&
            targetFile.length() > 0L &&
            (expectedBytes == 0L || targetFile.length() == expectedBytes)

        if (!alreadyUnpacked) {
            if (expectedBytes <= 0L) {
                emit(BootstrapEvent.NotBundled)
                return@flow
            }

            targetFile.parentFile?.mkdirs()
            val tmpFile = File(targetFile.parentFile, "$FILE_NAME.part")
            if (tmpFile.exists()) tmpFile.delete()

            try {
                emit(BootstrapEvent.Stage("Unpacking Bundled 4B Model", "Extracting $FILE_NAME...", 0.08f))
                context.assets.open(ASSET_PATH).use { input ->
                    tmpFile.outputStream().use { output ->
                        val buf = ByteArray(1024 * 1024) // 1 MB chunks for UFS 4.0 throughput
                        var copied = 0L
                        var lastEmit = 0L
                        while (true) {
                            val read = input.read(buf)
                            if (read <= 0) break
                            output.write(buf, 0, read)
                            copied += read
                            if (copied - lastEmit >= 24L * 1024L * 1024L || copied == expectedBytes) {
                                lastEmit = copied
                                val frac = (copied.toFloat() / expectedBytes.toFloat()).coerceIn(0f, 1f)
                                val mbDone = copied / (1024L * 1024L)
                                val mbTot = expectedBytes / (1024L * 1024L)
                                emit(
                                    BootstrapEvent.Stage(
                                        label = "Unpacking Bundled 4B Model",
                                        detail = "$mbDone / $mbTot MB (${(frac * 100).toInt()}%)",
                                        progress = 0.08f + frac * 0.72f
                                    )
                                )
                            }
                        }
                    }
                }
                if (targetFile.exists()) targetFile.delete()
                if (!tmpFile.renameTo(targetFile)) {
                    error("Failed to finalize extracted model at ${targetFile.absolutePath}")
                }
            } catch (t: Throwable) {
                runCatching { tmpFile.delete() }
                Log.e(TAG, "Bundled extraction failed", t)
                emit(BootstrapEvent.Failed("Bundled setup failed: ${t.message ?: t.javaClass.simpleName}"))
                return@flow
            }
        }

        // Clean up any leftover old staging dir from earlier builds
        runCatching { File(context.cacheDir, "bundled_model_stage").deleteRecursively() }

        // Load directly from persistentModelFile onto Hexagon NPU (with GPU -> CPU fallback)
        val fallbackOrder = listOf(preferredComputeUnit, ComputeUnit.NPU, ComputeUnit.GPU, ComputeUnit.CPU).distinct()
        val errors = mutableListOf<String>()
        for ((idx, unit) in fallbackOrder.withIndex()) {
            emit(
                BootstrapEvent.Stage(
                    label = "Warming ${unit.label}",
                    detail = "Loading $DISPLAY_NAME (${contextLength} ctx)...",
                    progress = 0.84f + idx * 0.05f
                )
            )
            val result = engine.loadModel(
                ModelLoadSpec(
                    modelName = MODEL_KEY,
                    runtime = GenieRuntime.LLAMA_CPP,
                    computeUnit = unit,
                    contextLength = contextLength,
                    directModelPath = targetFile.absolutePath
                )
            )
            if (result.isSuccess) {
                emit(BootstrapEvent.Ready(MODEL_KEY, unit))
                return@flow
            }
            val err = result.exceptionOrNull()
            val msg = "${unit.wireValue}: ${err?.message ?: "unknown error"}"
            errors.add(msg)
            Log.w(TAG, "Auto-load failed on $msg", err)
        }

        emit(BootstrapEvent.Failed("Failed to load bundled model (${errors.joinToString("; ")})"))
    }.flowOn(Dispatchers.IO)
}
