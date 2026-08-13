package dev.stend003.smartwdriver.gnss

import dev.stend003.smartwdriver.core.NmeaUtils

data class FixState(
    val lat: Double,
    val lon: Double,
    val speedMps: Float,
    val bearingDeg: Float,
    val altitude: Double,
    val timeMillis: Long
)

object SyntheticNmea {

    fun build(nowMillis: Long, fix: FixState?, satsUsed: Int, hasFix: Boolean): List<String> {
        val fresh = fix != null && (nowMillis - fix.timeMillis) < FRESH_MS
        val valid = fresh && hasFix && fix.lat != 0.0 && fix.lon != 0.0

        val (lat, latH) = if (valid) NmeaUtils.latNmea(fix.lat) else ZERO_LAT to 'N'
        val (lon, lonH) = if (valid) NmeaUtils.lonNmea(fix.lon) else ZERO_LON to 'E'

        val time = NmeaUtils.utcTime(nowMillis)
        val date = NmeaUtils.utcDate(nowMillis)
        val status = if (valid) "A" else "V"
        val speed = if (valid) fix.speedMps * KNOTS else 0f
        val course = if (valid) fix.bearingDeg else 0f
        val alt = if (valid) fix.altitude else 0.0
        val qual = if (valid) 1 else 0
        val sats = if (valid) maxOf(satsUsed, 3) else 0
        val hdop = if (valid) "1.0" else "99.0"

        val rmc = NmeaUtils.frame(
            "GPRMC,$time,$status,$lat,$latH,$lon,$lonH," +
                "${NmeaUtils.fmt(speed.toDouble())},${NmeaUtils.fmt(course.toDouble())},$date,,,"
        )
        val gga = NmeaUtils.frame(
            "GPGGA,$time,$lat,$latH,$lon,$lonH,$qual,$sats,$hdop," +
                "${NmeaUtils.fmt(alt)},M,,M,,"
        )
        return listOf(rmc, gga)
    }

    private const val ZERO_LAT = "0000.0000"
    private const val ZERO_LON = "00000.0000"
    private const val KNOTS = 1.943844f
    private const val FRESH_MS = 10_000L
}
