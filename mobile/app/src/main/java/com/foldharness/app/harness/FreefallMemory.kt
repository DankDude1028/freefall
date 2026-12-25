package com.foldharness.app.harness

import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.File
import java.util.Locale

@Serializable
data class MemoryStoreData(
    val notes: MutableMap<String, String> = mutableMapOf(),
    val commandHistory: MutableList<String> = mutableListOf(),
    val hudPosX: Int? = null,
    val hudPosY: Int? = null
)

/**
 * 1:1 Kotlin port of Freefall's `agent/memory.py` (`~/.freefall/memory.json`).
 * Thread-safe persistent local JSON memory for user notes, last 50 commands, and saved floating HUD coordinates.
 */
class FreefallMemory(
    private val storageFile: File,
    private val enabled: Boolean = true
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val lock = Any()
    private var data = MemoryStoreData()

    init {
        if (enabled) load()
    }

    private fun load() {
        synchronized(lock) {
            if (!storageFile.exists()) return
            runCatching {
                data = json.decodeFromString<MemoryStoreData>(storageFile.readText())
            }
        }
    }

    private fun save() {
        if (!enabled) return
        runCatching {
            storageFile.parentFile?.mkdirs()
            storageFile.writeText(json.encodeToString(data))
        }
    }

    fun remember(key: String, value: String) {
        val k = key.trim().take(64)
        val v = value.trim().take(240)
        if (k.isEmpty() || v.isEmpty()) return
        synchronized(lock) {
            data.notes[k] = v
            save()
        }
    }

    fun forget(key: String): Boolean {
        val target = key.trim().lowercase(Locale.US)
        synchronized(lock) {
            val match = data.notes.keys.firstOrNull { it.lowercase(Locale.US) == target } ?: return false
            data.notes.remove(match)
            save()
            return true
        }
    }

    fun relevantNotes(goal: String, limit: Int = 4): List<String> {
        if (!enabled) return emptyList()
        val tokens = Regex("[a-z0-9]{3,}").findAll(goal.lowercase(Locale.US)).map { it.value }.toSet()
        if (tokens.isEmpty()) return emptyList()
        val snapshot = synchronized(lock) { data.notes.toMap() }
        return snapshot.entries
            .mapNotNull { (k, v) ->
                val hay = "$k $v".lowercase(Locale.US)
                val overlap = tokens.count { hay.contains(it) }
                if (overlap > 0) overlap to "$k: $v" else null
            }
            .sortedByDescending { it.first }
            .take(limit)
            .map { it.second }
    }

    fun pushCommand(cmd: String) {
        val cleaned = cmd.trim()
        if (cleaned.isEmpty()) return
        synchronized(lock) {
            if (data.commandHistory.lastOrNull() != cleaned) {
                data.commandHistory.add(cleaned)
                if (data.commandHistory.size > 50) {
                    data.commandHistory.subList(0, data.commandHistory.size - 50).clear()
                }
                save()
            }
        }
    }

    fun getCommandHistory(): List<String> = synchronized(lock) { data.commandHistory.toList() }

    fun saveHudPos(x: Int, y: Int) {
        synchronized(lock) {
            data = data.copy(hudPosX = x, hudPosY = y)
            save()
        }
    }

    fun getHudPos(): Pair<Int, Int>? = synchronized(lock) {
        val x = data.hudPosX
        val y = data.hudPosY
        if (x != null && y != null) x to y else null
    }
}
