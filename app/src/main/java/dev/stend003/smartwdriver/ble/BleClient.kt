package dev.stend003.smartwdriver.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import dev.stend003.smartwdriver.core.AppState
import dev.stend003.smartwdriver.core.GattProfile
import dev.stend003.smartwdriver.core.Settings
import java.util.UUID

class BleClient(private val context: Context) {

    companion object {
        private const val TAG = "BleClient"
        private const val RECONNECT_DELAY_MS = 5000L
        private const val WRITE_TIMEOUT_MS = 3000L
        private const val REQUEST_MTU = 517
        private const val MAX_QUEUE = 256
        private val CCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }

    private val handler = Handler(Looper.getMainLooper())
    private val manager =
        context.applicationContext.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager

    @Volatile private var enabled = false
    @Volatile private var connected = false
    @Volatile private var connecting = false
    private var gatt: BluetoothGatt? = null
    private var rxChar: BluetoothGattCharacteristic? = null
    private var profile: GattProfile? = null
    private var mtu = 23

    private var scanCallback: ScanCallback? = null
    private val scanResults = LinkedHashMap<String, AppState.ScannedDevice>()
    @Volatile private var reconnectTask: Runnable? = null
    private var discoveryAttempts = 0
    private var readyNotified = false
    private var connectNotified = false
    private var writeStallCount = 0
    private var lastWriteBytes = 0L
    private var linkProbe: Runnable? = null
    private var linkProbeTimeout: Runnable? = null

    private val connectWatchdog = Runnable {
        Log.w(TAG, "setup watchdog fired (connected=$connectNotified, rx=${rxChar != null}, ready=$readyNotified)")
        if (!enabled || gatt == null) return@Runnable
        if (!connectNotified) {
            // connectGatt never reached CONNECTED within watchdog window -> start over
            Log.w(TAG, "watchdog: connect hung, tearing down and reconnecting")
            teardownAndReconnect()
            return@Runnable
        }
        if (rxChar != null && !readyNotified) {
            // Discovery succeeded but MTU response never came; force ready
            Log.w(TAG, "watchdog: forcing onReady (MTU missing)")
            onReady()
            return@Runnable
        }
        if (rxChar == null) {
            // Still waiting for service discovery; retry it once
            AppState.setStatus(AppState.BridgeStatus.CONNECTING, "Setup slow, retrying discovery…")
            try {
                gatt?.discoverServices()
            } catch (_: Exception) {}
        }
    }

    private fun teardownAndReconnect() {
        if (!enabled) return
        val g = gatt
        gatt = null
        connected = false
        rxChar = null
        writing = false
        writeQueue.clear()
        writeStallCount = 0
        cancelWriteTimeout()
        cancelWatchdog()
        try {
            g?.disconnect()
            g?.close()
        } catch (_: Exception) {}
        scheduleReconnect()
    }

    private class PendingWrite(val data: ByteArray, var offset: Int = 0)

    private val writeQueue = ArrayDeque<PendingWrite>()
    private var writing = false
    private var writeBytes = 0L

    fun startScan(profile: GattProfile) {
        this.profile = profile
        enabled = true
        scanResults.clear()
        handler.post { doStartScan() }
    }

    fun connect(address: String, profile: GattProfile) {
        this.profile = profile
        enabled = true
        handler.post { doConnect(address) }
    }

    fun send(data: ByteArray) {
        handler.post {
            if (!connected) {
                // Silently drop while not fully ready; queue would only grow and stale.
                return@post
            }
            writeQueue.addLast(PendingWrite(data))
            while (writeQueue.size > MAX_QUEUE) writeQueue.removeFirst()
            pumpWrites()
        }
    }

    fun stop() {
        enabled = false
        handler.post {
            cancelReconnect()
            cancelWatchdog()
            cancelLinkProbe()
            stopScan()
            cancelWriteTimeout()
            rxChar = null
            connected = false
            connectNotified = false
            writeStallCount = 0
            lastWriteBytes = 0
            readyNotified = false
            try {
                gatt?.disconnect()
                gatt?.close()
            } catch (_: Exception) {}
            gatt = null
            writeQueue.clear()
            writing = false
        }
    }

    fun isConnected(): Boolean = connected

    private fun doStartScan() {
        if (!enabled) return
        val adapter = manager.adapter ?: return
        val scanner = adapter.bluetoothLeScanner ?: return
        if (scanCallback != null) return
        stopScan()
        AppState.setStatus(AppState.BridgeStatus.SCANNING, "Scanning BLE…")
        scanResults.clear()
        AppState.setScanned(emptyList())
        val callback = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val device = result.device
                val name = device.name ?: ""
                if (name.isBlank() && result.scanRecord?.serviceUuids.isNullOrEmpty()) return
                val addr = device.address
                val entry = AppState.ScannedDevice(
                    name = name,
                    address = addr,
                    rssi = result.rssi
                )
                val prev = scanResults[addr]
                if (prev == null || prev.rssi < entry.rssi) {
                    scanResults[addr] = entry
                    if (scanResults.size > 40) {
                        val it = scanResults.entries.iterator()
                        if (it.hasNext()) {
                            it.next()
                            it.remove()
                        }
                    }
                    AppState.setScanned(scanResults.values.toList())
                }
            }
        }
        scanCallback = callback
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        try {
            scanner.startScan(null, settings, callback)
        } catch (e: Exception) {
            AppState.setStatus(AppState.BridgeStatus.ERROR, "Scan: ${e.message}")
            scanCallback = null
        }
    }

    private fun stopScan() {
        val cb = scanCallback ?: return
        scanCallback = null
        try {
            manager.adapter?.bluetoothLeScanner?.stopScan(cb)
        } catch (_: Exception) {}
    }

    private fun doConnect(address: String) {
        if (!enabled) return
        if (connected && gatt != null) return
        stopScan()
        cancelReconnect()
        connecting = true
        try {
            val adapter = manager.adapter ?: return
            val device = adapter.getRemoteDevice(address)
            AppState.setStatus(AppState.BridgeStatus.CONNECTING, "Connecting to $address…")
            val prev = gatt
            gatt = null
            if (prev != null && !connected) {
                try {
                    prev.disconnect()
                    prev.close()
                } catch (_: Exception) {}
            }
            connected = false
            mtu = 23
            discoveryAttempts = 0
            readyNotified = false
            connectNotified = false
            writeStallCount = 0
            lastWriteBytes = 0
            cancelWatchdog()
            cancelLinkProbe()
            Log.i(TAG, "doConnect($address): creating new gatt (prev closed=${prev != null && !connected})")
            val g = device.connectGatt(context, false, gattCallback)
            gatt = g
            armWatchdog(12000)
            if (g == null) {
                AppState.setStatus(AppState.BridgeStatus.ERROR, "connectGatt failed")
                scheduleReconnect()
            }
        } finally {
            connecting = false
        }
    }

    private fun deviceAddress(g: BluetoothGatt): String =
        try {
            g.device.address
        } catch (e: Exception) {
            "?"
        }

    @SuppressLint("MissingPermission")
    private val gattCallback = object : BluetoothGattCallback() {

        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            when (newState) {
                BluetoothProfile.STATE_CONNECTED -> {
                    if (g !== gatt) {
                        Log.w(TAG, "STALE connection from old gatt instance, closing (me=$g, current=$gatt)")
                        try {
                            g.disconnect()
                            g.close()
                        } catch (_: Exception) {}
                        return
                    }
                    connectNotified = true
                    cancelWatchdog()
                    armWatchdog(12000)
                    Log.i(TAG, "CONNECTED status=$status ${deviceAddress(g)} (gatt==current)")
                    cancelReconnect()
                    // Not fully ready yet: keep connected=false so send()/pumpWrites()
                    // drop NMEA until services are discovered and rxChar is set.
                    AppState.setStatus(AppState.BridgeStatus.CONNECTING, "Discovering services…")
                    try {
                        g.discoverServices()
                    } catch (e: Exception) {
                        AppState.setStatus(AppState.BridgeStatus.ERROR, e.message.orEmpty())
                    }
                }

                BluetoothProfile.STATE_DISCONNECTED -> {
                    if (g !== gatt) {
                        Log.w(TAG, "stale DISCONNECTED from old gatt (ignored)")
                        return
                    }
                    Log.i(TAG, "DISCONNECTED status=$status ${deviceAddress(g)}")
                    connected = false
                    connectNotified = false
                    readyNotified = false
                    rxChar = null
                    writing = false
                    writeQueue.clear()
                    writeStallCount = 0
                    lastWriteBytes = 0
                    cancelWriteTimeout()
                    cancelWatchdog()
                    cancelLinkProbe()
                    if (enabled && !connecting) {
                        AppState.setStatus(
                            AppState.BridgeStatus.CONNECTING, "Disconnected, reconnecting…"
                        )
                        scheduleReconnect()
                    } else if (!enabled) {
                        AppState.setStatus(AppState.BridgeStatus.IDLE, "Stopped")
                    }
                }
            }
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            Log.i(TAG, "onServicesDiscovered status=$status current=${g === gatt}")
            if (g !== gatt) return
            if (status != BluetoothGatt.GATT_SUCCESS) {
                AppState.setStatus(AppState.BridgeStatus.ERROR, "Service discovery failed")
                setupFailed(g)
                return
            }
            val p = profile ?: return
            val service = g.getService(p.serviceUuid)
            if (service == null) {
                // Bruce's NimBLE server may register its services slightly late;
                // retry discovery a bounded number of times before giving up.
                if (discoveryAttempts < 3) {
                    discoveryAttempts++
                    Log.w(
                        TAG,
                        "Service ${p.serviceUuid} not found yet (retry ${discoveryAttempts}/3)"
                    )
                    try {
                        g.discoverServices()
                    } catch (_: Exception) {}
                    return
                }
                AppState.setStatus(
                    AppState.BridgeStatus.ERROR, "Service not found on device"
                )
                setupFailed(g)
                return
            }
            val rx = service.getCharacteristic(p.rxUuid)
            if (rx == null) {
                AppState.setStatus(
                    AppState.BridgeStatus.ERROR, "RX characteristic not found"
                )
                setupFailed(g)
                return
            }
            rxChar = rx
            if (p.txUuid != null) {
                service.getCharacteristic(p.txUuid)?.let { tx ->
                    enableNotify(g, tx)
                }
            }
            try {
                g.requestMtu(REQUEST_MTU)
            } catch (_: Exception) {}
        }

        private fun setupFailed(g: BluetoothGatt) {
            Log.w(TAG, "setupFailed ${deviceAddress(g)}")
            if (!enabled || g !== gatt) return
            connected = false
            connectNotified = false
            readyNotified = false
            rxChar = null
            writing = false
            writeQueue.clear()
            writeStallCount = 0
            lastWriteBytes = 0
            cancelWriteTimeout()
            cancelWatchdog()
            cancelLinkProbe()
            gatt = null
            try {
                g.disconnect()
                g.close()
            } catch (_: Exception) {}
            scheduleReconnect()
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            Log.i(TAG, "onMtuChanged mtu=$mtu status=$status current=${g === gatt}")
            if (g !== gatt) return
            cancelWatchdog()
            if (status == BluetoothGatt.GATT_SUCCESS) {
                this@BleClient.mtu = maxOf(23, mtu)
            }
            onReady()
        }

        override fun onReadRemoteRssi(g: BluetoothGatt, rssi: Int, status: Int) {
            linkProbeTimeout?.let { handler.removeCallbacks(it) }
            linkProbeTimeout = null
            if (g !== gatt) return
            if (status != BluetoothGatt.GATT_SUCCESS) {
                Log.w(TAG, "RSSI probe failed status=$status")
                onWriteFailure()
                return
            }
            Log.d(TAG, "RSSI probe ok rssi=$rssi ${deviceAddress(g)}")
            scheduleLinkProbe(8000)
        }

        override fun onCharacteristicWrite(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            status: Int
        ) {
            writing = false
            cancelWriteTimeout()
            if (status != BluetoothGatt.GATT_SUCCESS) {
                Log.w(TAG, "write failed status=$status ${deviceAddress(g)}")
                onWriteFailure()
                return
            }
            writeStallCount = 0
            AppState.addBytes(writeBytes)
            writeBytes = 0
            pumpWrites()
        }
    }

    private fun enableNotify(g: BluetoothGatt, tx: BluetoothGattCharacteristic) {
        try {
            g.setCharacteristicNotification(tx, true)
            val desc = tx.getDescriptor(CCD) ?: return
            desc.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            @Suppress("DEPRECATION")
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeDescriptor(desc)
            } else {
                g.writeDescriptor(desc)
            }
        } catch (_: Exception) {}
    }

    private fun onReady() {
        if (readyNotified) return
        readyNotified = true
        cancelWatchdog()
        writeStallCount = 0
        Log.i(TAG, "onReady: fully connected (${gatt?.device?.address})")
        cancelReconnect()
        connected = true
        try {
            gatt?.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH)
        } catch (_: Exception) {}
        scheduleLinkProbe(8000)
        AppState.setStatus(AppState.BridgeStatus.CONNECTED, "Connected")
        pumpWrites()
    }

    private fun pumpWrites() {
        if (writing || !connected) return
        val g = gatt ?: return
        val pw = writeQueue.firstOrNull() ?: return
        val chunkLen = maxOf(1, mtu - 3)
        val len = minOf(pw.data.size - pw.offset, chunkLen)
        val chunk = pw.data.copyOfRange(pw.offset, pw.offset + len)
        pw.offset += len
        writeBytes = len.toLong()
        if (pw.offset >= pw.data.size) writeQueue.removeFirst()
        val chr = rxChar ?: run {
            onWriteFailure()
            return
        }
        val ok = try {
            writeChunk(g, chr, chunk)
        } catch (e: Exception) {
            Log.e(TAG, "write error", e)
            false
        }
        if (ok) {
            writing = true
            lastWriteBytes = writeBytes
            armWriteTimeout()
        } else {
            AppState.addBytes(writeBytes)
            writeBytes = 0
            onWriteFailure()
        }
    }

    private fun onWriteFailure() {
        if (!enabled) return
Log.w(TAG, "onWriteFailure (${deviceAddrOrNull()})")
        connected = false
        connectNotified = false
        readyNotified = false
        rxChar = null
        writing = false
        writeQueue.clear()
        writeStallCount = 0
        lastWriteBytes = 0
        cancelWriteTimeout()
        cancelWatchdog()
        cancelLinkProbe()
        val g = gatt
        gatt = null
        AppState.setStatus(AppState.BridgeStatus.CONNECTING, "Link lost, reconnecting…")
        try {
            g?.disconnect()
            g?.close()
        } catch (_: Exception) {}
        scheduleReconnect()
    }

    @Suppress("DEPRECATION", "NewApi")
    private fun writeChunk(
        g: BluetoothGatt,
        chr: BluetoothGattCharacteristic,
        chunk: ByteArray
    ): Boolean {
        return if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(chr, chunk, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) ==
                BluetoothStatusCodes.SUCCESS
        } else {
            chr.value = chunk
            g.writeCharacteristic(chr)
        }
    }

    private var writeTimeout: Runnable? = null

    private fun armWriteTimeout() {
        val r = Runnable {
            Log.w(TAG, "write timeout (stallCount=$writeStallCount)")
            writing = false
            if (writeBytes > 0 && writeBytes == lastWriteBytes) {
                writeStallCount++
                Log.w(TAG, "write stalled ($writeStallCount/3)")
                if (writeStallCount >= 3) {
                    Log.e(TAG, "write stalled too many times, tearing down")
                    onWriteFailure()
                    return@Runnable
                }
            } else {
                writeStallCount = 0
            }
            pumpWrites()
        }
        writeTimeout = r
        handler.postDelayed(r, WRITE_TIMEOUT_MS)
    }

    private fun cancelWriteTimeout() {
        writeTimeout?.let { handler.removeCallbacks(it) }
        writeTimeout = null
    }

    private fun armWatchdog(delayMs: Long) {
        cancelWatchdog()
        handler.postDelayed(connectWatchdog, delayMs)
    }

    private fun cancelWatchdog() {
        handler.removeCallbacks(connectWatchdog)
    }

    private fun scheduleLinkProbe(delayMs: Long = 8000) {
        cancelLinkProbe()
        val g = gatt ?: return
        val r = Runnable {
            linkProbe = null
            if (!enabled || !connected || g !== gatt) return@Runnable
            Log.d(TAG, "sending RSSI probe ${deviceAddress(g)}")
            try {
                if (g.readRemoteRssi()) {
                    val timeout = Runnable {
                        linkProbeTimeout = null
                        Log.e(TAG, "RSSI probe timed out, tearing down")
                        onWriteFailure()
                    }
                    linkProbeTimeout = timeout
                    handler.postDelayed(timeout, 4000)
                } else {
                    Log.w(TAG, "readRemoteRssi returned false")
                    onWriteFailure()
                }
            } catch (e: Exception) {
                Log.e(TAG, "readRemoteRssi error", e)
                onWriteFailure()
            }
        }
        linkProbe = r
        handler.postDelayed(r, delayMs)
    }

    private fun cancelLinkProbe() {
        linkProbe?.let { handler.removeCallbacks(it) }
        linkProbe = null
        linkProbeTimeout?.let { handler.removeCallbacks(it) }
        linkProbeTimeout = null
    }

    override fun toString(): String = "BleClient{gatt=$gatt, connected=$connected, enabled=$enabled}"

    private fun deviceAddrOrNull(): String = gatt?.device?.address ?: "null"

    private fun cancelReconnect() {
        reconnectTask?.let { handler.removeCallbacks(it) }
        reconnectTask = null
    }

    private fun scheduleReconnect() {
        if (!enabled || connected || reconnectTask != null) {
            Log.d(TAG, "scheduleReconnect skipped (enabled=$enabled, connected=$connected, task=${reconnectTask != null})")
            return
        }
        val mac = Settings.deviceMac ?: return
        Log.i(TAG, "scheduleReconnect -> $mac in ${RECONNECT_DELAY_MS}ms")
        val task = Runnable {
            reconnectTask = null
            if (enabled && !connected) {
                if (mac == Settings.deviceMac) {
                    doConnect(mac)
                } else {
                    doStartScan()
                }
            } else {
                Log.d(TAG, "reconnect task: state changed, skip")
            }
        }
        reconnectTask = task
        handler.postDelayed(task, RECONNECT_DELAY_MS)
    }
}
