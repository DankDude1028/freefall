package com.foldharness.app

import com.foldharness.app.harness.ToolCallParser
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ToolCallParserAndBatchTest {

    @Test
    fun parsesMultipleXmlToolCallsIncludingTruncatedStopWordBlock() {
        val raw = """
            Organizing your workspace now.
            <tool_call>{"name":"create_folder","arguments":{"path":"Receipts"}}</tool_call>
            <tool_call>{"name":"move_file","arguments":{"source":"invoice.txt","destination":"Receipts"}}
        """.trimIndent()

        val calls = ToolCallParser.parseAll(raw)
        assertEquals(2, calls.size)
        assertEquals("Organizing your workspace now.", calls[0].preambleText)
        assertEquals("create_folder", calls[0].name)
        assertEquals("Receipts", (calls[0].arguments["path"] as? JsonPrimitive)?.contentOrNull)
        assertEquals("move_file", calls[1].name)
        assertEquals("invoice.txt", (calls[1].arguments["source"] as? JsonPrimitive)?.contentOrNull)
    }

    @Test
    fun parsesFreefallCompactJsonlActionBatch() {
        val raw = """
            {"op":"inspect_screen"}
            {"op":"tap_id","id":7}
            {"op":"type_id","id":8,"text":"Snapdragon NPU"}
        """.trimIndent()

        val calls = ToolCallParser.parseAll(raw)
        assertEquals(3, calls.size)
        assertEquals("inspect_screen", calls[0].name)
        assertEquals("tap_id", calls[1].name)
        assertEquals(7, (calls[1].arguments["id"] as? JsonPrimitive)?.intOrNull)
        assertEquals("type_id", calls[2].name)
        assertEquals("Snapdragon NPU", (calls[2].arguments["text"] as? JsonPrimitive)?.contentOrNull)
    }

    @Test
    fun returnsEmptyListForPlainAssistantResponse() {
        val calls = ToolCallParser.parseAll("Done! I moved your invoice into the Receipts folder.")
        assertTrue(calls.isEmpty())
    }
}
