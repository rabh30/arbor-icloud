"""The local inventory: what is in iCloud, as last seen. SQLite in WAL mode.

Rows are never deleted when an item disappears from iCloud; they are marked (in_library = 0), so the
history of what was there stays. Holds file names and sizes, never passwords, tokens or URLs.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

from .icloud import AlbumInfo, RemoteAsset

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    library TEXT NOT NULL,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    status TEXT NOT NULL,            -- running | done | failed
    items_seen INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,             -- CPLMaster record name
    asset_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('photo', 'video')),
    created_utc TEXT,
    added_utc TEXT,
    width INTEGER,
    height INTEGER,
    is_screenshot INTEGER NOT NULL DEFAULT 0,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    in_library INTEGER NOT NULL DEFAULT 1,
    first_seen_scan INTEGER NOT NULL,
    last_seen_scan INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS assets_created ON assets (created_utc);
CREATE TABLE IF NOT EXISTS resources (
    asset_id TEXT NOT NULL REFERENCES assets (id),
    kind TEXT NOT NULL,              -- original | alternative | edited | live
    size INTEGER NOT NULL,
    file_type TEXT NOT NULL,
    checksum TEXT NOT NULL,
    PRIMARY KEY (asset_id, kind)
);
CREATE TABLE IF NOT EXISTS albums (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,              -- "Folder/Album"
    item_count INTEGER NOT NULL DEFAULT 0,
    in_library INTEGER NOT NULL DEFAULT 1,
    last_seen_scan INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS album_items (
    album_id TEXT NOT NULL REFERENCES albums (id),
    asset_id TEXT NOT NULL,
    PRIMARY KEY (album_id, asset_id)
);
CREATE TABLE IF NOT EXISTS smart_counts (
    scan_id INTEGER NOT NULL REFERENCES scans (id),
    name TEXT NOT NULL,
    item_count INTEGER,              -- NULL when iCloud would not say
    PRIMARY KEY (scan_id, name)
);
-- v2: the archive. A volume is one destination folder, recognised by the marker file in it,
-- so a drive that comes back with another letter is still the same volume.
CREATE TABLE IF NOT EXISTS volumes (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    path TEXT NOT NULL,              -- where it was last seen
    keep_free_bytes INTEGER NOT NULL,
    added_utc TEXT NOT NULL,
    last_seen_utc TEXT,
    position INTEGER NOT NULL        -- fill order
);
CREATE TABLE IF NOT EXISTS archive_files (
    asset_id TEXT NOT NULL,
    kind TEXT NOT NULL,              -- original | alternative | edited | live
    status TEXT NOT NULL,            -- done | failed
    volume_id TEXT REFERENCES volumes (id),
    rel_path TEXT,
    size INTEGER,
    sha256 TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    downloaded_utc TEXT,
    verified_utc TEXT,
    verify_result TEXT,              -- ok | missing | changed
    PRIMARY KEY (asset_id, kind)
);
CREATE INDEX IF NOT EXISTS archive_files_volume ON archive_files (volume_id, status);
CREATE TABLE IF NOT EXISTS download_runs (
    id INTEGER PRIMARY KEY,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    status TEXT NOT NULL,            -- running | done | stopped | drive_full | failed
    selection TEXT NOT NULL,
    files_done INTEGER NOT NULL DEFAULT 0,
    bytes_done INTEGER NOT NULL DEFAULT 0,
    files_failed INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
"""


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(SCHEMA)
    found = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if found is None:
        conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.commit()
    elif int(found["value"]) > SCHEMA_VERSION:
        raise RuntimeError("This database was made by a newer Arbor iCloud. Update the app first.")
    elif int(found["value"]) < SCHEMA_VERSION:
        # Older versions only lack tables, which the CREATE IF NOT EXISTS above just added.
        conn.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
        conn.commit()
    return conn


def start_scan(conn: sqlite3.Connection, library: str) -> int:
    cur = conn.execute(
        "INSERT INTO scans (library, started_utc, status) VALUES (?, ?, 'running')", (library, now_utc())
    )
    conn.commit()
    return int(cur.lastrowid)  # type: ignore[arg-type]


def upsert_assets(conn: sqlite3.Connection, scan_id: int, assets: Iterable[RemoteAsset]) -> int:
    n = 0
    with conn:
        for a in assets:
            conn.execute(
                """INSERT INTO assets (id, asset_id, filename, kind, created_utc, added_utc, width, height,
                                       is_screenshot, is_favorite, in_library, first_seen_scan, last_seen_scan)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                   ON CONFLICT (id) DO UPDATE SET
                       asset_id = excluded.asset_id, filename = excluded.filename, kind = excluded.kind,
                       created_utc = excluded.created_utc, added_utc = excluded.added_utc,
                       width = excluded.width, height = excluded.height,
                       is_screenshot = excluded.is_screenshot, is_favorite = excluded.is_favorite,
                       in_library = 1, last_seen_scan = excluded.last_seen_scan""",
                (a.id, a.asset_id, a.filename, a.kind, a.created_utc, a.added_utc, a.width, a.height,
                 int(a.is_screenshot), int(a.is_favorite), scan_id, scan_id),
            )
            conn.execute("DELETE FROM resources WHERE asset_id = ?", (a.id,))
            conn.executemany(
                "INSERT INTO resources (asset_id, kind, size, file_type, checksum) VALUES (?, ?, ?, ?, ?)",
                [(a.id, r.kind, r.size, r.file_type, r.checksum) for r in a.resources],
            )
            n += 1
        conn.execute("UPDATE scans SET items_seen = items_seen + ? WHERE id = ?", (n, scan_id))
    return n


def save_album(conn: sqlite3.Connection, scan_id: int, album: AlbumInfo, member_ids: list[str]) -> None:
    with conn:
        conn.execute(
            """INSERT INTO albums (id, path, item_count, in_library, last_seen_scan) VALUES (?, ?, ?, 1, ?)
               ON CONFLICT (id) DO UPDATE SET path = excluded.path, item_count = excluded.item_count,
                   in_library = 1, last_seen_scan = excluded.last_seen_scan""",
            (album.id, album.path, len(member_ids), scan_id),
        )
        conn.execute("DELETE FROM album_items WHERE album_id = ?", (album.id,))
        conn.executemany(
            "INSERT OR IGNORE INTO album_items (album_id, asset_id) VALUES (?, ?)",
            [(album.id, asset_id) for asset_id in member_ids],
        )


def save_smart_counts(conn: sqlite3.Connection, scan_id: int, counts: dict[str, int | None]) -> None:
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO smart_counts (scan_id, name, item_count) VALUES (?, ?, ?)",
            [(scan_id, name, count) for name, count in counts.items()],
        )


def finish_scan(conn: sqlite3.Connection, scan_id: int, complete: bool, error: str | None = None) -> None:
    """Mark items not seen as gone, but only after a complete scan: a scan cut short proves nothing."""
    with conn:
        if complete:
            conn.execute("UPDATE assets SET in_library = 0 WHERE last_seen_scan < ?", (scan_id,))
            conn.execute("UPDATE albums SET in_library = 0 WHERE last_seen_scan < ?", (scan_id,))
        conn.execute(
            "UPDATE scans SET finished_utc = ?, status = ?, error = ? WHERE id = ?",
            (now_utc(), "done" if complete else "failed", error, scan_id),
        )
