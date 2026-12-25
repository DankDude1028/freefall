package com.foldharness.app.inference

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.atomic.AtomicBoolean

data class RemoteBrainConfig(
    val enabled: Boolean = false,
    val baseUrl: String = "http://192.168.1.100:8080/v1",
    val modelId: String = "gemma-4-E4B-it",
    val apiKey: String = ""
)

/**
 * Optional OpenAI-compatible SSE streaming [InferenceEngine] so Freefall Mobile can optionally
 * connect over LAN Wi-Fi to the user's Windows PC Freefall `llama-server` (RTX 4070 Ti Gemma 4 E4B)
 * or any OpenAI-compatible cloud/local endpoint — while defaulting 100% locally to the SM8850 Hexagon NPU.
 */
class RemoteOpenAiInferenceEngine(
    private val configProvider: () -> RemoteBrainConfig
) : InferenceEngine {

    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val stopFlag = AtomicBoolean(false)

    private val _status = MutableStateFlow<EngineStatus>(EngineStatus.Idle)
    override val status: StateFlow<EngineStatus> = _status.asStateFlow()

    private val _lastMetrics = MutableStateFlow(ProfilingMetrics())
    override val lastMetrics: StateFlow<ProfilingMetrics> = _lastMetrics.asStateFlow()

    override suspend fun ensureInitialized(context: Context): Result<Unit> = Result.success(Unit)
    override fun pullModel(request: ModelPullRequest): Flow<DownloadProgressEvent> = flow {}
    override fun importLocalGguf(localPath: String, displayName: String): Flow<DownloadProgressEvent> = flow {}
    override suspend fun listDownloadedModels(): List<String> = emptyList()
    override suspend fun removeModel(modelName: String): Boolean = false
    override suspend fun loadModel(spec: ModelLoadSpec): Result<Unit> = Result.success(Unit)
    override suspend fun unloadModel() = Unit

    override suspend fun stopGeneration() {
        stopFlag.set(true)
    }

    override suspend fun resetContext() = Unit

    override fun generateStream(
        messages: List<InferenceMessage>,
        params: GenerationParams
    ): Flow<EngineStreamEvent> = flow {
        val cfg = configProvider()
        val endpoint = cfg.baseUrl.trimEnd('/') + "/chat/completions"
        stopFlag.set(false)
        val startMs = System.currentTimeMillis()
        var firstTokenMs = 0L
        var tokens = 0

        var conn: HttpURLConnection? = null
        try {
            val payload = buildJsonObject {
                put("model", cfg.modelId.ifBlank { "default" })
                put("stream", true)
                put("temperature", params.temperature.toDouble())
                put("max_tokens", params.maxTokens)
                if (params.stopWords.isNotEmpty()) {
                    put("stop", buildJsonArray { params.stopWords.forEach { add(JsonPrimitive(it)) } })
                }
                put("messages", buildJsonArray {
                    messages.forEach { m ->
                        add(buildJsonObject {
                            put("role", m.role)
                            put("content", m.content)
                        })
                    }
                })
            }.toString()

            conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 8_000
                readTimeout = 45_000
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("Accept", "text/event-stream")
                if (cfg.apiKey.isNotBlank()) {
                    setRequestProperty("Authorization", "Bearer ${cfg.apiKey.trim()}")
                }
            }

            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                writer.write(payload)
                writer.flush()
            }

            val code = conn.responseCode
            if (code !in 200..299) {
                val errBody = runCatching {
                    conn.errorStream?.bufferedReader()?.readText().orEmpty().take(240)
                }.getOrDefault("")
                emit(EngineStreamEvent.Error("Remote Brain HTTP $code: ${errBody.ifBlank { conn.responseMessage }}"))
                return@flow
            }

            BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8)).use { reader ->
                var line: String?
                while (!stopFlag.get()) {
                    line = reader.readLine() ?: break
                    val trimmed = line.trim()
                    if (!trimmed.startsWith("data:")) continue
                    val data = trimmed.removePrefix("data:").trim()
                    if (data == "[DONE]") break
                    val delta = parseSseDelta(data)
                    if (!delta.isNullOrEmpty()) {
                        if (firstTokenMs == 0L) firstTokenMs = System.currentTimeMillis()
                        tokens++
                        emit(EngineStreamEvent.Token(delta))
                    }
                }
            }

            val elapsedSec = ((System.currentTimeMillis() - (if (firstTokenMs > 0) firstTokenMs else startMs))
                .coerceAtLeast(1L)) / 1000.0
            val metrics = ProfilingMetrics(
                decodeTokPerSec = if (tokens > 0) tokens / elapsedSec else 0.0,
                generatedTokens = tokens.toLong(),
                activeComputeUnit = ComputeUnit.GPU,
                activeRuntime = GenieRuntime.LLAMA_CPP
            )
            _lastMetrics.value = metrics
            emit(EngineStreamEvent.Completed(metrics))
        } catch (err: Exception) {
            emit(EngineStreamEvent.Error("PC/Remote Bridge error: ${err.message ?: err.javaClass.simpleName}"))
        } finally {
            conn?.disconnect()
        }
    }.flowOn(Dispatchers.IO)

    fun parseSseDelta(dataJson: String): String? {
        return runCatching {
            val root = json.parseToJsonElement(dataJson).jsonObject
            val choices = root["choices"] as? JsonArray ?: return@runCatching null
            val first = choices.firstOrNull()?.jsonObject ?: return@runCatching null
            val delta = first["delta"] as? JsonObject
            (delta?.get("content") as? JsonPrimitive)?.contentOrNull
                ?: ((first["message"] as? JsonObject)?.get("content") as? JsonPrimitive)?.contentOrNull
        }.getOrNull()
    }
}
