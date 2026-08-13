package dev.stend003.smartwdriver.core

import android.content.Context
import android.content.SharedPreferences

object Settings {

    private const val PREFS = "smartwdriver"
    private const val KEY_MAC = "device_mac"
    private const val KEY_PRESET = "preset"
    private const val KEY_CUSTOM_SVC = "custom_svc"
    private const val KEY_CUSTOM_RX = "custom_rx"
    private const val KEY_CUSTOM_TX = "custom_tx"
    private const val KEY_RECONNECT = "reconnect"
    private const val KEY_KEEP_SCREEN = "keep_screen"

    private var appContext: Context? = null
    @Volatile private var prefs: SharedPreferences? = null

    fun init(context: Context) {
        appContext = context.applicationContext
    }

    private fun sp(): SharedPreferences {
        var p = prefs
        if (p == null) {
            p = appContext!!.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            prefs = p
        }
        return p
    }

    var deviceMac: String?
        get() = sp().getString(KEY_MAC, null)
        set(value) = sp().edit().putString(KEY_MAC, value).apply()

    var preset: Int
        get() = sp().getInt(KEY_PRESET, GattProfiles.PRESET_BRUCE_GPS)
        set(value) = sp().edit().putInt(KEY_PRESET, value).apply()

    var customService: String
        get() = sp().getString(KEY_CUSTOM_SVC, "").orEmpty()
        set(value) = sp().edit().putString(KEY_CUSTOM_SVC, value).apply()

    var customRx: String
        get() = sp().getString(KEY_CUSTOM_RX, "").orEmpty()
        set(value) = sp().edit().putString(KEY_CUSTOM_RX, value).apply()

    var customTx: String
        get() = sp().getString(KEY_CUSTOM_TX, "").orEmpty()
        set(value) = sp().edit().putString(KEY_CUSTOM_TX, value).apply()

    var reconnect: Boolean
        get() = sp().getBoolean(KEY_RECONNECT, true)
        set(value) = sp().edit().putBoolean(KEY_RECONNECT, value).apply()

    var keepScreenOn: Boolean
        get() = sp().getBoolean(KEY_KEEP_SCREEN, false)
        set(value) = sp().edit().putBoolean(KEY_KEEP_SCREEN, value).apply()
}
