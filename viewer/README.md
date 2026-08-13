# SmartWDriver Viewer

Offline desktop viewer for WiGLE-compatible wardriving CSV files.

## Run From A Checkout

```bash
cd viewer
python -m venv .venv
.venv/bin/pip install .
.venv/bin/smartwdriver-viewer
```

The Viewer stores its databases in `viewer/data/` and imports
`*_wardriving.csv` files automatically.

Use `Файл -> Импортировать CSV...` to add one or more wardriving sessions
without restarting the application. Imported files are copied into
`viewer/data/` and then indexed by SQLite.

At startup the Viewer also checks mounted volumes for `BruceWardriving/`.
If new CSV files are found, it asks whether to import them. The optional
Linux `lsusb` VID/PID hint is `303a:1001`, but filesystem discovery does not
depend on that identifier.

## Install As A Package

```bash
cd viewer
python -m venv .venv
.venv/bin/pip install .
# the `smartwdriver-viewer` console script is now available
.venv/bin/smartwdriver-viewer
```

The SQLite database stores imported observations and source-file checksums.
Original CSV files are never modified.

Map styles are available under `Вид -> Тема карты`: standard OSM, light and
dark. Tile cache entries are separated by tile-server URL.
