package dev.stend003.smartwdriver.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NmeaUtilsTest {

    @Test
    fun checksumRoundTrip() {
        val body = "GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W"
        val line = NmeaUtils.frame(body)
        assertTrue(line.startsWith("\$GPRMC,"))
        assertTrue(line.endsWith("\r\n"))
        assertTrue(NmeaUtils.isNmeaSentence(line))
        assertTrue(NmeaUtils.checksumOk(line))
    }

    @Test
    fun checksumOk_rejectsBad() {
        assertFalse(NmeaUtils.checksumOk("\$GPRMC,123519,A*00"))
    }

    @Test
    fun isNmeaSentence_rejectsGarbage() {
        assertFalse(NmeaUtils.isNmeaSentence("hello world"))
        assertFalse(NmeaUtils.isNmeaSentence("\$XX"))
    }

    @Test
    fun latNmea_north() {
        val (v, h) = NmeaUtils.latNmea(48.1173)
        assertEquals('N', h)
        assertEquals("4807.0380", v)
    }

    @Test
    fun latNmea_south() {
        val (_, h) = NmeaUtils.latNmea(-33.85)
        assertEquals('S', h)
    }

    @Test
    fun lonNmea_eastWest() {
        val (e, eh) = NmeaUtils.lonNmea(11.5167)
        assertEquals('E', eh)
        assertEquals("01131.0020", e)
        val (_, wh) = NmeaUtils.lonNmea(-122.4)
        assertEquals('W', wh)
    }

    @Test
    fun utcTime_zero() {
        // 1970-01-01 00:00:00 UTC
        assertEquals("000000.00", NmeaUtils.utcTime(0L))
    }

    @Test
    fun utcDate_zero() {
        assertEquals("010170", NmeaUtils.utcDate(0L))
    }
}
