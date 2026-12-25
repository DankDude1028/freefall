package com.foldharness.app.harness

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject

data class ParsedToolCall(
    val name: String,
    val arguments: JsonObject,
    val rawJson: String,
    val preambleText: String
)

/**
 * Parses structured tool calls emitted by local GenieX models:
 *  1. One or more `<tool_call>{...}</tool_call>` XML blocks (including stop-word truncated final blocks).
 *  2. Compact Freefall-style JSONL action lines (`{"op":"tap_id","id":4}` or `{"name":"list_dir","arguments":{}}`)
 *     for ultra-fast batched multi-step UI/file execution.
 */
object ToolCallParser {
    const val OPEN_TAG = "<tool_call>"
    const val CLOSE_TAG = "</tool_call>"

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    fun parse(rawOutput: String): ParsedToolCall? = parseAll(rawOutput).firstOrNull()

    fun parseAll(rawOutput: String): List<ParsedToolCall> {
        val trimmed = rawOutput.trim()
        if (trimmed.isEmpty()) return emptyList()

        // Mode 1: <tool_call>...</tool_call> blocks (supports 1 or more sequential blocks)
        val firstOpen = trimmed.indexOf(OPEN_TAG)
        if (firstOpen >= 0) {
            val results = mutableListOf<ParsedToolCall>()
            val preamble = trimmed.substring(0, firstOpen).trim()
            var cursor = firstOpen
            while (cursor >= 0 && cursor < trimmed.length) {
                val afterOpen = cursor + OPEN_TAG.length
                val closeIdx = trimmed.indexOf(CLOSE_TAG, startIndex = afterOpen)
                val inner = if (closeIdx >= 0) {
                    trimmed.substring(afterOpen, closeIdx).trim()
                } else {
                    trimmed.substring(afterOpen).trim()
                }
                parseJsonObjectPayload(
                    payload = inner,
                    preambleText = if (results.isEmpty()) preamble else ""
                )?.let { results.add(it) }

                cursor = if (closeIdx >= 0) {
                    trimmed.indexOf(OPEN_TAG, startIndex = closeIdx + CLOSE_TAG.length)
                } else {
                    -1
                }
            }
            if (results.isNotEmpty()) return results
        }

        // Mode 2: Freefall compact JSONL lines (e.g. {"op":"tap_id","id":3} or {"name":"...","arguments":{...}})
        val jsonlCalls = mutableListOf<ParsedToolCall>()
        val preambleLines = mutableListOf<String>()
        trimmed.lineSequence().forEach { rawLine ->
            val line = rawLine.trim().removePrefix("```json").removePrefix("```").trim()
            if (line.startsWith("{") && line.endsWith("}")) {
                val parsed = parseJsonObjectPayload(
                    payload = line,
                    preambleText = if (jsonlCalls.isEmpty()) preambleLines.joinToString("\n").trim() else ""
                )
                if (parsed != null) {
                    jsonlCalls.add(parsed)
                    return@forEach
                }
            }
            if (jsonlCalls.isEmpty() && line.isNotBlank() && !line.startsWith("```")) {
                preambleLines.add(line)
            }
        }
        return jsonlCalls
    }

    private fun parseJsonObjectPayload(payload: String, preambleText: String): ParsedToolCall? {
        if (payload.isEmpty()) return null
        val jsonStart = payload.indexOf('{')
        val jsonEnd = payload.lastIndexOf('}')
        if (jsonStart < 0 || jsonEnd <= jsonStart) return null
        val jsonPayload = payload.substring(jsonStart, jsonEnd + 1)

        val root = runCatching { json.parseToJsonElement(jsonPayload).jsonObject }.getOrNull() ?: return null
        val name = (root["name"] as? JsonPrimitive)?.contentOrNull?.trim()
            ?: (root["tool"] as? JsonPrimitive)?.contentOrNull?.trim()
            ?: (root["op"] as? JsonPrimitive)?.contentOrNull?.trim()
            ?: return null
        if (name.isEmpty()) return null

        val argsElement = root["arguments"] ?: root["args"] ?: root["parameters"]
        val argsObj = when {
            argsElement is JsonObject -> argsElement
            argsElement is JsonPrimitive && argsElement.isString -> {
                runCatching { json.parseToJsonElement(argsElement.content).jsonObject }.getOrNull()
                    ?: buildJsonObject { }
            }
            // Freefall compact flat JSONL format: {"op": "tap_id", "id": 5} -> extract sibling keys as arguments
            root.containsKey("op") -> buildJsonObject {
                root.forEach { (k, v) ->
                    if (k != "op" && k != "name" && k != "tool") {
                        put(k, v)
                    }
                }
            }
            else -> buildJsonObject { }
        }

        return ParsedToolCall(
            name = name,
            arguments = argsObj,
            rawJson = jsonPayload,
            preambleText = preambleText
        )
    }

    fun stripToolTagForDisplay(rawOutput: String): String {
        val openIdx = rawOutput.indexOf(OPEN_TAG)
        return if (openIdx >= 0) rawOutput.substring(0, openIdx).trim() else rawOutput.trim()
    }
}
