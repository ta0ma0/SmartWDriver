#!/usr/bin/env python3
"""Offline wardriving map GUI."""

import io
import math
import os
import shutil
import sqlite3
import sys
import time
import tkinter as tk
from collections import Counter, defaultdict
from tkinter import filedialog, messagebox
from tkinter import font as tkfont
from tkinter import ttk
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import PIL
from PIL import Image, ImageTk
from tkintermapview import TkinterMapView
from tkintermapview.utility_functions import decimal_to_osm, osm_to_decimal
from . import __version__
from .database import ViewerDatabase
from .device import find_wardriving_files

VIEWER_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = VIEWER_DIR / "data"
DATABASE_PATH = DATA_DIR / "viewer.sqlite3"
TILE_CACHE_DB = DATA_DIR / "tiles_cache.sqlite"
VOLUME_SCAN_TIMEOUT = float(os.environ.get("SMARTWDRIVER_SCAN_TIMEOUT", "8.0"))
MAP_THEMES = {
    "standard": ("Стандартная OSM", "https://tile.openstreetmap.org/{z}/{x}/{y}.png"),
    "light": ("Светлая", "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"),
    "dark": ("Тёмная", "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png"),
}
GPS_ALLOWED_BOUNDS = (63.89, 63.96, 38.03, 38.115)
GPS_MAX_SPEED_KMH = 180.0
MAC_LOCATION_RADIUS_M = 150.0

MAX_MARKERS = 1500
CLUSTER_COLOR_CIRCLE = "#1D4ED8"    # цвет кластер-маркера (счётчик точек)
CLUSTER_COLOR_OUTSIDE = "#3B82F6"
SPIDER_GROUP_RADIUS_PX = 90  # экранный радиус конфликтующих точек
SPIDER_RING_RADIUS_PX = 200
SPIDER_RING_STEP_PX = 120
SPIDER_LINE_COLOR = "#94A3B8"
LABEL_FONT = ("Helvetica", 9, "bold")
LABEL_TEXT_COLORS = {
    "OPEN": "#15803D",
    "WEP": "#C2410C",
    "WPA_PSK": "#1D4ED8",
    "WPA_WPA2_PSK": "#1E40AF",
    "WPA2_PSK": "#4338CA",
    "WPA2_WPA3_PSK": "#6D28D9",
    "WPA2_ENTERPRISE": "#86198F",
    "Misc [BLE": "#0F766E",
}


def _gps_anomaly_reasons(df: pd.DataFrame) -> pd.Series:
    """Return an explanation for every automatically rejected observation."""
    if df.empty:
        return pd.Series(dtype=object)

    work = df.copy()
    work["_seen_at"] = pd.to_datetime(work["FirstSeen"], errors="coerce")
    min_lat, max_lat, min_lon, max_lon = GPS_ALLOWED_BOUNDS
    in_bounds = (work["CurrentLatitude"].between(min_lat, max_lat)
                 & work["CurrentLongitude"].between(min_lon, max_lon))
    reasons = pd.Series("", index=work.index, dtype=object)
    reasons.loc[~in_bounds] = "Координаты вне доверенной зоны"

    ordered = work.sort_values("_seen_at", na_position="last")
    previous = None
    for index, row in ordered.iterrows():
        current = (float(row["CurrentLatitude"]),
                   float(row["CurrentLongitude"]), row["_seen_at"])
        if previous is not None and pd.notna(current[2]) and pd.notna(previous[2]):
            seconds = (current[2] - previous[2]).total_seconds()
            if 0 < seconds <= 15 * 60:
                distance_m = _distance_m(previous[0], previous[1], current[0], current[1])
                if distance_m / seconds * 3.6 > GPS_MAX_SPEED_KMH:
                    if not reasons.loc[index]:
                        reasons.loc[index] = "Невозможная скорость GPS"
                    continue
        previous = current
    return reasons


def _filter_gps_anomalies(df: pd.DataFrame) -> pd.DataFrame:
    """Отфильтровать явные GPS-аутлайеры, не меняя исходный журнал."""
    reasons = _gps_anomaly_reasons(df)
    return df[reasons == ""]


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние между координатами по формуле гаверсинуса."""
    radius = 6371000.0
    lat1, lat2 = math.radians(lat1), math.radians(lat2)
    dlat = lat2 - lat1
    dlon = math.radians(lon2 - lon1)
    value = (math.sin(dlat / 2) ** 2
             + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2)
    return 2 * radius * math.asin(math.sqrt(value))


def _deduplicate_latest(df: pd.DataFrame) -> pd.DataFrame:
    """Оставить одну устойчивую позицию для каждого непустого MAC.

    Координаты одного MAC объединяются в кластеры. Берётся крупнейший
    кластер, а не безусловно последняя запись, чтобы единичный GPS-аутлайер
    не переместил уже подтверждённую точку.
    """
    if df.empty:
        return df

    work = df.copy()
    work["_row_order"] = range(len(work))
    work["_mac_key"] = (work["MAC"].fillna("").astype(str)
                        .str.strip().str.upper())
    work["_seen_at"] = pd.to_datetime(work["FirstSeen"], errors="coerce")
    selected = []

    for _, group in work[work["_mac_key"] != ""].groupby("_mac_key", sort=False):
        clusters = []
        for index, row in group.iterrows():
            attached = False
            for cluster in clusters:
                center = cluster[0]
                if _distance_m(center["CurrentLatitude"], center["CurrentLongitude"],
                               row["CurrentLatitude"], row["CurrentLongitude"]) <= MAC_LOCATION_RADIUS_M:
                    cluster.append(row)
                    attached = True
                    break
            if not attached:
                clusters.append([row])

        clusters.sort(key=lambda cluster: (len(cluster),
                                           max((r["_seen_at"] for r in cluster
                                                if pd.notna(r["_seen_at"])),
                                               default=pd.Timestamp.min)),
                      reverse=True)
        stable = pd.DataFrame(clusters[0])
        latest = stable.sort_values("_seen_at", na_position="first").iloc[-1].copy()
        latest["CurrentLatitude"] = stable["CurrentLatitude"].median()
        latest["CurrentLongitude"] = stable["CurrentLongitude"].median()
        selected.append(latest)

    without_mac = work[work["_mac_key"] == ""]
    result = pd.concat([pd.DataFrame(selected), without_mac], ignore_index=True)
    return result.drop(columns=["_row_order", "_mac_key", "_seen_at"])


def _prepare_records(df: pd.DataFrame, decisions: dict[int, str] | None = None):
    """Clean observations and return accepted records, track and outliers."""
    if df.empty:
        return [], [], []

    df["CurrentLatitude"] = pd.to_numeric(df["CurrentLatitude"], errors="coerce")
    df["CurrentLongitude"] = pd.to_numeric(df["CurrentLongitude"], errors="coerce")
    df["RSSI"] = pd.to_numeric(df["RSSI"], errors="coerce").fillna(-100)
    df = df.dropna(subset=["CurrentLatitude", "CurrentLongitude"])
    df = df[(df["CurrentLatitude"] != 0) | (df["CurrentLongitude"] != 0)]

    decisions = decisions or {}
    reasons = _gps_anomaly_reasons(df)
    decision_values = (df["_id"].map(decisions).fillna("")
                       if "_id" in df else pd.Series("", index=df.index))
    rejected = ((reasons != "") & (decision_values != "accepted")) \
        | (decision_values == "rejected")
    outlier_df = df[rejected].copy()
    outlier_df["_reason"] = [
        decision_values.loc[index] == "rejected"
        and "Отклонено вручную"
        or reasons.loc[index]
        for index in outlier_df.index
    ]
    auto_rejected_count = sum(reasons.loc[index] != "" and decision_values.loc[index] != "accepted"
                              for index in df.index)
    if auto_rejected_count:
        print(f"[gps] Отброшено подозрительных точек: {auto_rejected_count}")
    df = df[~rejected].copy()

    track = []
    last = None
    for _, row in df.iterrows():
        pos = (float(row["CurrentLatitude"]), float(row["CurrentLongitude"]))
        if pos != last:
            track.append(pos)
            last = pos

    source_count = len(df)
    df = _deduplicate_latest(df)
    if len(df) != source_count:
        print(f"[dedup] Для карты оставлено точек: {len(df)} из {source_count}")

    def make_record(row) -> dict:
        source_id = row.get("_id")
        if pd.isna(source_id):
            source_id = None
        source_file = str(row.get("_source_file", ""))
        source_row = row.get("_source_row")
        if pd.isna(source_row):
            source_row = None
        ssid = str(row["SSID"]).strip() if pd.notna(row["SSID"]) and str(row["SSID"]).strip() else "<Hidden>"
        mac = str(row["MAC"]).strip() if pd.notna(row["MAC"]) else ""
        auth = str(row["AuthMode"]).strip().strip("[]") if pd.notna(row["AuthMode"]) else ""
        network_type = str(row["Type"]).strip() if pd.notna(row["Type"]) and str(row["Type"]).strip() else "WIFI"
        return {
            "id": int(source_id) if source_id is not None else None,
            "source_file": source_file,
            "source_row": int(source_row) if source_row is not None else None,
            "lat": float(row["CurrentLatitude"]),
            "lon": float(row["CurrentLongitude"]),
            "ssid": ssid,
            "mac": mac,
            "auth": auth,
            "type": network_type,
            "rssi": float(row["RSSI"]),
            "time": str(row["FirstSeen"]) if pd.notna(row["FirstSeen"]) else "",
            "ch": str(row["Channel"]) if pd.notna(row["Channel"]) else "",
            "reason": str(row.get("_reason", "")),
        }

    records = [make_record(row) for _, row in df.iterrows()]
    outliers = [make_record(row) for _, row in outlier_df.iterrows()]
    return records, track, outliers


# --------------------------------------------------------------------------
# Heatmap view: density overlay drawn with numpy + PIL on the map canvas
# --------------------------------------------------------------------------

def _build_lut() -> np.ndarray:
    stops = np.array([
        [12, 24, 160],      # 0.00 blue  (слабый сигнал)
        [0, 200, 60],       # 0.35 green
        [255, 220, 0],      # 0.65 yellow
        [200, 30, 30],      # 1.00 red   (сильный сигнал)
    ], dtype=np.float32)
    pos = np.array([0.0, 0.35, 0.65, 1.0])
    x = np.linspace(0, 1, 256)
    return np.stack([
        np.interp(x, pos, stops[:, 0]),
        np.interp(x, pos, stops[:, 1]),
        np.interp(x, pos, stops[:, 2]),
    ], axis=1).astype(np.uint8)


LUT_RGB = _build_lut()


def rssi_weight(rssi: float) -> float:
    """Heat weight: stronger signal -> brighter."""
    return float(np.clip((rssi + 100.0) / 60.0, 0.05, 1.0))


class HeatMapView(TkinterMapView):
    def __init__(self, *args, **kwargs):
        self.heat_points: list = []       # [(lat, lon, weight), ...]
        self.heat_enabled: bool = False
        self._heat_image_refs: list = []
        self.on_zoom_change = None
        self.on_view_change = None
        self.on_view_start = None
        self._view_drag_started = False
        super().__init__(*args, **kwargs)

    def set_points(self, points) -> None:
        self.heat_points = points

    def redraw(self) -> None:
        self._draw_heatmap()

    def _draw_heatmap(self) -> None:
        self.canvas.delete("heatmap")
        self._heat_image_refs.clear()
        if not self.heat_enabled or not self.heat_points:
            return
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w < 4 or h < 4:
            return

        scale = 3
        gw = max(4, w // scale)
        gh = max(4, h // scale)
        grid = np.zeros((gh, gw), dtype=np.float32)

        zoom = round(self.zoom)
        ulx, uly = self.upper_left_tile_pos
        ts = self.tile_size

        radius = 9.0
        sigma = radius / 2.0
        ksize = int(radius * 3) * 2 + 1
        ky, kx = np.mgrid[-ksize // 2:ksize // 2 + 1, -ksize // 2:ksize // 2 + 1]
        kernel = np.exp(-(kx * kx + ky * ky) / (2 * sigma * sigma))
        half = ksize // 2

        for lat, lon, weight in self.heat_points:
            tx, ty = decimal_to_osm(lat, lon, zoom)
            x = int(round((tx - ulx) * ts / scale))
            y = int(round((ty - uly) * ts / scale))
            x0, y0 = x - half, y - half
            if x + half < 0 or y + half < 0 or x0 >= gw or y0 >= gh:
                continue
            sx0, sy0 = max(0, x0), max(0, y0)
            sx1, sy1 = min(gw, x + half + 1), min(gh, y + half + 1)
            if sx1 <= sx0 or sy1 <= sy0:
                continue
            grid[sy0:sy1, sx0:sx1] += kernel[(sy0 - y0):(sy1 - y0),
                                             (sx0 - x0):(sx1 - x0)] * weight

        vmax = float(grid.max()) if grid.size else 0.0
        if vmax <= 0:
            return
        norm = np.clip(grid / vmax, 0.0, 1.0)
        idx = (norm * 255).astype(np.uint8)
        rgb = LUT_RGB[idx]
        alpha = np.clip(norm * 220.0, 0.0, 220.0).astype(np.uint8)
        rgba = np.dstack([rgb, alpha])
        img = Image.fromarray(rgba, "RGBA").resize((w, h), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
        self._heat_image_refs.append(photo)
        self.canvas.create_image(0, 0, anchor="nw", image=photo, tag="heatmap")
        if self.canvas.find_withtag("tile"):
            self.canvas.tag_raise("heatmap", "tile")
        else:
            self.canvas.tag_raise("heatmap")

    def draw_initial_array(self):
        super().draw_initial_array()
        self._draw_heatmap()

    def draw_move(self, called_after_zoom: bool = False):
        super().draw_move(called_after_zoom)
        self._draw_heatmap()
        # Линии spiderfy привязаны к экранным координатам. Во время pan
        # временно скрываем их, а после отпускания мыши пересоздаём.
        if hasattr(self, "spider_lines"):
            self.canvas.delete("spider")
            self.spider_lines = []

    def mouse_release(self, event):
        was_drag = self.mouse_click_position != (event.x, event.y)
        super().mouse_release(event)
        self._view_drag_started = False
        if was_drag and self.on_view_change is not None:
            # Не запускаем инерционное движение: подписи должны появиться
            # только после того, как карта окончательно остановилась.
            self.fading_possible = False
            self.on_view_change()

    def mouse_move(self, event):
        if not self._view_drag_started:
            self._view_drag_started = True
            if self.on_view_start is not None:
                self.on_view_start()
        super().mouse_move(event)

    def draw_zoom(self):
        super().draw_zoom()
        self._draw_heatmap()
        if self.on_zoom_change is not None:
            self.on_zoom_change()

    def update_dimensions(self, event):
        super().update_dimensions(event)
        self._draw_heatmap()


class CachedHeatMapView(HeatMapView):
    """HeatMapView that persists every downloaded tile into a SQLite cache,
    so previously viewed areas work without an internet connection."""

    def __init__(self, *args, database_path=None, **kwargs):
        self._db_path = database_path
        super().__init__(*args, database_path=database_path, **kwargs)

    def set_tile_theme(self, tile_server: str) -> None:
        """Switch the base-map source without touching markers or data."""
        if self.tile_server == tile_server:
            return
        self.tile_server = tile_server
        self.tile_image_cache.clear()
        self.image_load_queue_tasks = []
        self.draw_zoom()

    def _db_ensure_table(self, cursor) -> None:
        try:
            cursor.execute(
                "CREATE TABLE IF NOT EXISTS tiles "
                "(zoom INTEGER, x INTEGER, y INTEGER, server TEXT, tile_image BLOB);"
            )
        except sqlite3.OperationalError:
            pass

    def request_image(self, zoom, x, y, db_cursor=None):
        if db_cursor is not None and self._db_path:
            try:
                self._db_ensure_table(db_cursor)
                db_cursor.execute(
                    "SELECT tile_image FROM tiles "
                    "WHERE zoom=? AND x=? AND y=? AND server=?;",
                    (zoom, x, y, self.tile_server))
                result = db_cursor.fetchone()
                if result is not None:
                    image = Image.open(io.BytesIO(result[0]))
                    image_tk = ImageTk.PhotoImage(image)
                    self.tile_image_cache[f"{zoom}{x}{y}"] = image_tk
                    return image_tk
            except sqlite3.OperationalError:
                pass
            except Exception:
                return self.empty_tile_image

        try:
            url = self.tile_server.replace("{x}", str(x)).replace("{y}", str(y)).replace("{z}", str(zoom))
            response = requests.get(url, stream=True,
                                    headers={"User-Agent": "TkinterMapView"})
            response.raise_for_status()
            image = Image.open(response.raw)
            image.load()

            if db_cursor is not None and self._db_path:
                try:
                    self._db_ensure_table(db_cursor)
                    buf = io.BytesIO()
                    image.save(buf, "PNG")
                    db_cursor.execute(
                        "INSERT INTO tiles (zoom, x, y, server, tile_image) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (zoom, x, y, self.tile_server, buf.getvalue()))
                    db_cursor.connection.commit()
                except Exception:
                    pass

            if self.running:
                image_tk = ImageTk.PhotoImage(image)
            else:
                return self.empty_tile_image

            self.tile_image_cache[f"{zoom}{x}{y}"] = image_tk
            return image_tk

        except PIL.UnidentifiedImageError:
            self.tile_image_cache[f"{zoom}{x}{y}"] = self.empty_tile_image
            return self.empty_tile_image
        except requests.exceptions.ConnectionError:
            return self.empty_tile_image
        except Exception:
            return self.empty_tile_image


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------

def _matches(rec, query, enc_key, type_key) -> bool:
    if query:
        if query not in rec["ssid"].lower() and query not in rec["mac"].lower():
            return False
    if enc_key and rec["auth"] != enc_key:
        return False
    if type_key and rec["type"] != type_key:
        return False
    return True


def _group_records(visible) -> list[tuple[tuple[float, float], list]]:
    """Сгруппировать записи по (почти) одинаковым координатам."""
    groups = defaultdict(list)
    for rec in visible:
        key = (round(rec["lat"], 6), round(rec["lon"], 6))
        groups[key].append(rec)
    return list(groups.items())


def _screen_position(map_widget, lat: float, lon: float) -> tuple[float, float]:
    """Получить положение географической точки в пикселях карты."""
    zoom = round(map_widget.zoom)
    tx, ty = decimal_to_osm(lat, lon, zoom)
    ulx, uly = map_widget.upper_left_tile_pos
    return ((tx - ulx) * map_widget.tile_size,
            (ty - uly) * map_widget.tile_size)


def _geo_position(map_widget, x: float, y: float) -> tuple[float, float]:
    """Перевести пиксель карты обратно в координаты."""
    zoom = round(map_widget.zoom)
    ulx, uly = map_widget.upper_left_tile_pos
    return osm_to_decimal(ulx + x / map_widget.tile_size,
                          uly + y / map_widget.tile_size, zoom)


def _screen_groups(records, map_widget, radius: float) -> list[list]:
    """Сгруппировать точки, которые визуально накладываются на карте."""
    positions = [_screen_position(map_widget, r["lat"], r["lon"])
                 for r in records]
    unused = set(range(len(records)))
    groups = []
    while unused:
        anchor = unused.pop()
        ax, ay = positions[anchor]
        group = [anchor]
        for index in tuple(unused):
            x, y = positions[index]
            if math.hypot(x - ax, y - ay) <= radius:
                group.append(index)
                unused.remove(index)
        groups.append([records[index] for index in group])
    return groups


def _spider_offsets(n: int) -> list[tuple[float, float]]:
    """Равномерные пиксельные позиции по одному или нескольким кольцам."""
    offsets = []
    left = n
    ring = 0
    while left:
        capacity = min(left, 8 + ring * 6)
        radius = SPIDER_RING_RADIUS_PX + ring * SPIDER_RING_STEP_PX
        for i in range(capacity):
            angle = 2.0 * math.pi * i / capacity + (ring % 2) * math.pi / capacity
            offsets.append((math.cos(angle) * radius, math.sin(angle) * radius))
        left -= capacity
        ring += 1
    return offsets


def show_marker_info(marker) -> None:
    """Info popup on marker click: SSID, signal, encryption, open/protected."""
    rec = getattr(marker, "data", None)
    if not rec:
        return
    try:
        parent = marker.map_widget.winfo_toplevel()

        top = tk.Toplevel(parent)
        top.title(rec["ssid"])
        top.resizable(False, False)
        top.transient(parent)
        top.bind("<Escape>", lambda e: top.destroy())
        try:
            top.attributes("-topmost", True)
        except tk.TclError:
            pass

        box = tk.Frame(top, bg="#ffffff", padx=16, pady=12)
        box.pack(fill="both", expand=True)

        auth = rec["auth"]
        status = "Открытая сеть" if auth.upper() == "OPEN" else "Защищённая сеть"

        fields = [
            ("SSID", rec["ssid"], True),
            ("MAC", rec["mac"], False),
            ("Уровень сигнала", f"{rec['rssi']:.0f} dBm", True),
            ("Шифрование", auth or "—", False),
            ("Статус", status, False),
            ("Канал", rec["ch"] or "—", False),
            ("Время", rec["time"] or "—", False),
        ]
        for i, (label, value, bold) in enumerate(fields):
            tk.Label(box, text=label, anchor="w", fg="#555555", bg="#ffffff").grid(
                row=i, column=0, sticky="w", pady=1)
            tk.Label(box, text=value, anchor="w", bg="#ffffff",
                     font=("Helvetica", 11, "bold" if bold else "normal")).grid(
                row=i, column=1, sticky="w", padx=(10, 0), pady=1)

        tk.Button(box, text="OK", width=10, command=top.destroy).grid(
            row=len(fields), column=0, columnspan=2, pady=(10, 0))

        top.update_idletasks()
        try:
            top.grab_set()
        except tk.TclError:
            pass
        top.lift()
        top.focus_force()
        x = parent.winfo_rootx() + (parent.winfo_width() - top.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - top.winfo_reqheight()) // 2
        top.geometry(f"+{max(0, x)}+{max(0, y)}")
    except Exception as exc:
        print(f"[info] Ошибка окна информации: {exc}")


def main() -> None:
    startup_started = time.time()

    def log(message: str) -> None:
        print(f"[viewer] {message} ({time.time() - startup_started:.1f}s)",
              file=sys.stderr, flush=True)

    try:
        log("opening database")
        database = ViewerDatabase(DATABASE_PATH)
        log("syncing sources")
        import_stats = database.sync_sources(DATA_DIR)
        if import_stats["imported_sources"] or import_stats["rows_added"]:
            log(f"imported {import_stats['imported_sources']} sources, "
                f"{import_stats['rows_added']} observations")
        log("scanning Cardputer volumes")
        pending_cardputer_files = database.pending_files(
            find_wardriving_files(timeout=VOLUME_SCAN_TIMEOUT))
        if pending_cardputer_files:
            log(f"found {len(pending_cardputer_files)} new Cardputer files")
        log("loading observations")
        decisions = database.load_decisions()
        records, track, outlier_records = _prepare_records(
            database.load_dataframe(), decisions)
        log(f"prepared {len(records)} records")
    except Exception as exc:
        print(f"[viewer] Startup error: {exc!r}", file=sys.stderr, flush=True)
        raise

    root_tk = tk.Tk()
    root_tk.geometry("1100x750")
    root_tk.title(f"Offline Wardriving Viewer v{__version__} — {len(records)} точек")

    heat_var = tk.BooleanVar(value=False)
    track_var = tk.BooleanVar(value=False)
    enc_var = tk.StringVar(value="Все")
    type_var = tk.StringVar(value="Все")
    search_var = tk.StringVar(value="")
    stats_var = tk.StringVar(value="")
    zoom_var = tk.StringVar(value="")
    security_stats_var = tk.StringVar(value="")
    auth_values = sorted({r["auth"] for r in records
                          if r["auth"] and r["type"].upper() != "BLE"})

    map_widget = CachedHeatMapView(root_tk, width=860, height=750, corner_radius=0,
                                   database_path=str(TILE_CACHE_DB))
    map_widget.spider_lines = []
    map_widget.pack(side="left", fill="both", expand=True)

    panel = tk.Frame(root_tk, width=240, bg="#f2f2f2", padx=12, pady=12)
    panel.pack(side="right", fill="y")
    panel.pack_propagate(False)

    tk.Label(panel, text="Фильтры", bg="#f2f2f2",
             font=("Helvetica", 12, "bold")).pack(anchor="w")

    tk.Checkbutton(panel, text="Тепловая карта", variable=heat_var,
                   command=lambda: apply_filters(),
                   bg="#f2f2f2", activebackground="#f2f2f2").pack(anchor="w", pady=(6, 0))
    tk.Checkbutton(panel, text="Показывать трек", variable=track_var,
                   command=lambda: set_track(track_var.get()),
                   bg="#f2f2f2", activebackground="#f2f2f2").pack(anchor="w")

    tk.Label(panel, text="Тип шифрования", bg="#f2f2f2").pack(anchor="w", pady=(8, 2))
    enc_combo = ttk.Combobox(panel, textvariable=enc_var, values=["Все"] + auth_values,
                             state="readonly")
    enc_combo.pack(fill="x")
    enc_combo.bind("<<ComboboxSelected>>", lambda e: apply_filters())

    tk.Label(panel, text="Тип сети", bg="#f2f2f2").pack(anchor="w", pady=(8, 2))
    type_combo = ttk.Combobox(panel, textvariable=type_var, values=["Все", "WIFI", "BLE"],
                              state="readonly")
    type_combo.pack(fill="x")
    type_combo.bind("<<ComboboxSelected>>", lambda e: apply_filters())

    tk.Label(panel, text="Поиск по SSID / MAC", bg="#f2f2f2").pack(anchor="w", pady=(8, 2))
    search_entry = tk.Entry(panel, textvariable=search_var)
    search_entry.pack(fill="x")
    search_entry.bind("<KeyRelease>", lambda e: apply_filters())
    search_entry.bind("<Return>", lambda e: center_on_results())

    tk.Button(panel, text="Сбросить фильтры",
              command=lambda: reset_filters()).pack(fill="x", pady=(10, 0))

    tk.Label(panel, textvariable=stats_var, bg="#f2f2f2",
             fg="#555555", justify="left").pack(anchor="w", pady=(10, 0))
    tk.Label(panel, textvariable=zoom_var, bg="#f2f2f2",
             fg="#555555", justify="left").pack(anchor="w", pady=(3, 0))
    tk.Label(panel, textvariable=security_stats_var, bg="#f2f2f2",
             fg="#555555", justify="left", anchor="w").pack(anchor="w", pady=(10, 0))

    tk.Label(panel, text="Тепловая карта:",
             bg="#f2f2f2", fg="#888888").pack(anchor="w", pady=(14, 0))
    legend = tk.Canvas(panel, height=14, bg="#f2f2f2", highlightthickness=0)
    legend.pack(fill="x")
    for i in range(256):
        c = "#%02x%02x%02x" % tuple(LUT_RGB[i])
        legend.create_line(i * 0.86, 0, i * 0.86 + 1, 14, fill=c)
    tk.Label(panel, text="синий — слабый · красный — сильный",
             bg="#f2f2f2", fg="#888888", font=("Helvetica", 8)).pack(anchor="w")

    path_obj = {"obj": None}
    label_items = []
    label_font = tkfont.Font(root=root_tk, family="Helvetica", size=9, weight="bold")

    def set_track(show: bool) -> None:
        if show and path_obj["obj"] is None and track:
            path_obj["obj"] = map_widget.set_path(track, color="#FF0055", width=4)
        elif not show and path_obj["obj"] is not None:
            path_obj["obj"].delete()
            path_obj["obj"] = None

    def copy_csv_files(paths) -> int:
        copied = 0
        for source in (Path(path) for path in paths):
            destination = DATA_DIR / source.name
            if source.resolve() == destination.resolve():
                continue
            if destination.exists():
                index = 1
                while True:
                    candidate = DATA_DIR / f"{source.stem}__imported_{index}{source.suffix}"
                    if not candidate.exists():
                        destination = candidate
                        break
                    index += 1
            shutil.copy2(source, destination)
            copied += 1
        return copied

    def reload_from_database() -> dict[str, int]:
        import_stats = database.sync_sources(DATA_DIR)
        records[:] = []
        new_records, new_track, new_outliers = _prepare_records(
            database.load_dataframe(), database.load_decisions())
        records.extend(new_records)
        track[:] = new_track
        outlier_records[:] = new_outliers
        auth_values = sorted({record["auth"] for record in records
                              if record["auth"] and record["type"].upper() != "BLE"})
        enc_combo["values"] = ["Все"] + auth_values
        if enc_var.get() not in enc_combo["values"]:
            enc_var.set("Все")
        set_track(False)
        set_track(track_var.get())
        root_tk.title(f"Offline Wardriving Viewer v{__version__} — {len(records)} точек")
        apply_filters()
        return import_stats

    def import_csv_paths(paths, title="Импорт CSV") -> None:
        copied = copy_csv_files(paths)
        import_stats = reload_from_database()
        messagebox.showinfo(
            title,
            f"Скопировано файлов: {copied}\n"
            f"Импортировано новых источников: {import_stats['imported_sources']}\n"
            f"Добавлено наблюдений: {import_stats['rows_added']}",
            parent=root_tk,
        )

    def import_csv_files() -> None:
        paths = filedialog.askopenfilenames(
            parent=root_tk,
            title="Импортировать wardriving CSV",
            filetypes=[("Wardriving CSV", "*_wardriving.csv"),
                       ("CSV-файлы", "*.csv"), ("Все файлы", "*")],
        )
        if paths:
            import_csv_paths(paths)

    theme_var = tk.StringVar(value="standard")

    def set_map_theme(theme_key: str) -> None:
        theme_var.set(theme_key)
        map_widget.set_tile_theme(MAP_THEMES[theme_key][1])

    menu_bar = tk.Menu(root_tk)
    file_menu = tk.Menu(menu_bar, tearoff=False)
    file_menu.add_command(label="Импортировать CSV...", command=import_csv_files)
    file_menu.add_separator()
    file_menu.add_command(label="Выход", command=root_tk.destroy)
    menu_bar.add_cascade(label="Файл", menu=file_menu)
    view_menu = tk.Menu(menu_bar, tearoff=False)
    theme_menu = tk.Menu(view_menu, tearoff=False)
    for theme_key, (theme_name, _) in MAP_THEMES.items():
        theme_menu.add_radiobutton(
            label=theme_name,
            variable=theme_var,
            value=theme_key,
            command=lambda key=theme_key: set_map_theme(key),
        )
    view_menu.add_cascade(label="Тема карты", menu=theme_menu)
    menu_bar.add_cascade(label="Вид", menu=view_menu)
    root_tk.config(menu=menu_bar)

    def clear_labels() -> None:
        for item in label_items:
            map_widget.canvas.delete(item)
        label_items.clear()

    def label_color(auth: str) -> str:
        return LABEL_TEXT_COLORS.get(auth, "#334155")

    def labels_overlap(rect, occupied) -> bool:
        left, top, right, bottom = rect
        return any(left < other_right and right > other_left
                   and top < other_bottom and bottom > other_top
                   for other_left, other_top, other_right, other_bottom in occupied)

    def layout_labels() -> None:
        """Разместить подписи в свободных местах вокруг маркеров."""
        clear_labels()
        show = (round(map_widget.zoom) >= round(map_widget.max_zoom)
                or bool(search_var.get().strip()))
        zoom_var.set(f"Зум карты: {round(map_widget.zoom)}")
        if not show or heat_var.get():
            return

        occupied = []
        width = map_widget.width
        height = map_widget.height
        directions = (
            (0, -1), (1, -1), (-1, -1), (1, 0), (-1, 0),
            (0, 1), (1, 1), (-1, 1),
        )
        for marker in map_widget.canvas_marker_list:
            if getattr(marker, "is_cluster", False):
                continue
            rec = getattr(marker, "data", None)
            if not rec:
                continue

            text = f"{rec['ssid']} ({rec['rssi']:.0f} dBm)"
            text_width = label_font.measure(text)
            text_height = label_font.metrics("linespace")
            box_width = text_width + 10
            box_height = text_height + 6
            marker_x, marker_y = _screen_position(
                map_widget, marker.position[0], marker.position[1])
            placed = None

            for direction_x, direction_y in directions:
                distance = 34 + (box_height if direction_y else box_width) / 2
                center_x = marker_x + direction_x * distance
                center_y = marker_y + direction_y * distance
                rect = (center_x - box_width / 2, center_y - box_height / 2,
                        center_x + box_width / 2, center_y + box_height / 2)
                if (rect[2] < 0 or rect[0] > width
                        or rect[3] < 0 or rect[1] > height):
                    continue
                if not labels_overlap(rect, occupied):
                    placed = (center_x, center_y, rect)
                    break

            if placed is None:
                # В плотной группе лучше скрыть подпись, чем наложить её на другую.
                continue

            center_x, center_y, rect = placed
            occupied.append(rect)
            color = label_color(rec["auth"])
            connector = map_widget.canvas.create_line(
                marker_x, marker_y, center_x, center_y,
                fill=color, width=1, tags="label")
            background = map_widget.canvas.create_rectangle(
                *rect, fill="#F8FAFC", stipple="gray50",
                outline=color, width=1, tags="label")
            text_item = map_widget.canvas.create_text(
                center_x, center_y, text=text, fill=color,
                font=label_font, anchor="center", tags="label")
            map_widget.canvas.tag_bind(
                background, "<Button-1>", lambda event, m=marker: m.click(event))
            map_widget.canvas.tag_bind(
                text_item, "<Button-1>", lambda event, m=marker: m.click(event))
            label_items.extend((connector, background, text_item))

        map_widget.canvas.lift("label")

    def clear_spider_lines() -> None:
        for line in getattr(map_widget, "spider_lines", []):
            map_widget.canvas.delete(line)
        map_widget.spider_lines = []

    def expand_cluster(marker) -> None:
        """Клик по кластеру: приблизиться к нему — он развернётся в «звезду»."""
        clat, clon = marker.data["group"]
        map_widget.set_zoom(map_widget.max_zoom)
        map_widget.set_position(clat, clon)
        apply_filters()

    def render_markers(visible) -> None:
        """Маркеры с кластеризацией и spiderfy на максимальном зуме."""
        # Дополнительная очистка защищает от canvas-элементов, оставшихся
        # после промежуточной отрисовки во время pan/zoom.
        map_widget.canvas.delete("marker")
        map_widget.delete_all_marker()
        clear_spider_lines()
        clear_labels()
        if heat_var.get():
            return
        at_max_zoom = round(map_widget.zoom) >= round(map_widget.max_zoom)
        if at_max_zoom:
            groups = _screen_groups(visible, map_widget, SPIDER_GROUP_RADIUS_PX)
        else:
            groups = [recs for _, recs in _group_records(visible)]
        count = 0
        for recs in groups:
            n = len(recs)
            if count >= MAX_MARKERS:
                break
            if n == 1:
                map_widget.set_marker(recs[0]["lat"], recs[0]["lon"],
                                      command=show_marker_info, data=recs[0])
                count += 1
            elif at_max_zoom:
                positions = [_screen_position(map_widget, rec["lat"], rec["lon"])
                             for rec in recs]
                center_x = sum(x for x, _ in positions) / n
                center_y = sum(y for _, y in positions) / n
                for rec, (offset_x, offset_y) in zip(recs, _spider_offsets(n)):
                    if count >= MAX_MARKERS:
                        break
                    marker_x = center_x + offset_x
                    marker_y = center_y + offset_y
                    marker_lat, marker_lon = _geo_position(map_widget, marker_x, marker_y)
                    line = map_widget.canvas.create_line(
                        center_x, center_y, marker_x, marker_y,
                        fill=SPIDER_LINE_COLOR, width=1, tags="spider")
                    map_widget.spider_lines.append(line)
                    map_widget.set_marker(marker_lat, marker_lon,
                                          command=show_marker_info, data=rec)
                    count += 1
            else:
                clat = sum(rec["lat"] for rec in recs) / n
                clon = sum(rec["lon"] for rec in recs) / n
                marker = map_widget.set_marker(
                    clat, clon, text=str(n),
                    marker_color_circle=CLUSTER_COLOR_CIRCLE,
                    marker_color_outside=CLUSTER_COLOR_OUTSIDE,
                    command=expand_cluster, data={"group": (clat, clon)})
                marker.is_cluster = True
                count += n
        layout_labels()

    def update_security_stats(visible) -> None:
        wifi_records = [record for record in visible
                        if record["type"].upper() != "BLE"]
        ble_count = sum(record["type"].upper() == "BLE" for record in visible)
        counts = Counter(record["auth"] or "—" for record in wifi_records)
        lines = ["Защита Wi-Fi:"]
        for auth, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"{auth}: {count}")
        lines.append(f"BLE-устройства: {ble_count}")
        security_stats_var.set("\n".join(lines))

    def apply_filters(center: bool = False) -> list:
        query = search_var.get().strip().lower()
        enc_key = None if enc_var.get() == "Все" else enc_var.get()
        type_key = None if type_var.get() == "Все" else type_var.get()

        visible = [r for r in records if _matches(r, query, enc_key, type_key)]

        map_widget.heat_enabled = heat_var.get()
        map_widget.set_points([(r["lat"], r["lon"], rssi_weight(r["rssi"])) for r in visible])
        map_widget.redraw()

        render_markers(visible)

        stats_var.set(f"Показано: {len(visible)} из {len(records)}")
        update_security_stats(visible)
        return visible

    def center_on_results() -> None:
        visible = apply_filters()
        if not visible:
            return
        lats = [r["lat"] for r in visible]
        lons = [r["lon"] for r in visible]
        if len(visible) == 1 or len(set(lats)) < 2 or len(set(lons)) < 2:
            map_widget.set_zoom(18)
            map_widget.set_position(visible[0]["lat"], visible[0]["lon"])
        else:
            map_widget.fit_bounding_box((max(lats), min(lons)),
                                        (min(lats), max(lons)))

    def reset_filters() -> None:
        heat_var.set(False)
        track_var.set(True)
        enc_var.set("Все")
        type_var.set("Все")
        search_var.set("")
        set_track(True)
        apply_filters()

    zoom_state = {"at_max": round(map_widget.zoom) >= round(map_widget.max_zoom)}
    view_refresh = {"pending": False}

    def on_zoom_change() -> None:
        at_max = round(map_widget.zoom) >= round(map_widget.max_zoom)
        if at_max or at_max != zoom_state["at_max"]:
            zoom_state["at_max"] = at_max
            apply_filters()
        else:
            layout_labels()

    def on_view_change() -> None:
        """Отложенно пересобрать spiderfy после панорамирования карты."""
        if view_refresh["pending"]:
            return
        view_refresh["pending"] = True

        def refresh() -> None:
            view_refresh["pending"] = False
            if round(map_widget.zoom) >= round(map_widget.max_zoom):
                apply_filters()
            else:
                layout_labels()

        root_tk.after_idle(refresh)

    def on_view_start() -> None:
        """Скрыть старые подписи до завершения перемещения карты."""
        for item in label_items:
            map_widget.canvas.itemconfigure(item, state="hidden")

    map_widget.on_zoom_change = on_zoom_change
    map_widget.on_view_change = on_view_change
    map_widget.on_view_start = on_view_start

    if records:
        lats = [r["lat"] for r in records]
        lons = [r["lon"] for r in records]
        if len(records) == 1 or len(set(lats)) < 2 or len(set(lons)) < 2:
            map_widget.set_zoom(17)
            map_widget.set_position(records[0]["lat"], records[0]["lon"])
        else:
            map_widget.fit_bounding_box((max(lats), min(lons)),
                                        (min(lats), max(lons)))

    set_track(track_var.get())
    apply_filters()
    if pending_cardputer_files:
        answer = messagebox.askyesno(
            "Новые данные Cardputer",
            f"Обнаружены новые wardriving-файлы: {len(pending_cardputer_files)}.\n"
            "Добавить их в Viewer?",
            parent=root_tk,
        )
        if answer:
            import_csv_paths(pending_cardputer_files, "Импорт Cardputer")
    root_tk.mainloop()


if __name__ == "__main__":
    main()
