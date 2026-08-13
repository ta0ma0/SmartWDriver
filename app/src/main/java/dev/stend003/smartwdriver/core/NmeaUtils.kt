package dev.stend003.smartwdriver.core

import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

object NmeaUtils {

    fun isNmeaSentence(line: String): Boolean {
        val t = line.trimEnd('\r', '\n')
        if (t.length < 7 || !t.startsWith("$")) return false
        val star = t.indexOf('*')
        if (star < 4) return false
        if (t.length - star - 1 != 2) return false
        return checksumOk(t)
    }

    fun checksumOk(sentence: String): Boolean {
        val star = sentence.indexOf('*')
        if (star < 2) return false
        val body = sentence.substring(1, star)
        val given = sentence.substring(star + 1).trim().uppercase(Locale.US)
        if (given.length != 2) return false
        val calc = body.fold(0) { acc, c -> acc xor c.code } and 0xFF
        return given == calc.toString(16).uppercase(Locale.US).padStart(2, '0')
    }

    fun frame(body: String): String {
        val calc = body.fold(0) { acc, c -> acc xor c.code } and 0xFF
        return "$$body*${calc.toString(16).uppercase(Locale.US).padStart(2, '0')}\r\n"
    }

    fun latNmea(lat: Double): Pair<String, Char> {
        val hemi = if (lat >= 0) 'N' else 'S'
        val a = Math.abs(lat)
        val deg = Math.floor(a).toInt()
        val min = (a - deg) * 60.0
        return String.format(Locale.US, "%02d%07.4f", deg, min) to hemi
    }

    fun lonNmea(lon: Double): Pair<String, Char> {
        val hemi = if (lon >= 0) 'E' else 'W'
        val a = Math.abs(lon)
        val deg = Math.floor(a).toInt()
        val min = (a - deg) * 60.0
        return String.format(Locale.US, "%03d%07.4f", deg, min) to hemi
    }

    fun utcTime(epochMillis: Long): String {
        val cal = Calendar.getInstance(UTC).apply { timeInMillis = epochMillis }
        return String.format(
            Locale.US, "%02d%02d%02d.%02d",
            cal.get(Calendar.HOUR_OF_DAY),
            cal.get(Calendar.MINUTE),
            cal.get(Calendar.SECOND),
            cal.get(Calendar.MILLISECOND) / 10
        )
    }

    fun utcDate(epochMillis: Long): String {
        val cal = Calendar.getInstance(UTC).apply { timeInMillis = epochMillis }
        return String.format(
            Locale.US, "%02d%02d%02d",
            cal.get(Calendar.DAY_OF_MONTH),
            cal.get(Calendar.MONTH) + 1,
            cal.get(Calendar.YEAR) % 100
        )
    }

    fun fmt(v: Double, dec: Int = 1): String = String.format(Locale.US, "%.${dec}f", v)

    private val UTC: TimeZone = TimeZone.getTimeZone("UTC")
}
