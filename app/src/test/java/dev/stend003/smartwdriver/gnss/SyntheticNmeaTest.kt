package dev.stend003.smartwdriver.gnss

import dev.stend003.smartwdriver.core.NmeaUtils
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SyntheticNmeaTest {

    private val now = 1_700_000_000_000L

    private fun fix(lat: Double, lon: Double, t: Long) = FixState(
        lat = lat, lon = lon,
        speedMps = 12.0f, bearingDeg = 90.0f, altitude = 55.0,
        timeMillis = t
    )

    @Test
    fun validFix_generatesAAndFix1() {
        val lines = SyntheticNmea.build(now, fix(48.1173, 11.5167, now), 8, true)
        assertEquals(2, lines.size)
        val rmc = lines[0]
        val gga = lines[1]
        assertTrue(rmc.startsWith("\$GPRMC"))
        assertTrue(rmc.contains(",A,"))
        assertTrue(gga.startsWith("\$GPGGA"))
        assertTrue(gga.contains(",1,"))
        assertTrue(NmeaUtils.checksumOk(rmc))
        assertTrue(NmeaUtils.checksumOk(gga))
    }

    @Test
    fun staleFix_generatesVAndQuality0() {
        val lines = SyntheticNmea.build(now, fix(48.1173, 11.5167, now - 60_000L), 8, true)
        assertTrue(lines[0].contains(",V,"))
        assertTrue(lines[1].contains(",0,"))
    }

    @Test
    fun noFix_zeroCoords() {
        val lines = SyntheticNmea.build(now, fix(48.1173, 11.5167, now), 0, false)
        assertTrue(lines[0].contains(",V,"))
        assertTrue(lines[1].contains(",0,0,"))
        assertTrue(lines[1].contains("0000.0000"))
    }

    @Test
    fun noLocation_atAll() {
        val lines = SyntheticNmea.build(now, null, 0, false)
        assertTrue(lines[0].contains(",V,"))
        assertTrue(lines[1].contains("0000.0000"))
    }
}
