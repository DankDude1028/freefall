package com.foldharness.app.inference

import android.content.Context
import android.system.Os
import android.util.Log
import com.geniex.sdk.GenieXSdk
import com.geniex.sdk.LlmWrapper
import com.geniex.sdk.ModelManagerWrapper
import com.geniex.sdk.bean.ChatMessage
import com.geniex.sdk.bean.GenerationConfig
import com.geniex.sdk.bean.HubSource
import com.geniex.sdk.bean.LlmCreateInput
import com.geniex.sdk.bean.LlmStreamResult
import com.geniex.sdk.bean.ModelConfig
import com.geniex.sdk.bean.ModelPullInput
import com.geniex.sdk.bean.RuntimeIdValue
import com.geniex.sdk.bean.SamplerConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Production Qualcomm GenieX 0.10.0 InferenceEngine supporting:
 *  1) `qairt` runtime for Qualcomm AI Hub Hexagon NPU bundles (SM8850 on Galaxy Z Fold 8 Ultra)
 *  2) `llama_cpp` runtime for Hugging Face or local `.gguf` files (Q4_0 preferred on NPU, GPU/CPU fallback)
 *  3) 12 GB RAM guardrails: 5.5 GB safe weight cap confirmation, dynamic context clamping (8192 default),
 *     and Q8_0 KV cache quantization for >3.2 GB models on llama_cpp.
 */
class GenieXInferenceEngine(
    private val appContext: Context,
    private val acceleratorMonitor: AcceleratorMonitor? = null
) : InferenceEngine {

    private val sdkInitialized = AtomicBoolean(false)
    private val engineMutex = Mutex()

    @Volatile
    private var llmWrapper: LlmWrapper? = null

    @Volatile
    private var loadedSpec: ModelLoadSpec? = null

    @Volatile
    private var loadedWeightBytes: Long = 0L

    private val _status = MutableStateFlow<EngineStatus>(EngineStatus.Idle)
    override val status: StateFlow<EngineStatus> = _status.asStateFlow()

    private val _lastMetrics = MutableStateFlow(buildEmptyMetrics())
    override val lastMetrics: StateFlow<ProfilingMetrics> = _lastMetrics.asStateFlow()

    private fun buildEmptyMetrics(): ProfilingMetrics {
        val hw = HardwareTelemetry.snapshot(appContext)
        return ProfilingMetrics(
            ramUsedMb = hw.usedRamMb,
            ramAvailMb = hw.availableRamMb,
            ramTotalMb = hw.totalRamMb,
            lowMemoryFlag = hw.isLowMemory,
            deviceSoc = hw.socModel,
            npuFeatureDeclared = true
        )
    }

    override suspend fun ensureInitialized(context: Context): Result<Unit> = withContext(Dispatchers.IO) {
        if (sdkInitialized.get()) return@withContext Result.success(Unit)
        engineMutex.withLock {
            if (sdkInitialized.get()) return@withContext Result.success(Unit)
            _status.value = EngineStatus.InitializingSdk
            runCatching {
                GenieXSdk.getInstance().init(context.applicationContext)
                sdkInitialized.set(true)
                _status.value = EngineStatus.Idle
                Log.i(TAG, "GenieXSdk initialized successfully")
                Unit
            }.onFailure { err ->
                Log.e(TAG, "GenieXSdk init failed", err)
                _status.value = EngineStatus.Error("GenieX init failed: ${err.message ?: err.javaClass.simpleName}")
            }
        }
    }

    override fun pullModel(request: ModelPullRequest): Flow<DownloadProgressEvent> = flow {
        val initResult = ensureInitialized(appContext)
        if (initResult.isFailure) {
            emit(DownloadProgressEvent.Error(-1, initResult.exceptionOrNull()?.message ?: "SDK init failed"))
            return@flow
        }

        val effectiveChipset = when (request.runtime) {
            GenieRuntime.QAIRT -> request.chipset?.takeIf { it.isNotBlank() } ?: ModelCatalog.DEFAULT_CHIPSET
            GenieRuntime.LLAMA_CPP -> request.chipset
        }

        val pullInput = ModelPullInput(
            model_name = request.modelName,
            precision = request.precision,
            hub = request.hub,
            local_path = request.localPath,
            hf_token = request.hfToken,
            chipset = effectiveChipset,
            display_name = request.displayName
        )

        _status.value = EngineStatus.PullingModel(request.modelName, 0f, "Starting resumable pull...")

        try {
            ModelManagerWrapper.pullFlow(pullInput).collect { event ->
                when (event) {
                    is ModelManagerWrapper.PullEvent.Progress -> {
                        val fileStates = event.files.map {
                            FileDownloadState(
                                fileName = it.file_name,
                                downloadedBytes = it.downloaded_bytes,
                                totalBytes = it.total_bytes
                            )
                        }
                        val downloaded = fileStates.sumOf { it.downloadedBytes }
                        val total = fileStates.sumOf { it.totalBytes }
                        val progressEvent = DownloadProgressEvent.Progress(fileStates, downloaded, total)
                        val pct = (progressEvent.fraction * 100f).toInt()
                        val currentFile = fileStates.lastOrNull()?.fileName ?: request.modelName
                        _status.value = EngineStatus.PullingModel(
                            modelName = request.modelName,
                            progress = progressEvent.fraction,
                            detail = "$pct% • $currentFile"
                        )
                        emit(progressEvent)
                    }

                    ModelManagerWrapper.PullEvent.Completed -> {
                        _status.value = loadedSpec?.let { spec ->
                            EngineStatus.Ready(
                                modelName = spec.modelName,
                                runtime = spec.runtime,
                                computeUnit = spec.computeUnit,
                                weightSizeBytes = loadedWeightBytes,
                                contextLength = spec.contextLength,
                                kvCacheQuantization = if (spec.kvCacheQ8) MemoryGuardrails.KV_CACHE_Q8_0 else MemoryGuardrails.KV_CACHE_DEFAULT
                            )
                        } ?: EngineStatus.Idle
                        emit(DownloadProgressEvent.Completed(request.modelName))
                    }

                    is ModelManagerWrapper.PullEvent.Error -> {
                        _status.value = EngineStatus.Error("Pull failed (${event.code}): ${event.message}")
                        emit(DownloadProgressEvent.Error(event.code, event.message))
                    }
                }
            }
        } catch (t: Throwable) {
            Log.e(TAG, "Model pull exception", t)
            _status.value = EngineStatus.Error("Pull error: ${t.message}")
            emit(DownloadProgressEvent.Error(-2, t.message ?: "Unknown pull error"))
        }
    }.flowOn(Dispatchers.IO)

    override fun importLocalGguf(localPath: String, displayName: String): Flow<DownloadProgressEvent> {
        val withoutExt = displayName.replace(Regex("\\.gguf$", RegexOption.IGNORE_CASE), "")
        val sanitized = withoutExt
            .replace(Regex("[^a-zA-Z0-9._-]"), "-")
            .lowercase()
            .ifBlank { "custom-gguf" }
        val localFile = File(localPath)
        val importPath = if (localFile.isFile) localFile.parent ?: localPath else localPath
        return pullModel(
            ModelPullRequest(
                modelName = "local/$sanitized",
                runtime = GenieRuntime.LLAMA_CPP,
                hub = HubSource.LOCALFS,
                precision = "Q4_0",
                chipset = null,
                localPath = importPath,
                displayName = displayName
            )
        )
    }

    override suspend fun listDownloadedModels(): List<String> = withContext(Dispatchers.IO) {
        if (ensureInitialized(appContext).isFailure) return@withContext emptyList()
        val hubList = runCatching { ModelManagerWrapper.list() }.getOrDefault(emptyList())
        val bundledFile = BundledModelBootstrapper.persistentModelFile(appContext)
        if (bundledFile.exists() && bundledFile.length() > 0L && !hubList.contains(BundledModelBootstrapper.MODEL_KEY)) {
            listOf(BundledModelBootstrapper.MODEL_KEY) + hubList
        } else {
            hubList
        }
    }

    override suspend fun removeModel(modelName: String): Boolean = withContext(Dispatchers.IO) {
        if (ensureInitialized(appContext).isFailure) return@withContext false
        if (loadedSpec?.modelName == modelName) {
            unloadModel()
        }
        if (modelName == BundledModelBootstrapper.MODEL_KEY) {
            val bundledFile = BundledModelBootstrapper.persistentModelFile(appContext)
            if (bundledFile.exists()) bundledFile.delete()
        }
        runCatching { ModelManagerWrapper.remove(modelName) == 0 }.getOrDefault(true)
    }

    suspend fun inspectModelFootprint(modelName: String): MemoryGuardrails.ContextWindowPolicy? =
        withContext(Dispatchers.IO) {
            if (modelName == BundledModelBootstrapper.MODEL_KEY) {
                val bundledFile = BundledModelBootstrapper.persistentModelFile(appContext)
                if (bundledFile.exists() && bundledFile.length() > 0L) {
                    return@withContext MemoryGuardrails.policyForWeightBytes(bundledFile.length())
                }
            }
            if (ensureInitialized(appContext).isFailure) return@withContext null
            val paths = runCatching { ModelManagerWrapper.getPaths(modelName) }.getOrNull() ?: return@withContext null
            val bytes = MemoryGuardrails.measureFootprintBytes(paths.model_path).takeIf { it > 0L }
                ?: MemoryGuardrails.measureFootprintBytes(paths.model_dir)
            MemoryGuardrails.policyForWeightBytes(bytes)
        }

    override suspend fun loadModel(spec: ModelLoadSpec): Result<Unit> = withContext(Dispatchers.IO) {
        val init = ensureInitialized(appContext)
        if (init.isFailure) return@withContext init

        engineMutex.withLock {
            runCatching { llmWrapper?.close() }
            llmWrapper = null
            loadedSpec = null
            loadedWeightBytes = 0L

            val effectiveComputeUnit = if (spec.runtime == GenieRuntime.QAIRT) {
                ComputeUnit.NPU
            } else {
                spec.computeUnit
            }

            _status.value = EngineStatus.LoadingModel(spec.modelName, spec.runtime, effectiveComputeUnit)

            runCatching {
                val directFile = spec.directModelPath?.let { File(it) }?.takeIf { it.exists() && it.length() > 0L }
                    ?: if (spec.modelName == BundledModelBootstrapper.MODEL_KEY) {
                        BundledModelBootstrapper.persistentModelFile(appContext)
                            .takeIf { it.exists() && it.length() > 0L }
                    } else null

                val resolvedModelPath: String
                val resolvedTokenizerPath: String?
                val resolvedRuntimeId: String
                val weightBytes: Long

                if (directFile != null) {
                    resolvedModelPath = directFile.absolutePath
                    resolvedTokenizerPath = null
                    resolvedRuntimeId = GenieRuntime.LLAMA_CPP.wireValue
                    weightBytes = directFile.length()
                } else {
                    val paths = ModelManagerWrapper.getPaths(spec.modelName)
                        ?: error("Model '${spec.modelName}' is not downloaded yet. Pull it in the Models tab first.")
                    resolvedModelPath = paths.model_path
                    resolvedTokenizerPath = paths.tokenizer_path
                    resolvedRuntimeId = paths.runtime_id.takeIf { it.isNotBlank() } ?: spec.runtime.wireValue
                    weightBytes = MemoryGuardrails.measureFootprintBytes(paths.model_path).takeIf { it > 0L }
                        ?: MemoryGuardrails.measureFootprintBytes(paths.model_dir)
                }

                val policy = MemoryGuardrails.policyForWeightBytes(weightBytes)

                if (policy.exceedsSafeCap && !spec.allowOverCapOverride) {
                    throw ModelSizeCapExceededException(spec.modelName, weightBytes)
                }

                val isQairt = resolvedRuntimeId.equals(RuntimeIdValue.QAIRT.value, ignoreCase = true)

                val clampedCtx = policy.clamp(spec.contextLength)
                val useQ8KvCache = !isQairt && (policy.enableQ8KvCache || spec.kvCacheQ8)
                val kvLabel = if (useQ8KvCache) MemoryGuardrails.KV_CACHE_Q8_0 else MemoryGuardrails.KV_CACHE_DEFAULT

                if (!isQairt) {
                    val kvType = if (useQ8KvCache) "q8_0" else "f16"
                    runCatching {
                        Os.setenv("LLAMA_CACHE_TYPE_K", kvType, true)
                        Os.setenv("LLAMA_CACHE_TYPE_V", kvType, true)
                        Os.setenv("GENIEX_KV_CACHE_TYPE", kvType, true)
                    }
                }

                // CRITICAL GenieX QAIRT rule: QAIRT bundles have compile-time fixed nCtx & nGpuLayers
                // and reject non-default values with PARAM_NOT_SUPPORTED. Leave ModelConfig() at defaults.
                val modelConfig = if (isQairt) {
                    ModelConfig()
                } else {
                    ModelConfig(
                        nCtx = clampedCtx,
                        nThreads = spec.nThreads,
                        nThreadsBatch = spec.nThreads,
                        nGpuLayers = if (effectiveComputeUnit == ComputeUnit.CPU) 0 else -1
                    )
                }

                val createInput = LlmCreateInput(
                    model_path = resolvedModelPath,
                    tokenizer_path = resolvedTokenizerPath,
                    config = modelConfig,
                    runtime_id = resolvedRuntimeId,
                    compute_unit = if (isQairt) null else effectiveComputeUnit.wireValue
                )

                val wrapper = LlmWrapper.builder()
                    .llmCreateInput(createInput)
                    .dispatcher(Dispatchers.IO)
                    .build()
                    .getOrThrow()

                val finalRuntime = if (isQairt) GenieRuntime.QAIRT else GenieRuntime.LLAMA_CPP
                val finalUnit = if (isQairt) ComputeUnit.NPU else effectiveComputeUnit
                val finalSpec = spec.copy(
                    runtime = finalRuntime,
                    computeUnit = finalUnit,
                    contextLength = clampedCtx,
                    kvCacheQ8 = useQ8KvCache
                )

                llmWrapper = wrapper
                loadedSpec = finalSpec
                loadedWeightBytes = weightBytes
                _status.value = EngineStatus.Ready(
                    modelName = spec.modelName,
                    runtime = finalRuntime,
                    computeUnit = finalUnit,
                    weightSizeBytes = weightBytes,
                    contextLength = clampedCtx,
                    kvCacheQuantization = kvLabel
                )
                refreshRamTelemetry(finalRuntime, finalUnit, clampedCtx, kvLabel, weightBytes)
                Log.i(
                    TAG,
                    "Loaded ${spec.modelName} (${MemoryGuardrails.formatBytesGb(weightBytes)}) " +
                        "runtime=$resolvedRuntimeId unit=${finalUnit.wireValue} ctx=$clampedCtx kv=$kvLabel"
                )
                Unit
            }.onFailure { err ->
                Log.e(TAG, "Failed to load model ${spec.modelName}", err)
                _status.value = if (err is ModelSizeCapExceededException) {
                    EngineStatus.Idle
                } else {
                    EngineStatus.Error("Load failed: ${err.message ?: err.javaClass.simpleName}")
                }
            }
        }
    }

    override suspend fun unloadModel() = withContext(Dispatchers.IO) {
        engineMutex.withLock {
            runCatching { llmWrapper?.close() }
            llmWrapper = null
            loadedSpec = null
            loadedWeightBytes = 0L
            _status.value = EngineStatus.Idle
            _lastMetrics.value = buildEmptyMetrics()
        }
    }

    override fun generateStream(
        messages: List<InferenceMessage>,
        params: GenerationParams
    ): Flow<EngineStreamEvent> = flow {
        val wrapper = llmWrapper
        val spec = loadedSpec
        if (wrapper == null || spec == null) {
            emit(EngineStreamEvent.Error("No local model loaded. Pull and load a model in the Models panel first."))
            return@flow
        }

        engineMutex.withLock {
            try {
                // Reset KV cache cleanly before replaying full templated prompt
                runCatching { wrapper.reset() }

                val chatMessages = messages.map { ChatMessage(role = it.role, content = it.content) }.toTypedArray()

                // ALWAYS pass applyChatTemplate().formattedText to generateStreamFlow — QAIRT expects
                // pre-templated text and degenerates on raw user text.
                val templated = wrapper.applyChatTemplate(
                    messages = chatMessages,
                    tools = null,
                    enableThinking = params.enableThinking
                ).getOrThrow()

                val stopArray = params.stopWords.takeIf { it.isNotEmpty() }?.toTypedArray()
                val genConfig = GenerationConfig(
                    maxTokens = params.maxTokens,
                    stopWords = stopArray,
                    stopCount = stopArray?.size ?: 0,
                    samplerConfig = SamplerConfig(
                        temperature = params.temperature,
                        topP = params.topP,
                        topK = params.topK,
                        chatTemplateGrammar = templated.chatTemplateGrammar
                    )
                )

                val hw = HardwareTelemetry.snapshot(appContext)
                val kvLabel = if (spec.kvCacheQ8) MemoryGuardrails.KV_CACHE_Q8_0 else MemoryGuardrails.KV_CACHE_DEFAULT
                var completedEmitted = false

                acceleratorMonitor?.onInferenceStarted(spec.computeUnit)
                try {
                    wrapper.generateStreamFlow(
                        prompt = templated.formattedText,
                        config = genConfig
                    ).collect { result ->
                        when (result) {
                            is LlmStreamResult.Token -> {
                                acceleratorMonitor?.onTokenGenerated()
                                emit(EngineStreamEvent.Token(result.text))
                            }

                            is LlmStreamResult.Completed -> {
                                completedEmitted = true
                                val p = result.profile
                                val metrics = ProfilingMetrics(
                                    ttftMs = p.ttftMs,
                                    prefillTokPerSec = p.prefillSpeed,
                                    decodeTokPerSec = p.decodingSpeed,
                                    promptTokens = p.promptTokens,
                                    generatedTokens = p.generatedTokens,
                                    stopReason = p.stopReason,
                                    activeComputeUnit = spec.computeUnit,
                                    activeRuntime = spec.runtime,
                                    contextLength = spec.contextLength,
                                    kvCacheQuantization = kvLabel,
                                    modelWeightBytes = loadedWeightBytes,
                                    ramUsedMb = hw.usedRamMb,
                                    ramAvailMb = hw.availableRamMb,
                                    ramTotalMb = hw.totalRamMb,
                                    lowMemoryFlag = hw.isLowMemory,
                                    deviceSoc = hw.socModel,
                                    npuFeatureDeclared = true
                                )
                                _lastMetrics.value = metrics
                                emit(EngineStreamEvent.Completed(metrics))
                            }

                            is LlmStreamResult.Error -> {
                                emit(
                                    EngineStreamEvent.Error(
                                        message = result.throwable.message ?: "GenieX generation error",
                                        cause = result.throwable
                                    )
                                )
                            }
                        }
                    }
                } finally {
                    acceleratorMonitor?.onInferenceFinished()
                }

                if (!completedEmitted) {
                    emit(EngineStreamEvent.Completed(_lastMetrics.value))
                }
            } catch (t: Throwable) {
                Log.e(TAG, "Generation stream failed", t)
                emit(EngineStreamEvent.Error(t.message ?: "Generation failed", t))
            }
        }
    }.flowOn(Dispatchers.IO)

    override suspend fun stopGeneration() {
        withContext(Dispatchers.IO) {
            runCatching { llmWrapper?.stopStream() }
        }
    }

    override suspend fun resetContext() {
        withContext(Dispatchers.IO) {
            engineMutex.withLock {
                runCatching { llmWrapper?.reset() }
            }
        }
    }

    fun refreshMemorySnapshot() {
        val hw = HardwareTelemetry.snapshot(appContext)
        _lastMetrics.value = _lastMetrics.value.copy(
            ramUsedMb = hw.usedRamMb,
            ramAvailMb = hw.availableRamMb,
            ramTotalMb = hw.totalRamMb,
            lowMemoryFlag = hw.isLowMemory,
            deviceSoc = hw.socModel
        )
    }

    private fun refreshRamTelemetry(
        runtime: GenieRuntime,
        computeUnit: ComputeUnit,
        contextLength: Int,
        kvLabel: String,
        weightBytes: Long
    ) {
        val hw = HardwareTelemetry.snapshot(appContext)
        _lastMetrics.value = _lastMetrics.value.copy(
            activeRuntime = runtime,
            activeComputeUnit = computeUnit,
            contextLength = contextLength,
            kvCacheQuantization = kvLabel,
            modelWeightBytes = weightBytes,
            ramUsedMb = hw.usedRamMb,
            ramAvailMb = hw.availableRamMb,
            ramTotalMb = hw.totalRamMb,
            lowMemoryFlag = hw.isLowMemory,
            deviceSoc = hw.socModel
        )
    }

    companion object {
        private const val TAG = "GenieXInferenceEngine"
    }
}
