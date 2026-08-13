# SmartWDriver

Turn your Android phone into a **GPS → BLE NMEA bridge** for the [M5Stack Cardputer](https://shop.m5stack.com/products/m5stack-cardputer-kit-w-m5stamps3) running [Bruce firmware](https://github.com/pr3y/Bruce), and use it for **Wi-Fi wardriving**.

The phone becomes a high-quality GPS receiver: it streams live NMEA sentences over Bluetooth LE to the Cardputer, which drives Bruce's built-in `Wardriving` / `GPS Tracker` apps and writes WiGLE-compatible CSV files to the SD card. No extra GPS module needed.

## Why

- Cardputer (and many ESP32 boards) has no GNSS receiver.
- Phone GPS is excellent — multi-constellation, A-GNSS, fast fix, and it works in weak signal areas.
- One bridge app works with any phone; the Cardputer stays cheap and standalone afterwards.

## Architecture

```
┌──────────────────────── Android phone ────────────────────────┐
│  BridgeService (foreground, wake lock, 1 Hz ticker)            │
│   ├─ NmeaSource: raw NMEA from GPS (OnNmeaMessageListener),    │
│   │   GnssStatus + location updates as fallback                │
│   ├─ SyntheticNmea: 1 Hz $GPRMC/$GPGGA generator               │
│   │   (only when the GPS is unavailable/fixing)                │
│   └─ BleClient: connect, MTU 517, serialized write queue,      │
│       reconnect every 5 s                                      │
└──────────────────────────────┬─────────────────────────────────┘
                               │ BLE GATT (write, ~1 sentence/s)
┌──────────────────────────────▼─────────────────────────────────┐
│  Cardputer · Bruce firmware (patched)                          │
│  BLE_API server ── BruceGPSService: NUS service 6E400001       │
│   RX 6E400002 (write) → GpsBleFifo (4 KB, mutex-protected)     │
│   TX 6E400003 (notify)                                         │
│  GPS Source = BLE → IGpsFeed::read() → TinyGPSPlus             │
│  Wardriving → /BruceWardriving/*_wardriving.csv                │
└────────────────────────────────────────────────────────────────┘
```

## Features

- **Live NMEA streaming** from the phone's GPS over BLE GATT.
- **Synthetic NMEA fallback**: if the GPS has no fix, the app generates a valid 1 Hz `$GPRMC`/`$GPGGA` stream so the Cardputer never hits its "GPS not Found!" timeout and always has a timestamp + fix status.
- **BLE profile presets**:
  - **Bruce GPS (NUS)** — default, service `6e400001-b5a3-f393-e0a9-e50e24dcca9e`, RX `6e400002`, TX `6e400003`.
  - **Bruce CLI** — service `4371ec0b-3d43-49f9-b731-7c72a4a7bb91`, char `d555ed97-bf2a-4f46-b3eb-d1fcdd7325e9`.
  - **Custom** — any service/RX/TX UUIDs.
- **Robust BLE client**: MTU negotiation (517), single-in-flight write queue, automatic reconnect (5 s), empty-packet trimming.
- **Foreground service** with `location|connectedDevice` type, partial wake lock, keep-screen-on.
- **UI**: status screen (service state, bytes sent, GPS satellites), live **Fix card** (coordinates, altitude, speed, heading + compass arrow, accuracy, satellite bar), settings sheet (profile, custom UUIDs), device picker (scans and connects).
- **Offline Desktop Viewer** (`viewer/`) — Tkinter map viewer for wardriving sessions: imports WiGLE CSV into SQLite, OSM/light/dark map themes with tile cache, auto-import from mounted `BruceWardriving/` volumes. See [`viewer/README.md`](viewer/README.md).

## Repository layout

```
SmartWDriver/
├── app/                     # Android app sources (Kotlin + Jetpack Compose)
├── viewer/                  # Offline wardriving map viewer (Python/Tkinter)
├── firmware/
│   ├── bruce.patch          # one-file patch for Bruce firmware
│   ├── src/                 # patched firmware files (mirrored tree)
│   └── README.md            # how to apply the patch and build
├── dist/                    # prebuilt APK (release artifact)
└── README.md
```

## Releases

GitHub releases carry the ready-to-use artifacts:

- `SmartWDriver-<ver>.apk` — installable Android APK.
- `bruce.patch` — firmware patch (same as `firmware/bruce.patch`).
- `bruce-patched-src-<base>.tar.gz` — patched firmware sources as a tarball.

## Requirements

- Android **8.0 (API 26)+**, phone with a GNSS receiver and Bluetooth LE.
- Cardputer with Bruce firmware (patched build for the BLE GPS source).
- To build the app: JDK 17, Android SDK (compileSdk 36), Gradle 8.14+.

## Build (Android app)

```bash
# local.properties must point at the SDK, e.g.
echo "sdk.dir=$HOME/Android/Sdk" > local.properties

./gradlew assembleDebug
# or, if the Gradle wrapper cannot download a distribution:
gradle assembleDebug
```

APK output: `app/build/outputs/apk/debug/app-debug.apk` (already prebuilt in `dist/` for the latest release).

## Install & permissions

```bash
adb install -r dist/SmartWDriver-v0.1.1-alpha.apk

# runtime permissions (Android 12+; BLUETOOTH_SCAN/CONNECT on 12+,
# location on 10+), or grant them in the app UI:
adb shell pm grant dev.stend003.smartwdriver android.permission.ACCESS_FINE_LOCATION
adb shell pm grant dev.stend003.smartwdriver android.permission.ACCESS_COARSE_LOCATION
adb shell pm grant dev.stend003.smartwdriver android.permission.BLUETOOTH_SCAN
adb shell pm grant dev.stend003.smartwdriver android.permission.BLUETOOTH_CONNECT
adb shell pm grant dev.stend003.smartwdriver android.permission.POST_NOTIFICATIONS
```

## Usage

**Phone:**
1. Grant location + Bluetooth permissions (the app asks on first launch).
2. Tap **Start bridge** — the service starts scanning and publishing NMEA.
3. In the device picker, select the Cardputer (advertises as `Bruc`). The phone connects and starts streaming.
4. Keep the phone near a window/outside so it gets a real fix; the UI shows live coordinates, speed, heading and the satellite count in the **Fix** card, plus the total bytes sent.

**Cardputer (patched firmware):**
1. `GPS → Config → GPS Source → BLE` (one-time; enables the BLE server).
2. `GPS → Wardriving → Scan WiFi Networks`.
3. The screen shows "Waiting for BLE GPS data", then live fix/satellite info once the phone connects.
4. Exit to the menu — the dataset is written to `/BruceWardriving/` (WiGLE format) on the SD card.

## Testing

```bash
./gradlew testDebugUnitTest
```

Unit tests cover NMEA parsing/checksums, the synthetic sentence generator (incl. `$` escaping), and fix-state handling.

## Desktop Viewer

The offline wardriving Viewer is isolated in `viewer/`. It imports WiGLE CSV
sessions into `viewer/data/viewer.sqlite3`; source CSV files remain unchanged.
The map tile cache is stored separately in `viewer/data/tiles_cache.sqlite`.
Additional wardriving sessions can be imported from the Viewer menu:
`Файл → Импортировать CSV...`.
At startup it also looks for mounted `BruceWardriving/` volumes and asks
whether newly detected sessions should be imported.
Map styles can be changed from `Вид → Тема карты` without affecting markers
or the data database.

```bash
cd viewer
python -m venv .venv && .venv/bin/pip install .
.venv/bin/smartwdriver-viewer
```

## Firmware patch

The app is designed to work with a small patch to Bruce firmware
(`src/modules/gps/gps_feed.*`, `BruceGPSService`, `GpsMenu` "GPS Source" item).
With it the Cardputer can select the GPS data source:

- **UART** — classic behavior, external GPS module on UART2.
- **BLE** — receive NMEA over BLE from this app.

Everything needed lives in `firmware/` — see [`firmware/README.md`](firmware/README.md).

Without the patch, the app still works with any device exposing a NUS-style serial service (e.g. the stock Bruce CLI service).

## Project structure

```
app/src/main/java/dev/stend003/smartwdriver/
├── MainActivity.kt          # permissions, keep-screen-on, UI host
├── ble/BleClient.kt         # BLE scan/GATT/MTU/write queue/reconnect
├── core/
│   ├── AppState.kt          # shared UI/service state (StateFlow)
│   ├── GattProfiles.kt      # BLE service presets (NUS, Bruce CLI, custom)
│   ├── NmeaUtils.kt         # NMEA checksum/talker helpers
│   └── Settings.kt          # persisted profile/settings
├── gnss/
│   ├── NmeaSource.kt        # real GPS → raw NMEA + GnssStatus
│   └── SyntheticNmea.kt     # fallback 1 Hz RMC/GGA generator
├── service/BridgeService.kt # foreground service, 1 Hz ticker
└── ui/                      # HomeScreen, FixCard, SettingsSheet, DevicePickerSheet
```

## Disclaimer

For authorized security research, network auditing and education only. Wardriving captures network information; check local laws before use and only capture networks you are allowed to probe.
