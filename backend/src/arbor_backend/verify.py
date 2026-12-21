"""Check the archive: every recorded file is still there, the same size, with the same SHA-256.
Only reads the archive; never changes, moves or deletes a file."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from typing import Any, Callable

from . import archive
from .db import now_utc

CHUNK = 1024 * 1024


def run_verify(conn: sqlite3.Connection, emit: Callable[[dict[str, Any]], None], stop: threading.Event) -> dict[str, Any]:
    roots = {}
    for row in conn.execute("SELECT * FROM volumes").fetchall():
        roots[row["id"]] = archive.locate(conn, row)
    files = conn.execute(
        "SELECT asset_id, kind, volume_id, rel_path, size, sha256 FROM archive_files WHERE status = 'done' ORDER BY volume_id"
    ).fetchall()
    total_bytes = sum(f["size"] or 0 for f in files)
    counts = {"ok": 0, "missing": 0, "changed": 0, "offline": 0}
    checked_bytes = 0
    problems: list[dict[str, Any]] = []
    emit({"event": "start", "files_total": len(files), "bytes_total": total_bytes})

    for n, f in enumerate(files, 1):
        if stop.is_set():
            emit({"event": "finished", "status": "stopped", **counts, "problems": problems[:50]})
            return counts
        root = roots.get(f["volume_id"])
        if root is None:
            counts["offline"] += 1
            continue
        path = root / f["rel_path"]
        if not path.is_file():
            result = "missing"
        elif path.stat().st_size != f["size"]:
            result = "changed"
        else:
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                for block in iter(lambda: fh.read(CHUNK), b""):
                    if stop.is_set():
                        break
                    digest.update(block)
            if stop.is_set():
                continue
            result = "ok" if digest.hexdigest() == f["sha256"] else "changed"
        counts[result] += 1
        checked_bytes += f["size"] or 0
        if result != "ok":
            problems.append({"path": str(path), "result": result})
        with conn:
            conn.execute("UPDATE archive_files SET verified_utc = ?, verify_result = ? WHERE asset_id = ? AND kind = ?",
                         (now_utc(), result, f["asset_id"], f["kind"]))
            if result != "ok":
                # Download it again on the next backup run. The new copy gets its own name next to
                # whatever is there now; the existing file is left exactly as it is.
                conn.execute("UPDATE archive_files SET status = 'failed', last_error = ? WHERE asset_id = ? AND kind = ?",
                             (f"{result} in the archive", f["asset_id"], f["kind"]))
        if n % 25 == 0 or n == len(files):
            emit({"event": "progress", "files_done": n, "files_total": len(files),
                  "bytes_done": checked_bytes, "bytes_total": total_bytes, **counts})
    emit({"event": "finished", "status": "done", **counts, "problems": problems[:50]})
    return counts
