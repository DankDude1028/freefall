package com.foldharness.app

import com.foldharness.app.harness.FreefallGauntlet
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class FreefallGauntletTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun allSixOnDeviceGauntletScenariosPass() = runTest {
        val report = FreefallGauntlet.runAll(tempFolder.root)
        assertEquals(6, report.totalCount)
        val failures = report.results.filterNot { it.passed }
        assertTrue(
            "Expected all 6 gauntlet cases to pass, failures: ${failures.joinToString { "${it.id}: ${it.detail}" }}",
            report.allPassed
        )
    }
}
