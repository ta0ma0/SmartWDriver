package dev.stend003.smartwdriver.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import dev.stend003.smartwdriver.MainActivity
import dev.stend003.smartwdriver.R
import dev.stend003.smartwdriver.core.AppState
import dev.stend003.smartwdriver.core.GattProfiles
import dev.stend003.smartwdriver.core.Settings
import dev.stend003.smartwdriver.ble.BleClient
import dev.stend003.smartwdriver.gnss.FixState
import dev.stend003.smartwdriver.gnss.NmeaSource
import dev.stend003.smartwdriver.gnss.SyntheticNmea
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class BridgeService : Service() {

    companion object {
        private const val CHANNEL_ID = "bridge_service"
        private const val NOTIFICATION_ID = 1
        private const val TICK_MS = 1000L
        private const val MAX_SENTENCES_PER_TICK = 16
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var tickerJob: Job? = null
    private var nmea: NmeaSource? = null
    private var ble: BleClient? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        Settings.init(this)
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (hasPermissions()) {
            startBridge()
        } else {
            AppState.setStatus(
                AppState.BridgeStatus.ERROR, "Permissions missing"
            )
            stopSelf()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        stopBridge()
        super.onDestroy()
    }

    private fun hasPermissions(): Boolean {
        val fine = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        val scan = if (Build.VERSION.SDK_INT >= 31) {
            checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) ==
                PackageManager.PERMISSION_GRANTED
        } else true
        val connect = if (Build.VERSION.SDK_INT >= 31) {
            checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) ==
                PackageManager.PERMISSION_GRANTED
        } else true
        return fine && scan && connect
    }

    private fun startBridge() {
        if (tickerJob != null) return

        val pm = getSystemService(POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK, "SmartWDriver::bridge"
        ).apply { acquire() }

        startAsForeground()

        val source = NmeaSource(this)
        source.start()
        nmea = source

        val client = BleClient(this)
        ble = client

        val profile = GattProfiles.fromSettings()
        val mac = Settings.deviceMac
        if (mac != null) {
            client.connect(mac, profile)
        } else {
            client.startScan(profile)
        }

        tickerJob = scope.launch {
            while (isActive) {
                tick()
                delay(TICK_MS)
            }
        }
    }

    private fun tick() {
        val source = nmea ?: return
        val client = ble ?: return
        val now = System.currentTimeMillis()
        val lines = ArrayList<String>(MAX_SENTENCES_PER_TICK)
        while (lines.size < MAX_SENTENCES_PER_TICK) {
            val s = source.sentences.poll() ?: break
            lines.add(s)
        }
        if (lines.isNotEmpty()) {
            AppState.setSynthetic(false)
            for (l in lines) client.send(l.toByteArray())
        } else {
            AppState.setSynthetic(true)
            val loc = source.lastLocation
            val fix = loc?.let {
                FixState(
                    lat = it.latitude,
                    lon = it.longitude,
                    speedMps = if (it.hasSpeed()) it.speed else 0f,
                    bearingDeg = if (it.hasBearing()) it.bearing else 0f,
                    altitude = if (it.hasAltitude()) it.altitude else 0.0,
                    timeMillis = it.time
                )
            }
            val synthetic = SyntheticNmea.build(now, fix, source.usedInFixCount, AppState.hasFix.value)
            for (l in synthetic) client.send(l.toByteArray())
        }
    }

    private fun stopBridge() {
        tickerJob?.cancel()
        tickerJob = null
        nmea?.stop()
        nmea = null
        ble?.stop()
        ble = null
        try {
            wakeLock?.release()
        } catch (_: Exception) {}
        wakeLock = null
        AppState.setStatus(AppState.BridgeStatus.IDLE, "Stopped")
        scope.cancel()
    }

    private fun startAsForeground() {
        val intent = Intent(this, MainActivity::class.java)
        val pi = PendingIntent.getActivity(
            this, 0, intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification: Notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle(getString(R.string.notification_title))
            .setContentText(getString(R.string.notification_text_idle))
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(pi)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(
                NOTIFICATION_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION or
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun createChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.channel_service),
            NotificationManager.IMPORTANCE_LOW
        )
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(channel)
    }
}
