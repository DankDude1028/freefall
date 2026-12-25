package com.foldharness.app

import com.foldharness.app.inference.AcceleratorMonitor
import com.foldharness.app.inference.ComputeUnit
import com.foldharness.app.inference.InferencePhase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AcceleratorMonitorTest {

    @Test
    fun parsesQualcommKgslGpuSysfsFormats() {
        assertEquals(47, AcceleratorMonitor.parseGpuBusyPercentageText(" 47 % \n"))
        assertEquals(100, AcceleratorMonitor.parseGpuBusyPercentageText("120%"))
        assertEquals(70, AcceleratorMonitor.parseGpuBusyPairText("350000 500000"))
        assertEquals(0, AcceleratorMonitor.parseGpuBusyPairText("0 0"))
    }

    @Test
    fun tracksNpuAndGpuPercentagesAcrossPrefillDecodeAndIdle() {
        val monitor = AcceleratorMonitor(context = null)

        // Idle baseline
        monitor.sampleOnce()
        assertEquals(InferencePhase.IDLE, monitor.snapshot.value.activePhase)
        assertEquals(0, monitor.snapshot.value.npuPercent)

        // Active NPU prefill -> NPU spikes high, GPU stays low
        monitor.onInferenceStarted(ComputeUnit.NPU)
        assertEquals(InferencePhase.PREFILL, monitor.snapshot.value.activePhase)
        assertTrue("Expected NPU >= 85% on prefill, got ${monitor.snapshot.value.npuPercent}", monitor.snapshot.value.npuPercent >= 85)
        assertTrue("Expected GPU <= 15% during NPU prefill", monitor.snapshot.value.gpuPercent <= 15)

        // Token decode on NPU
        repeat(4) { monitor.onTokenGenerated() }
        monitor.sampleOnce()
        assertEquals(InferencePhase.DECODE, monitor.snapshot.value.activePhase)
        assertTrue("Expected NPU >= 60% during NPU decode", monitor.snapshot.value.npuPercent >= 60)

        // Switch to GPU compute unit -> GPU spikes, NPU drops to 0
        monitor.onInferenceStarted(ComputeUnit.GPU)
        assertEquals(0, monitor.snapshot.value.npuPercent)
        assertTrue("Expected GPU >= 85% during GPU prefill", monitor.snapshot.value.gpuPercent >= 85)

        // Finished -> returns to IDLE
        monitor.onInferenceFinished()
        assertEquals(InferencePhase.IDLE, monitor.snapshot.value.activePhase)
        assertEquals(0, monitor.snapshot.value.npuPercent)
    }
}
