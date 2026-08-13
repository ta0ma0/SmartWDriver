package dev.stend003.smartwdriver.gnss

import android.annotation.SuppressLint
import android.content.Context
import android.location.GnssStatus
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.location.OnNmeaMessageListener
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import dev.stend003.smartwdriver.core.AppState
import dev.stend003.smartwdriver.core.NmeaUtils
import java.util.concurrent.ArrayBlockingQueue

class NmeaSource(context: Context) {

    private val appContext = context.applicationContext
    private val lm = appContext.getSystemService(Context.LOCATION_SERVICE) as LocationManager
    private val thread = HandlerThread("nmea-source").apply { start() }
    private val handler = Handler(thread.looper)

    val sentences = ArrayBlockingQueue<String>(256)

    @Volatile var lastLocation: Location? = null
    @Volatile var satelliteCount = 0
    @Volatile var usedInFixCount = 0

    private val nmeaListener = OnNmeaMessageListener { message, _ ->
        val t = message.trimEnd('\r', '\n')
        if (NmeaUtils.isNmeaSentence(t)) {
            sentences.offer("$t\r\n")
            AppState.setLastSentence(t)
        }
    }

    private val statusCallback = object : GnssStatus.Callback() {
        override fun onSatelliteStatusChanged(status: GnssStatus) {
            var used = 0
            for (i in 0 until status.satelliteCount) {
                if (status.usedInFix(i)) used++
            }
            satelliteCount = status.satelliteCount
            usedInFixCount = used
            AppState.setSatellites(satelliteCount, used)
        }
    }

    private val locListener = object : LocationListener {
        override fun onLocationChanged(location: Location) {
            lastLocation = location
            AppState.setLocation(location)
        }

        override fun onProviderEnabled(provider: String) {}

        override fun onProviderDisabled(provider: String) {}

        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
    }

    @SuppressLint("MissingPermission")
    fun start() {
        try {
            lm.requestLocationUpdates(
                LocationManager.GPS_PROVIDER, 1000L, 0f, locListener, handler.looper
            )
        } catch (e: Exception) {
            AppState.setStatus(AppState.BridgeStatus.ERROR, "GPS provider: ${e.message}")
        }
        try {
            lm.addNmeaListener(nmeaListener, handler)
        } catch (e: Exception) {
            AppState.setStatus(AppState.BridgeStatus.ERROR, "NMEA listener: ${e.message}")
        }
        try {
            lm.registerGnssStatusCallback(statusCallback, handler)
        } catch (e: Exception) {
            AppState.setStatus(AppState.BridgeStatus.ERROR, "GNSS status: ${e.message}")
        }
    }

    fun stop() {
        try {
            lm.removeUpdates(locListener)
        } catch (_: Exception) {}
        try {
            lm.removeNmeaListener(nmeaListener)
        } catch (_: Exception) {}
        try {
            lm.unregisterGnssStatusCallback(statusCallback)
        } catch (_: Exception) {}
        thread.quitSafely()
    }
}
