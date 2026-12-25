package com.foldharness.app

import com.foldharness.app.inference.MemoryGuardrails
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MemoryGuardrailsTest {

    @Test
    fun smallTierModelsAllow16kContextWith8192Default() {
        val threeGb = (3.0 * MemoryGuardrails.BYTES_PER_GB).toLong()
        val policy = MemoryGuardrails.policyForWeightBytes(threeGb)

        assertEquals(2048, policy.minTokens)
        assertEquals(16384, policy.maxTokens)
        assertEquals(8192, policy.defaultTokens)
        assertFalse(policy.enableQ8KvCache)
        assertEquals(MemoryGuardrails.KV_CACHE_DEFAULT, policy.kvCacheQuantization)
        assertFalse(policy.exceedsSafeCap)
    }

    @Test
    fun largeTierModelsCapAt8192With4096DefaultAndQ8KvCache() {
        val fourPointSixGb = (4.6 * MemoryGuardrails.BYTES_PER_GB).toLong()
        val policy = MemoryGuardrails.policyForWeightBytes(fourPointSixGb)

        assertEquals(2048, policy.minTokens)
        assertEquals(8192, policy.maxTokens)
        assertEquals(4096, policy.defaultTokens)
        assertTrue(policy.enableQ8KvCache)
        assertEquals(MemoryGuardrails.KV_CACHE_Q8_0, policy.kvCacheQuantization)
        assertFalse(policy.exceedsSafeCap)
        assertEquals(8192, policy.clamp(16384))
    }

    @Test
    fun weightsOver5Point5GbTriggerSafeCapConfirmation() {
        val sixGb = (6.0 * MemoryGuardrails.BYTES_PER_GB).toLong()
        val policy = MemoryGuardrails.policyForWeightBytes(sixGb)

        assertTrue(policy.exceedsSafeCap)
        assertTrue(policy.enableQ8KvCache)
        assertEquals(8192, policy.maxTokens)
    }
}
