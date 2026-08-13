package dev.stend003.smartwdriver.core

import java.util.UUID

data class GattProfile(
    val serviceUuid: UUID,
    val rxUuid: UUID,
    val txUuid: UUID?
)

object GattProfiles {
    const val PRESET_BRUCE_GPS = 0
    const val PRESET_BRUCE_CLI = 1
    const val PRESET_CUSTOM = 2

    val BRUCE_GPS = GattProfile(
        serviceUuid = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e"),
        rxUuid = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e"),
        txUuid = UUID.fromString("6e400003-b5a3-f393-e0a9-e50e24dcca9e")
    )

    val BRUCE_CLI = GattProfile(
        serviceUuid = UUID.fromString("4371ec0b-3d43-49f9-b731-7c72a4a7bb91"),
        rxUuid = UUID.fromString("d555ed97-bf2a-4f46-b3eb-d1fcdd7325e9"),
        txUuid = null
    )

    fun fromPreset(preset: Int, custom: GattProfile? = null): GattProfile = when (preset) {
        PRESET_BRUCE_CLI -> BRUCE_CLI
        PRESET_CUSTOM -> custom ?: BRUCE_CLI
        else -> BRUCE_GPS
    }

    fun fromSettings(): GattProfile = fromPreset(Settings.preset)
}
