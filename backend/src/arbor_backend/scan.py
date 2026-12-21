"""Read-only scan: list everything in the iCloud library into the local inventory. Downloads nothing."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable, Iterator, Protocol

from . import db
from .icloud import AlbumInfo, RemoteAsset

BATCH = 500


class LibrarySource(Protocol):
    def iter_all(self) -> Iterator[RemoteAsset]: ...
    def user_albums(self) -> list[AlbumInfo]: ...
    def iter_album_member_ids(self, album: AlbumInfo) -> Iterator[str]: ...
    def smart_counts(self) -> dict[str, int | None]: ...


@dataclass
class ScanResult:
    scan_id: int
    items: int
    albums: int


def run_scan(
    conn: sqlite3.Connection,
    source: LibrarySource,
    library: str,
    progress: Callable[[str, int, int | None], None] = lambda _msg, _done, _total: None,
) -> ScanResult:
    """progress(message, items listed so far, items iCloud says the library has or None)."""
    scan_id = db.start_scan(conn, library)
    items = 0
    try:
        progress("Asking iCloud how many items there are", 0, None)
        counts = source.smart_counts()
        db.save_smart_counts(conn, scan_id, counts)
        expected = counts.get("Library")

        batch: list[RemoteAsset] = []
        for asset in source.iter_all():
            batch.append(asset)
            if len(batch) >= BATCH:
                items += db.upsert_assets(conn, scan_id, batch)
                batch.clear()
                progress(f"Listed {items:,} items", items, expected)
        items += db.upsert_assets(conn, scan_id, batch)
        progress(f"Listed {items:,} items", items, expected)

        albums = source.user_albums()
        for n, album in enumerate(albums, 1):
            members = list(source.iter_album_member_ids(album))
            db.save_album(conn, scan_id, album, members)
            progress(f"Album {n} of {len(albums)}: {album.path}", items, expected)
    except BaseException as error:  # also Ctrl+C: record the scan as unfinished, keep what was saved
        db.finish_scan(conn, scan_id, complete=False, error=type(error).__name__ + ": " + str(error))
        raise
    db.finish_scan(conn, scan_id, complete=True)
    return ScanResult(scan_id, items, len(albums))
