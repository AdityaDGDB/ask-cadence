"""Load the Cadence CSVs into a read-only, in-memory SQLite database.

The cleaning rules mirror the Power Query steps of the Power BI report,
so both give the same numbers.
"""
import sqlite3
import threading
import time
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).parent / "data"
MAX_ROWS = 200
TIMEOUT_SECONDS = 10

COUNTRIES = {
    "US": "United States", "GB": "United Kingdom", "DE": "Germany", "BR": "Brazil",
    "IN": "India", "MX": "Mexico", "FR": "France", "JP": "Japan", "CA": "Canada",
    "AU": "Australia", "ES": "Spain", "SE": "Sweden", "NG": "Nigeria", "KR": "South Korea",
}

SCHEMA = """
streams: one row per play
  stream_id INTEGER, played_at TEXT 'YYYY-MM-DD HH:MM:SS', stream_date TEXT 'YYYY-MM-DD',
  hour INTEGER 0-23, user_id TEXT, track_id TEXT, country TEXT (full name),
  device TEXT (Mobile, Desktop, Smart Speaker, Tablet, Web), plan TEXT (Free, Premium),
  source TEXT (Playlist, Recommended, Search, Album, Radio),
  seconds_played INTEGER, skipped INTEGER (1 = skipped)
tracks: one row per track
  track_id TEXT, track_name TEXT, artist TEXT, album TEXT, genre TEXT, label TEXT,
  release_date TEXT, duration_sec INTEGER, explicit INTEGER, bpm INTEGER, energy REAL
Join on track_id. Data covers 2024-01-01 to 2025-12-31 and is simulated.
Metrics: skip rate = AVG(skipped); listening hours = SUM(seconds_played)/3600.0;
active listeners = COUNT(DISTINCT user_id).
""".strip()


def _clean_streams(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str)
    df["country"] = df["country_code"].str.strip().str.upper().map(COUNTRIES).fillna("Other")
    df["device"] = df["device"].str.strip().str.replace("_", " ").str.title()
    df["plan"] = df["plan"].str.strip().str.title()
    df["source"] = df["source"].str.strip()
    df["skipped"] = (df["skipped"] == "1").astype(int)
    df["stream_id"] = df["stream_id"].astype(int)
    df["seconds_played"] = pd.to_numeric(df["seconds_played"], errors="coerce")
    df = df.drop_duplicates("stream_id")
    df = df[df["seconds_played"] > 0].copy()
    df["seconds_played"] = df["seconds_played"].astype(int)
    df["stream_date"] = df["played_at"].str[:10]
    df["hour"] = df["played_at"].str[11:13].astype(int)
    return df.drop(columns="country_code")


def _clean_tracks(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str)
    for col in ["track_name", "artist", "album", "genre", "label"]:
        df[col] = df[col].str.strip()
    df["artist"] = df["artist"].str.title()
    df["genre"] = df["genre"].str.title().replace("R&b", "R&B")
    df["explicit"] = (df["explicit"].str.strip().str.lower() == "true").astype(int)
    for col in ["duration_sec", "bpm", "energy"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.drop_duplicates("track_id")


def _authorize(action, *_):
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ,
               sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


class Database:
    def __init__(self, data_dir: Path = DATA_DIR):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        _clean_streams(data_dir / "streams.csv").to_sql("streams", self._conn, index=False)
        _clean_tracks(data_dir / "tracks.csv").to_sql("tracks", self._conn, index=False)
        self._conn.execute("CREATE INDEX ix_streams_track ON streams(track_id)")
        self._conn.commit()
        # From here on the model's SQL can only read.
        self._conn.set_authorizer(_authorize)

    def query(self, sql: str) -> tuple[pd.DataFrame, bool]:
        """Run one SELECT. Returns (rows, truncated). Raises ValueError on failure."""
        with self._lock:
            deadline = time.monotonic() + TIMEOUT_SECONDS
            self._conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
            try:
                cur = self._conn.execute(sql)
                if cur.description is None:
                    raise ValueError("Only SELECT queries are allowed.")
                rows = cur.fetchmany(MAX_ROWS + 1)
                columns = [d[0] for d in cur.description]
            except (sqlite3.Error, sqlite3.Warning) as exc:
                raise ValueError(str(exc)) from exc
            finally:
                self._conn.set_progress_handler(None, 0)
        return pd.DataFrame(rows[:MAX_ROWS], columns=columns), len(rows) > MAX_ROWS
