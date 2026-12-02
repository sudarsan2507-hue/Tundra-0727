package com.hostlink.client.networking

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/** Cross-implementation vectors: the expected values were produced by the Python server code. */
class HlpCryptoTest {
    private val secret = ByteArray(32) { it.toByte() }
    private val cn = "aa".repeat(16)
    private val sn = "bb".repeat(16)
    private val dev = "00000000-0000-0000-0000-000000000000"

    @Test fun messageKeyMatchesServer() =
        assertEquals(Vectors.MESSAGE_KEY, HlpCrypto.hex(HlpCrypto.messageKey(secret, cn, sn)))

    @Test fun authProofMatchesServer() =
        assertEquals(Vectors.AUTH_PROOF, HlpCrypto.authProof(secret, "1.0", dev, cn, sn))

    @Test fun serverProofMatchesServer() =
        assertEquals(Vectors.SERVER_PROOF, HlpCrypto.serverProof(secret, "1.0", dev, cn, sn))

    @Test fun frameMacVerifiesAndRejectsTampering() {
        val key = HlpCrypto.messageKey(secret, cn, sn)
        val frame = HlpCodec.frame(HlpCodec.body(MessageType.DEVICE_STATUS, JSONObject().put("battery_percent", 50), 1), key)
        assertEquals(50, HlpCodec.decode(frame, key).payload.getInt("battery_percent"))
        val tampered = frame.replace("50", "51")
        val e = assertThrows(HlpException::class.java) { HlpCodec.decode(tampered, key) }
        assertEquals("BAD_MAC", e.code)
    }

    @Test fun pythonFrameDecodes() {
        val key = HlpCrypto.messageKey(secret, cn, sn)
        val m = HlpCodec.decode(Vectors.PY_FRAME, key)
        assertEquals(MessageType.SESSION_REQUEST, m.type)
        assertEquals("alice", m.payload.getString("requested_by"))
    }

    @Test fun replayGuardRejectsReplays() {
        val g = ReplayGuard()
        val m = HlpCodec.decode(HlpCodec.frame(HlpCodec.body(MessageType.ACK, JSONObject(), 5), null), null)
        g.check(m)
        assertThrows(HlpException::class.java) { g.check(m) }
        val old = HlpCodec.decode(HlpCodec.frame(HlpCodec.body(MessageType.ACK, JSONObject(), 9, ts = 0), null), null)
        assertNotEquals("", assertThrows(HlpException::class.java) { g.check(old) }.code)
    }
}
