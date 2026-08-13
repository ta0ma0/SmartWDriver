# Bruce firmware patch — GPS Source over BLE

This directory contains a patch for [Bruce firmware](https://github.com/pr3y/Bruce) that
adds a **BLE GPS source** for the Cardputer: the phone streams live NMEA over Bluetooth LE,
so Bruce's `Wardriving` / `GPS Tracker` apps work without a physical GNSS module.

## Contents

- `bruce.patch` — single-file patch (includes new files).
- `src/` — the patched files as a mirrored tree (the same content as the patch),
  for manual copy-over.

The patch is generated against Bruce base commit:

```
59e83bf Responder to LittleFS
```

## What the patch changes

- New `src/modules/ble_api/services/BruceGPSService.{h,cpp}` — NUS-style GATT server
  (`6E400001-...` / RX `6E400002` / TX `6E400003`) feeding a 4 KB mutex-protected FIFO.
- New `src/modules/gps/gps_feed.{h,cpp}` — `IGpsFeed` abstraction: UART2 feed or BLE feed.
- `GpsMenu` — "GPS Source" item (`UART` / `BLE`).
- Settings (`gpsSource`), BLE API enable on source switch, GPS Tracker / Wardriving
  switched to the feed abstraction.
- Minor WiFi/wifi-common coexistence fixes (BLE + WiFi on no-PSRAM boards).

## Apply

### Option 1 — git apply (recommended)

```bash
git clone https://github.com/pr3y/Bruce.git bruce
cd bruce
git checkout 59e83bf                       # must match the patch base
git apply /path/to/SmartWDriver/firmware/bruce.patch
```

### Option 2 — copy files over

Copy the mirrored tree from `firmware/src/` onto a checkout at `59e83bf`:

```bash
cp -r src/* /path/to/bruce/                # run from this firmware/ directory
```

## Build

```bash
pio run -e m5stack-cardputer
```

Output: `.pio/build/m5stack-cardputer/firmware.bin` (flash with the M5 Burner or
`pio run -t upload`).

## On-device setup

1. Flash the patched firmware.
2. `GPS → Config → GPS Source → BLE` (one-time; selecting BLE enables the BLE API server).
3. Start `GPS → Wardriving → Scan WiFi Networks`.
4. Connect the phone running SmartWDriver (`Device…` → pick the Cardputer,
   advertises as `Bruc`).

The screen shows "Waiting for BLE GPS data", then live fix/satellite info once the
phone connects. Datasets are written to `/BruceWardriving/*_wardriving.csv` (WiGLE format).
