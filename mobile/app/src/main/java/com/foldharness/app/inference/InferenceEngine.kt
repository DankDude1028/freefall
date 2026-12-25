package com.foldharness.app.inference

import android.content.Context
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow

/**
 * Clean abstraction over Qualcomm GenieX (QAIRT Hexagon NPU & llama.cpp GGUF)
 * so the AgentHarness and UI remain testable and decoupled from JNI internals.
 */
interface InferenceEngine {
    val status: StateFlow<EngineStatus>
    val lastMetrics: StateFlow<ProfilingMetrics>

    suspend fun ensureInitialized(context: Context): Result<Unit>

    fun pullModel(request: ModelPullRequest): Flow<DownloadProgressEvent>

    fun importLocalGguf(localPath: String, displayName: String): Flow<DownloadProgressEvent>

    suspend fun listDownloadedModels(): List<String>

    suspend fun removeModel(modelName: String): Boolean

    suspend fun loadModel(spec: ModelLoadSpec): Result<Unit>

    suspend fun unloadModel()

    fun generateStream(
        messages: List<InferenceMessage>,
        params: GenerationParams = GenerationParams()
    ): Flow<EngineStreamEvent>

    suspend fun stopGeneration()

    suspend fun resetContext()
}
