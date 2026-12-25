package com.foldharness.app

import com.foldharness.app.harness.FreefallMemory
import com.foldharness.app.harness.FreefallPlanner
import com.foldharness.app.harness.PlannerMode
import com.foldharness.app.harness.SpeedPreset
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class FreefallMemoryAndPlannerTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun memoryPersistsNotesCommandHistoryAndHudPosition() {
        val file = File(tempFolder.root, "freefall_memory.json")
        val mem1 = FreefallMemory(file)
        mem1.remember("roms_dir", "/storage/emulated/0/Games/ROMs")
        mem1.pushCommand("Look for my ROMs folder")
        mem1.pushCommand("Open that up for me")
        mem1.saveHudPos(42, 180)

        // Reload fresh instance from disk
        val mem2 = FreefallMemory(file)
        val relevant = mem2.relevantNotes("where is my roms folder")
        assertEquals(1, relevant.size)
        assertTrue(relevant.first().contains("Games/ROMs"))
        assertEquals(listOf("Look for my ROMs folder", "Open that up for me"), mem2.getCommandHistory())
        assertEquals(42 to 180, mem2.getHudPos())
        assertTrue(mem2.forget("roms_dir"))
        assertTrue(mem2.relevantNotes("roms").isEmpty())
    }

    @Test
    fun plannerTriggersOnlyOnMultiClauseGoalsInAutoMode() {
        assertFalse(FreefallPlanner.shouldPlan("Open Chrome", PlannerMode.AUTO))
        assertTrue(FreefallPlanner.shouldPlan("Open Chrome", PlannerMode.ALWAYS))
        assertFalse(FreefallPlanner.shouldPlan("Open Chrome, then search, then tap, then save, and finally close", PlannerMode.OFF))

        val complex = "Open Settings, then search for display, then switch to dark mode, and finally go home"
        assertTrue(FreefallPlanner.shouldPlan(complex, PlannerMode.AUTO))

        val steps = FreefallPlanner.parseMilestones("1. Open Settings\n2. Search Display\n3. Enable Dark Mode")
        assertEquals(listOf("Open Settings", "Search Display", "Enable Dark Mode"), steps)
    }

    @Test
    fun speedPresetsCycleFastTurboCareful() {
        assertEquals(SpeedPreset.TURBO, SpeedPreset.FAST.next())
        assertEquals(SpeedPreset.CAREFUL, SpeedPreset.TURBO.next())
        assertEquals(SpeedPreset.FAST, SpeedPreset.CAREFUL.next())
        assertEquals(14, SpeedPreset.TURBO.maxSteps)
    }
}
