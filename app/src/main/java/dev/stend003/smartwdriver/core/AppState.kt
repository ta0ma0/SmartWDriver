package dev.stend003.smartwdriver.core

import android.location.Location
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

object AppState {

    enum class BridgeStatus { IDLE, SCANNING, CONNECTING, CONNECTED, ERROR }

    data class ScannedDevice(val name: String, val address: String, val rssi: Int)

    private val _status = MutableStateFlow(BridgeStatus.IDLE)
    val status: StateFlow<BridgeStatus> = _status.asStateFlow()

    private val _statusMessage = MutableStateFlow("")
    val statusMessage: StateFlow<String> = _statusMessage.asStateFlow()

    private val _connectedDevice = MutableStateFlow<String?>(null)
    val connectedDevice: StateFlow<String?> = _connectedDevice.asStateFlow()

    private val _scannedDevices = MutableStateFlow<List<ScannedDevice>>(emptyList())
    val scannedDevices: StateFlow<List<ScannedDevice>> = _scannedDevices.asStateFlow()

    private val _satellites = MutableStateFlow(0)
    val satellites: StateFlow<Int> = _satellites.asStateFlow()

    private val _usedInFix = MutableStateFlow(0)
    val usedInFix: StateFlow<Int> = _usedInFix.asStateFlow()

    private val _hasFix = MutableStateFlow(false)
    val hasFix: StateFlow<Boolean> = _hasFix.asStateFlow()

    private val _synthetic = MutableStateFlow(false)
    val synthetic: StateFlow<Boolean> = _synthetic.asStateFlow()

    private val _lastLocation = MutableStateFlow<Location?>(null)
    val lastLocation: StateFlow<Location?> = _lastLocation.asStateFlow()

    private val _bytesSent = MutableStateFlow(0L)
    val bytesSent: StateFlow<Long> = _bytesSent.asStateFlow()

    private val _lastSentence = MutableStateFlow("")
    val lastSentence: StateFlow<String> = _lastSentence.asStateFlow()

    private val _keepScreenOn = MutableStateFlow(false)
    val keepScreenOn: StateFlow<Boolean> = _keepScreenOn.asStateFlow()

    fun setKeepScreenOn(value: Boolean) {
        _keepScreenOn.value = value
    }

    fun setStatus(value: BridgeStatus, message: String = "") {
        _status.value = value
        _statusMessage.value = message
        if (value != BridgeStatus.CONNECTED && value != BridgeStatus.SCANNING) {
            _connectedDevice.value = null
        }
    }

    fun setConnected(address: String) {
        _connectedDevice.value = address
    }

    fun setScanned(devices: List<ScannedDevice>) {
        _scannedDevices.value = devices
    }

    fun setSatellites(total: Int, used: Int) {
        _satellites.value = total
        _usedInFix.value = used
        _hasFix.value = used > 0
    }

    fun setLocation(location: Location?) {
        _lastLocation.value = location
    }

    fun setSynthetic(value: Boolean) {
        _synthetic.value = value
    }

    fun addBytes(n: Long) {
        _bytesSent.value += n
    }

    fun setLastSentence(value: String) {
        _lastSentence.value = value
    }
}
