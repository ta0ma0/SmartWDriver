#!/usr/bin/env python3
"""Wardriving viewer: WiGLE CSV -> offline HTML map (Leaflet from CDN).

Only Python stdlib. Usage:
    python3 wardriving_viewer.py [data/wardriving_log.csv] [-o map.html] [--no-open]
"""

import argparse
import csv
import json
import sys
import webbrowser
from pathlib import Path

COLS = [
    "MAC", "SSID", "AuthMode", "FirstSeen", "Channel", "Frequency", "RSSI",
    "CurrentLatitude", "CurrentLongitude", "AltitudeMeters", "AccuracyMeters",
    "RCOIs", "MfgrId", "Type",
]


def parse_csv(path: Path) -> list[dict]:
    rows = []
    with path.open(newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        header = None
        for raw in reader:
            if not raw:
                continue
            if raw[0].startswith("WigleWifi"):
                continue
            if header is None:
                header = [c.strip() for c in raw]
                continue
            rec = dict(zip(header, raw))
            rows.append(rec)
    return rows


def to_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def build_data(path: Path) -> tuple[list[dict], list[list[float]]]:
    points = []
    track = []
    last = None
    for rec in parse_csv(path):
        lat = to_float(rec.get("CurrentLatitude"))
        lon = to_float(rec.get("CurrentLongitude"))
        if lat is None or lon is None or (lat == 0.0 and lon == 0.0):
            continue
        rssi = to_float(rec.get("RSSI"), -100)
        channel = rec.get("Channel", "").strip()
        points.append({
            "mac": rec.get("MAC", "").strip(),
            "ssid": rec.get("SSID", "").strip(),
            "auth": rec.get("AuthMode", "").strip().strip("[]"),
            "time": rec.get("FirstSeen", "").strip(),
            "ch": channel,
            "freq": rec.get("Frequency", "").strip(),
            "rssi": rssi,
            "lat": lat,
            "lon": lon,
            "alt": to_float(rec.get("AltitudeMeters")),
            "acc": to_float(rec.get("AccuracyMeters")),
            "type": rec.get("Type", "").strip() or "WIFI",
        })
        pos = [lat, lon]
        if pos != last:
            track.append(pos)
            last = pos
    return points, track


def html_for(points: list[dict], track: list[list[float]], title: str) -> str:
    data_js = json.dumps(points, ensure_ascii=False)
    track_js = json.dumps(track, ensure_ascii=False)
    channels = sorted(
        {p["ch"] for p in points if p["ch"]},
        key=lambda c: int(c) if c.isdigit() else 1 << 30,
    )
    types = sorted({p["type"] for p in points})
    auths = sorted({p["auth"] for p in points if p["auth"]})

    def options(values, placeholder):
        opts = [f'<option value="">{placeholder}</option>']
        opts += [f'<option value="{v}">{v}</option>' for v in values]
        return "".join(opts)

    ch_opts = options(channels, "Все каналы")
    type_opts = options(types, "Все типы")
    auth_opts = options(auths, "Все типы шифрования")

    return TEMPLATE.format(
        title=title,
        data=data_js,
        track=track_js,
        ch_opts=ch_opts,
        type_opts=type_opts,
        auth_opts=auth_opts,
    )


TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css"/>
<style>
  html,body {{ margin:0; height:100%; font-family:system-ui,sans-serif; }}
  #map {{ position:absolute; inset:0; }}
  #panel {{
    position:absolute; top:10px; left:10px; z-index:1000; width:300px;
    background:rgba(255,255,255,.95); border-radius:8px; padding:10px;
    box-shadow:0 1px 6px rgba(0,0,0,.35); font-size:13px;
  }}
  #panel h1 {{ font-size:15px; margin:0 0 8px; }}
  #panel label {{ display:block; margin:6px 0 2px; color:#555; }}
  #panel input, #panel select {{ width:100%; box-sizing:border-box; padding:4px; }}
  #stats {{ margin-top:8px; color:#777; }}
  #legend {{ margin-top:6px; display:flex; gap:8px; flex-wrap:wrap; color:#444; }}
  .dot {{ display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:3px; vertical-align:middle; }}
  .leaflet-popup-content {{ font-size:13px; }}
</style>
</head>
<body>
<div id="map"></div>
<div id="panel">
  <h1>Wardriving</h1>
  <label>Поиск по SSID / MAC</label>
  <input id="f-ssid" type="text" placeholder="например TP-LINK">
  <label>Канал</label>
  <select id="f-ch">{ch_opts}</select>
  <label>Тип</label>
  <select id="f-type">{type_opts}</select>
  <label>Шифрование</label>
  <select id="f-auth">{auth_opts}</select>
  <label><input id="f-heat" type="checkbox"> Тепловая карта по RSSI</label>
  <label><input id="f-track" type="checkbox" checked> Показывать трек</label>
  <div id="stats"></div>
  <div id="legend">
    <span><span class="dot" style="background:#22c55e"></span>&gt;-60</span>
    <span><span class="dot" style="background:#eab308"></span>-60..-80</span>
    <span><span class="dot" style="background:#f97316"></span>-80..-90</span>
    <span><span class="dot" style="background:#ef4444"></span>&lt;-90</span>
  </div>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script src="https://unpkg.com/leaflet.heat@0.2.0/dist/leaflet-heat.js"></script>
<script>
const ALL = {data};
const TRACK = {track};

const map = L.map('map');
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
  attribution: '&copy; OpenStreetMap contributors', maxZoom: 19
}}).addTo(map);

const clusters = L.markerClusterGroup({{
  disableClusteringAtZoom: 17, spiderfyOnMaxZoom: true, showCoverageOnHover: false
}});
const heat = L.heatLayer([], {{
  radius: 20, blur: 15, maxZoom: 17, gradient: {{0.2:'#22c55e',0.4:'#eab308',0.6:'#f97316',1:'#ef4444'}}
}});
const route = L.polyline(TRACK, {{color:'#e11d48', weight:3, opacity:.7}});

function esc(s) {{
  return String(s ?? '').replace(/[&<>"']/g, c => ({{
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
}}

function colorOf(rssi) {{
  if (rssi > -60) return '#22c55e';
  if (rssi > -80) return '#eab308';
  if (rssi > -90) return '#f97316';
  return '#ef4444';
}}

function popupOf(p) {{
  const ssid = p.ssid ? esc(p.ssid) : '<i>скрытая сеть</i>';
  const ch = p.ch ? esc(p.ch) : '—';
  return '<b>' + ssid + '</b>'
    + '<br>MAC: ' + esc(p.mac)
    + '<br>RSSI: ' + p.rssi + ' dBm'
    + '<br>Канал: ' + ch + ' · ' + esc(p.freq) + ' МГц'
    + '<br>Шифр: ' + esc(p.auth || '—')
    + '<br>Время: ' + esc(p.time)
    + '<br>Тип: ' + esc(p.type);
}}

function markerFor(p) {{
  const m = L.circleMarker([p.lat, p.lon], {{
    radius: 6, color: colorOf(p.rssi), weight: 1.5,
    fillColor: colorOf(p.rssi), fillOpacity: .8
  }});
  m.bindPopup(popupOf(p));
  m.on('mouseover', () => m.openPopup());
  m.on('mouseout', () => m.closePopup());
  return m;
}}

function matches(p) {{
  const q = document.getElementById('f-ssid').value.trim().toLowerCase();
  if (q && !p.ssid.toLowerCase().includes(q) && !p.mac.toLowerCase().includes(q)) return false;
  const ch = document.getElementById('f-ch').value;
  if (ch && p.ch !== ch) return false;
  const tp = document.getElementById('f-type').value;
  if (tp && p.type !== tp) return false;
  const au = document.getElementById('f-auth').value;
  if (au && p.auth !== au) return false;
  return true;
}}

function applyFilters() {{
  const visible = ALL.filter(matches);
  clusters.clearLayers();
  for (const p of visible) clusters.addLayer(markerFor(p));
  heat.setLatLngs(visible.map(p => [
    p.lat, p.lon, Math.max(0.05, Math.min(1, (p.rssi + 100) / 60))
  ]));

  const heatOn = document.getElementById('f-heat').checked;
  if (heatOn) {{
    map.removeLayer(clusters);
    if (visible.length) heat.addTo(map);
  }} else {{
    map.removeLayer(heat);
    clusters.addTo(map);
  }}

  const show = document.getElementById('f-track').checked;
  if (show && TRACK.length) route.addTo(map); else map.removeLayer(route);

  document.getElementById('stats').textContent =
    'Показано: ' + visible.length + ' из ' + ALL.length + ' точек';
}}

['f-ssid','f-ch','f-type','f-auth','f-heat','f-track'].forEach(id =>
  document.getElementById(id).addEventListener(
    id === 'f-ssid' ? 'input' : 'change', applyFilters));

applyFilters();
const b = TRACK.length ? TRACK : ALL.map(p => [p.lat, p.lon]);
if (b.length) map.fitBounds(b, {{padding:[50,50]}});
</script>
</body>
</html>
"""


def serve(src: Path, port: int, host: str, open_browser: bool) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] != "/":
                self.send_error(404)
                return
            points, track = build_data(src)
            body = html_for(points, track, f"Wardriving — {src.name}").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            print(f"[{self.log_date_time_string()}] {self.client_address[0]} {fmt % args}")

    srv = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    print(f"Точки: {len(build_data(src)[0])}, обновляются при каждом запросе")
    print(f"Сервер: {url}  (Ctrl+C для остановки)")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено")


def main() -> None:
    ap = argparse.ArgumentParser(description="WiGLE CSV -> HTML карта (или сервер)")
    ap.add_argument("csv", nargs="?", default="data/wardriving_log.csv")
    ap.add_argument("-o", "--output", default="wifi_map.html")
    ap.add_argument("--no-open", action="store_true", help="не открывать браузер")
    ap.add_argument("--serve", nargs="?", const="0", metavar="PORT",
                    help="запустить HTTP-сервер вместо генерации файла (порт)")
    ap.add_argument("--host", default="127.0.0.1", help="адрес для --serve")
    args = ap.parse_args()

    src = Path(args.csv)
    if not src.is_file():
        sys.exit(f"Файл не найден: {src}")

    if args.serve is not None:
        port = int(args.serve or "0")
        if port == 0:
            port = 8000
        serve(src, port, args.host, not args.no_open)
        return

    points, track = build_data(src)
    if not points:
        sys.exit("Нет валидных точек в CSV")

    out = Path(args.output)
    out.write_text(html_for(points, track, f"Wardriving — {src.name}"), encoding="utf-8")
    print(f"Точек: {len(points)}, трек: {len(track)} участков")
    print(f"Создано: {out}")

    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
