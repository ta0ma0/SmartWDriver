"""SQLite storage and CSV import for the SmartWDriver Viewer."""

from __future__ import annotations

import csv
import hashlib
import sqlite3
from pathlib import Path

import pandas as pd


WIGLE_COLUMNS = [
    "MAC", "SSID", "AuthMode", "FirstSeen", "Channel", "Frequency", "RSSI",
    "CurrentLatitude", "CurrentLongitude", "AltitudeMeters", "AccuracyMeters",
    "RCOIs", "MfgrId", "Type",
]

QUARANTINED_SOURCE_FILES = {
    "260811_133755_wardriving.csv",
}


class ViewerDatabase:
    """Persistent observation store with idempotent CSV imports."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    file_name TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL,
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    quarantined INTEGER NOT NULL DEFAULT 0,
                    row_count INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_file TEXT NOT NULL,
                    source_row INTEGER NOT NULL,
                    row_hash TEXT NOT NULL UNIQUE,
                    mac TEXT,
                    ssid TEXT,
                    auth_mode TEXT,
                    first_seen TEXT,
                    channel TEXT,
                    frequency TEXT,
                    rssi TEXT,
                    current_latitude TEXT,
                    current_longitude TEXT,
                    altitude_meters TEXT,
                    accuracy_meters TEXT,
                    rcois TEXT,
                    mfgr_id TEXT,
                    network_type TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_observations_mac
                    ON observations(mac);
                CREATE INDEX IF NOT EXISTS idx_observations_first_seen
                    ON observations(first_seen);

                CREATE TABLE IF NOT EXISTS observation_decisions (
                    observation_id INTEGER PRIMARY KEY,
                    decision TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected')),
                    reason TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (observation_id) REFERENCES observations(id)
                );
                """
            )

    @staticmethod
    def _file_hash(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def pending_files(self, paths: list[Path]) -> list[Path]:
        """Return files whose content has never been seen by this database."""
        with self._connect() as connection:
            known_hashes = {
                row[0] for row in connection.execute("SELECT sha256 FROM sources")
            }
        pending = []
        for path in paths:
            try:
                if self._file_hash(path) not in known_hashes:
                    pending.append(path)
            except OSError:
                continue
        return pending

    @staticmethod
    def _read_rows(path: Path):
        with path.open(newline="", encoding="utf-8", errors="replace") as stream:
            for row_number, row in enumerate(csv.reader(stream), start=1):
                if not row or row[0].startswith("WigleWifi") or row[0] == "MAC":
                    continue
                yield row_number, row

    def sync_sources(self, data_dir: Path) -> dict[str, int]:
        """Import new wardriving sessions, leaving source CSVs untouched."""
        data_dir = Path(data_dir)
        imported = 0
        skipped = 0
        quarantined = 0
        rows_added = 0

        with self._connect() as connection:
            known = {
                row[0]: row[1]
                for row in connection.execute("SELECT file_name, sha256 FROM sources")
            }
            sources = sorted(data_dir.glob("*_wardriving.csv"))
            for source in sources:
                digest = self._file_hash(source)
                if source.name in known and known[source.name] == digest:
                    skipped += 1
                    continue

                if source.name in QUARANTINED_SOURCE_FILES:
                    connection.execute(
                        "INSERT OR REPLACE INTO sources "
                        "(file_name, sha256, quarantined, row_count) VALUES (?, ?, 1, 0)",
                        (source.name, digest),
                    )
                    quarantined += 1
                    continue

                source_rows = 0
                for row_number, row in self._read_rows(source):
                    values = list(row[: len(WIGLE_COLUMNS)])
                    values.extend([""] * (len(WIGLE_COLUMNS) - len(values)))
                    row_hash = hashlib.sha256(
                        "\x1f".join(values).encode("utf-8", errors="replace")
                    ).hexdigest()
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO observations (
                            source_file, source_row, row_hash, mac, ssid, auth_mode,
                            first_seen, channel, frequency, rssi,
                            current_latitude, current_longitude, altitude_meters,
                            accuracy_meters, rcois, mfgr_id, network_type
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (source.name, row_number, row_hash, *values),
                    )
                    source_rows += cursor.rowcount
                connection.execute(
                    "INSERT OR REPLACE INTO sources "
                    "(file_name, sha256, quarantined, row_count) VALUES (?, ?, 0, ?)",
                    (source.name, digest, source_rows),
                )
                imported += 1
                rows_added += source_rows

        return {
            "imported_sources": imported,
            "skipped_sources": skipped,
            "quarantined_sources": quarantined,
            "rows_added": rows_added,
        }

    def load_dataframe(self) -> pd.DataFrame:
        """Load all imported observations into the cleaning pipeline."""
        query = """
            SELECT id AS _id, source_file AS _source_file,
                   source_row AS _source_row,
                   mac AS MAC, ssid AS SSID, auth_mode AS AuthMode,
                   first_seen AS FirstSeen, channel AS Channel,
                   frequency AS Frequency, rssi AS RSSI,
                   current_latitude AS CurrentLatitude,
                   current_longitude AS CurrentLongitude,
                   altitude_meters AS AltitudeMeters,
                   accuracy_meters AS AccuracyMeters, rcois AS RCOIs,
                   mfgr_id AS MfgrId, network_type AS Type
            FROM observations
            ORDER BY first_seen, id
        """
        with self._connect() as connection:
            return pd.read_sql_query(query, connection)

    def load_decisions(self) -> dict[int, str]:
        with self._connect() as connection:
            return {
                int(observation_id): decision
                for observation_id, decision in connection.execute(
                    "SELECT observation_id, decision FROM observation_decisions"
                )
            }

    def set_decisions(self, observation_ids, decision: str, reason: str = "") -> None:
        if decision not in {"accepted", "rejected"}:
            raise ValueError(f"Unsupported observation decision: {decision}")
        with self._connect() as connection:
            connection.executemany(
                """INSERT INTO observation_decisions (observation_id, decision, reason)
                   VALUES (?, ?, ?)
                   ON CONFLICT(observation_id) DO UPDATE SET
                       decision=excluded.decision,
                       reason=excluded.reason,
                       updated_at=CURRENT_TIMESTAMP""",
                [(int(observation_id), decision, reason) for observation_id in observation_ids],
            )
