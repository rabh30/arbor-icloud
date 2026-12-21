"""The download engine: brings the selected parts from iCloud into the archive.

For each file: pick a drive with room -> stream into .arbor-partial/<id>.part while hashing
(SHA-256) -> check the size against what iCloud reported -> move to Year\\Month\\name without
replacing anything -> set the file date -> write the manifest line -> record it in the database.

Downloads resume: a stopped or failed file keeps its .part and continues from that byte.
When the drives are full the run stops cleanly before the next file ("drive_full"); add a drive
and start again, and new files go to the new drive.
Read-only towards iCloud: nothing is ever deleted or changed there.
"""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol

from . import archive
from .archive import DriveFull, NoDrive, Volume
from .db import now_utc
from .icloud import RemoteAsset
from .selection import Selection, wanted

log = logging.getLogger("arbor.download")

CHUNK = 1024 * 1024
MAX_FAILURES_IN_A_ROW = 12  # then something is wrong beyond one file (sign-in expired, offline)


class Response(Protocol):
    status_code: int
    headers: Mapping[str, str]

    def iter_content(self, chunk_size: int) -> Iterator[bytes]: ...
    def close(self) -> None: ...


class DownloadSource(Protocol):
    def iter_downloadable(self) -> Iterator[tuple[RemoteAsset, dict[str, str]]]: ...
    def open(self, url: str, start: int = 0) -> Response: ...


class Stopped(Exception):
    pass


class FileError(Exception):
    """This one file couldn't be downloaded now; it's retried on the next run."""


@dataclass
class Want:
    asset_id: str
    kind: str
    size: int
    file_type: str
    filename: str
    created_utc: str | None


def _range_start(resp: Response) -> int | None:
    cr = resp.headers.get("Content-Range")
    if cr is None:
        return 0 if resp.status_code == 200 else None
    m = re.fullmatch(r"bytes (\d+)-\d+/\d+", str(cr))
    return int(m.group(1)) if m else None


def _disk_full(error: OSError) -> bool:
    return error.errno == errno.ENOSPC or getattr(error, "winerror", None) in (39, 112)


class Progress:
    def __init__(self, emit: Callable[[dict[str, Any]], None], files_total: int, bytes_total: int) -> None:
        self.emit = emit
        self.files_total, self.bytes_total = files_total, bytes_total
        self.files_done = self.files_failed = 0
        self.bytes_done = 0  # finished files
        self.in_flight = 0  # bytes of the current file so far
        self.current = ""
        self.volume = ""
        self._last = 0.0
        self._window: list[tuple[float, int]] = []
        self._received = 0

    def received(self, n: int) -> None:
        self._received += n
        self.in_flight += n
        self.tick()

    def tick(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last < 0.5:
            return
        self._last = now
        self._window.append((now, self._received))
        self._window = [(t, b) for t, b in self._window if now - t <= 10]
        t0, b0 = self._window[0]
        speed = (self._received - b0) / (now - t0) if now - t0 >= 1 else None
        self.emit({
            "event": "progress",
            "files_done": self.files_done, "files_total": self.files_total, "files_failed": self.files_failed,
            "bytes_done": self.bytes_done + self.in_flight, "bytes_total": self.bytes_total,
            "speed": speed, "current": self.current, "volume": self.volume,
        })


def run_download(
    conn: sqlite3.Connection,
    source: DownloadSource,
    sel: Selection,
    emit: Callable[[dict[str, Any]], None],
    stop: threading.Event,
) -> dict[str, Any]:
    wants = {(r["asset_id"], r["kind"]): Want(r["asset_id"], r["kind"], r["size"], r["file_type"], r["filename"], r["created_utc"])
             for r in wanted(conn, sel)}
    run_id = int(conn.execute("INSERT INTO download_runs (started_utc, status, selection) VALUES (?, 'running', ?)",
                              (now_utc(), sel.to_json())).lastrowid)  # type: ignore[arg-type]
    conn.commit()
    progress = Progress(emit, len(wants), sum(w.size for w in wants.values()))
    emit({"event": "start", "run_id": run_id, "files_total": progress.files_total, "bytes_total": progress.bytes_total})

    def finish(status: str, error: str | None = None) -> dict[str, Any]:
        with conn:
            conn.execute(
                """UPDATE download_runs SET finished_utc = ?, status = ?, files_done = ?, bytes_done = ?,
                       files_failed = ?, error = ? WHERE id = ?""",
                (now_utc(), status, progress.files_done, progress.bytes_done, progress.files_failed, error, run_id),
            )
        progress.tick(force=True)
        result = {"event": "finished", "status": status, "run_id": run_id, "files_done": progress.files_done,
                  "files_failed": progress.files_failed, "bytes_done": progress.bytes_done,
                  "not_found": len(wants) if status == "done" else 0, "message": error}
        emit(result)
        return result

    if not wants:
        return finish("done")
    volumes = archive.online_volumes(conn)
    if not volumes:
        return finish("failed", "No archive drive is connected. Add one first.")

    failures_in_a_row = 0
    try:
        for asset, links in source.iter_downloadable():
            if stop.is_set():
                raise Stopped
            for kind in ("original", "live", "edited", "alternative"):
                want = wants.pop((asset.id, kind), None)
                if want is None:
                    continue
                url = links.get(kind)
                progress.current, progress.in_flight = archive.file_name(want.filename, kind, want.file_type), 0
                try:
                    if not url:
                        raise FileError("iCloud gave no download link for it")
                    vol = _drive_with_part(volumes, want) or archive.pick_volume(volumes, want.size)
                    progress.volume = vol.label
                    _fetch(conn, source, vol, want, url, stop, progress)
                    progress.files_done += 1
                    progress.bytes_done += want.size
                    failures_in_a_row = 0
                except (FileError, OSError) as error:
                    if isinstance(error, OSError) and _disk_full(error):
                        raise DriveFull(str(error)) from error
                    _record_failure(conn, want, error)
                    progress.files_failed += 1
                    failures_in_a_row += 1
                    if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                        return finish("failed", f"{MAX_FAILURES_IN_A_ROW} files in a row failed; last: {error}. "
                                                "Check the connection and sign-in, then start again.")
                progress.in_flight = 0
                progress.tick()
            if not wants:
                break
    except Stopped:
        return finish("stopped", "Stopped. Finished files are kept; the current one resumes next time.")
    except DriveFull as error:
        return finish("drive_full", str(error))
    except NoDrive as error:
        return finish("failed", str(error))
    return finish("done")


def _record_failure(conn: sqlite3.Connection, want: Want, error: Exception) -> None:
    log.warning("Could not download %s (%s): %s", want.filename, want.kind, error)
    with conn:
        conn.execute(
            """INSERT INTO archive_files (asset_id, kind, status, attempts, last_error) VALUES (?, ?, 'failed', 1, ?)
               ON CONFLICT (asset_id, kind) DO UPDATE SET attempts = attempts + 1, last_error = excluded.last_error
               WHERE status != 'done'""",
            (want.asset_id, want.kind, str(error)[:500]),
        )


def _part_name(want: Want) -> str:
    return hashlib.sha1(f"{want.asset_id}/{want.kind}".encode()).hexdigest() + ".part"


def _drive_with_part(volumes: list[Volume], want: Want) -> Volume | None:
    """A drive that already holds part of this file and has room for the rest: resume there."""
    for v in volumes:
        part = v.path / archive.PARTIAL_DIR / _part_name(want)
        if part.exists() and v.room_bytes() >= want.size - part.stat().st_size:
            return v
    return None


def _fetch(conn: sqlite3.Connection, source: DownloadSource, vol: Volume, want: Want, url: str,
           stop: threading.Event, progress: Progress) -> None:
    partial = vol.path / archive.PARTIAL_DIR
    partial.mkdir(exist_ok=True)
    part = partial / _part_name(want)

    digest = hashlib.sha256()
    have = 0
    if part.exists():
        have = part.stat().st_size
        if have > want.size:  # can't be a prefix of the file; our own temp file, safe to drop
            part.unlink()
            have = 0
        else:
            with open(part, "rb") as f:
                for block in iter(lambda: f.read(CHUNK), b""):
                    digest.update(block)
    progress.in_flight = have

    stalls = 0
    while have < want.size:
        if stop.is_set():
            raise Stopped
        before = have
        try:
            resp = source.open(url, have)
        except OSError as error:  # requests' network errors are OSErrors too
            raise FileError(f"network: {error}") from error
        try:
            if resp.status_code not in (200, 206):
                raise FileError(f"iCloud answered {resp.status_code}")
            start = _range_start(resp)
            if start != have:
                if start != 0:
                    raise FileError(f"iCloud sent bytes from {start} instead of {have}")
                digest, have = hashlib.sha256(), 0  # server ignored the resume: start over
                progress.in_flight = 0
            with open(part, "ab" if have else "wb") as f:
                for chunk in resp.iter_content(CHUNK):
                    if stop.is_set():
                        raise Stopped
                    if not chunk:
                        continue
                    if have + len(chunk) > want.size:
                        raise FileError("iCloud sent more data than the file's size")
                    f.write(chunk)
                    digest.update(chunk)
                    have += len(chunk)
                    progress.received(len(chunk))
        except OSError as error:
            if _disk_full(error):
                raise
            raise FileError(f"network or disk: {error}") from error
        finally:
            resp.close()
        if have == before:
            stalls += 1
            if stalls >= 3:
                raise FileError("the download keeps stopping without data")

    rel = archive.place(part, vol.path, archive.date_dir(want.created_utc),
                        archive.file_name(want.filename, want.kind, want.file_type))
    final = vol.path / rel
    if want.created_utc:
        try:
            ts = datetime.fromisoformat(want.created_utc).timestamp()
            os.utime(final, (ts, ts))
        except (ValueError, OSError, OverflowError):
            pass
    sha = digest.hexdigest()
    archive.append_manifest(vol.path, {
        "asset_id": want.asset_id, "kind": want.kind, "path": str(rel).replace("\\", "/"),
        "size": want.size, "sha256": sha, "created_utc": want.created_utc, "downloaded_utc": now_utc(),
    })
    with conn:
        conn.execute(
            """INSERT INTO archive_files (asset_id, kind, status, volume_id, rel_path, size, sha256, attempts, downloaded_utc)
               VALUES (?, ?, 'done', ?, ?, ?, ?, 1, ?)
               ON CONFLICT (asset_id, kind) DO UPDATE SET status = 'done', volume_id = excluded.volume_id,
                   rel_path = excluded.rel_path, size = excluded.size, sha256 = excluded.sha256,
                   attempts = attempts + 1, last_error = NULL, downloaded_utc = excluded.downloaded_utc""",
            (want.asset_id, want.kind, vol.id, str(rel), want.size, sha, now_utc()),
        )

