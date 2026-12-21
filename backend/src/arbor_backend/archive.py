"""Archive drives ("volumes") and where each file goes on them.

Safety rules, enforced here:
- A file is never overwritten. If the target name exists, the new file gets " (2)", " (3)"...
  (os.rename on Windows refuses to replace an existing file, so this holds even in a race).
- Only Arbor's own temporary files (.arbor-partial/*.part) are ever deleted.
- Every finished file is also listed in arbor-manifest.jsonl on its drive, so an archive can be
  understood without this PC's database.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import string
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pyicloud_ipd.asset_version import ITEM_TYPE_EXTENSIONS

from . import paths
from .db import now_utc

MARKER = ".arbor-volume.json"
PARTIAL_DIR = ".arbor-partial"
MANIFEST = "arbor-manifest.jsonl"
GB = 1024**3
DEFAULT_KEEP_FREE = 10 * GB


class DriveFull(Exception):
    """No archive drive has room for the next file (after its keep-free space)."""


class NoDrive(Exception):
    """No archive drive is set up, or none of them is connected."""


@dataclass
class Volume:
    id: str
    label: str
    path: Path
    keep_free_bytes: int

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.path).free

    def room_bytes(self) -> int:
        """What Arbor may still use here."""
        return max(0, self.free_bytes() - self.keep_free_bytes)


def _read_marker(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("volume_id"), str) else None


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def add_volume(conn: sqlite3.Connection, folder: str, keep_free_bytes: int = DEFAULT_KEEP_FREE) -> dict[str, Any]:
    """Use a folder as an archive drive. Creates the folder if needed and writes the marker file.
    A folder that already has a marker (an archive made earlier) is reconnected, not reset."""
    path = Path(folder)
    if not path.is_absolute():
        raise ValueError("Choose a full folder path, like D:\\Photos Archive")
    if _is_inside(path, paths.data_dir()) or _is_inside(paths.data_dir(), path):
        raise ValueError("Choose a folder outside Arbor's own data folder")
    if path.exists() and not path.is_dir():
        raise ValueError("That path is a file, not a folder")
    if keep_free_bytes < 0:
        raise ValueError("Space to keep free can't be negative")
    path.mkdir(parents=True, exist_ok=True)

    marker = _read_marker(path)
    if marker:
        volume_id = marker["volume_id"]
    else:
        volume_id = uuid.uuid4().hex
        tmp = path / (MARKER + ".tmp")
        tmp.write_text(json.dumps({
            "volume_id": volume_id,
            "app": "Arbor iCloud",
            "created_utc": now_utc(),
            "note": "This folder is an Arbor iCloud archive. Keep this file so the app recognises it.",
        }, indent=2), encoding="utf-8")
        tmp.replace(path / MARKER)

    label = f"{path.drive or path.anchor} {path.name}".strip() if path.name else (path.drive or str(path))
    with conn:
        position = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM volumes").fetchone()[0]
        conn.execute(
            """INSERT INTO volumes (id, label, path, keep_free_bytes, added_utc, last_seen_utc, position)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET path = excluded.path, keep_free_bytes = excluded.keep_free_bytes,
                   last_seen_utc = excluded.last_seen_utc""",
            (volume_id, label, str(path), keep_free_bytes, now_utc(), now_utc(), position),
        )
    return {"id": volume_id, "path": str(path), "reconnected": bool(marker)}


def set_keep_free(conn: sqlite3.Connection, volume_id: str, keep_free_bytes: int) -> None:
    if keep_free_bytes < 0:
        raise ValueError("Space to keep free can't be negative")
    with conn:
        conn.execute("UPDATE volumes SET keep_free_bytes = ? WHERE id = ?", (keep_free_bytes, volume_id))


def locate(conn: sqlite3.Connection, row: sqlite3.Row) -> Path | None:
    """Where this volume is right now, or None if it isn't connected. Looks at the last known path,
    then at the same folder on other drive letters (an external drive can come back as E: or F:)."""
    last = Path(row["path"])
    candidates = [last]
    tail = Path(*last.parts[1:]) if last.drive else None
    if tail is not None:
        candidates += [Path(f"{letter}:\\") / tail for letter in string.ascii_uppercase if f"{letter}:" != last.drive]
    for candidate in candidates:
        if candidate != last and not os.path.exists(candidate.drive + "\\"):
            continue  # no such drive letter right now
        marker = _read_marker(candidate)
        if marker and marker["volume_id"] == row["id"]:
            if candidate != last or row["last_seen_utc"] is None:
                with conn:
                    conn.execute("UPDATE volumes SET path = ?, last_seen_utc = ? WHERE id = ?",
                                 (str(candidate), now_utc(), row["id"]))
            return candidate
    return None


def online_volumes(conn: sqlite3.Connection) -> list[Volume]:
    found = []
    for row in conn.execute("SELECT * FROM volumes ORDER BY position").fetchall():
        where = locate(conn, row)
        if where is not None:
            found.append(Volume(row["id"], row["label"], where, row["keep_free_bytes"]))
    return found


def pick_volume(volumes: list[Volume], needed: int) -> Volume:
    """The first drive, in fill order, with room for `needed` more bytes."""
    if not volumes:
        raise NoDrive("No archive drive is connected. Add one, or connect the drive you used before.")
    for v in volumes:
        if v.room_bytes() >= needed:
            return v
    raise DriveFull("The archive drives are full (after the space you chose to keep free). Add another drive to continue.")


def describe(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    for row in conn.execute("SELECT * FROM volumes ORDER BY position").fetchall():
        where = locate(conn, row)
        stored = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM archive_files WHERE volume_id = ? AND status = 'done'",
            (row["id"],),
        ).fetchone()
        free = shutil.disk_usage(where).free if where else None
        out.append({
            "id": row["id"],
            "label": row["label"],
            "path": str(where or row["path"]),
            "online": where is not None,
            "keep_free_bytes": row["keep_free_bytes"],
            "free_bytes": free,
            "room_bytes": None if free is None else max(0, free - row["keep_free_bytes"]),
            "files": stored[0],
            "bytes": stored[1],
            "last_seen_utc": row["last_seen_utc"],
        })
    return out


# --- names and places ---------------------------------------------------------------------------

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str) -> str:
    name = _BAD.sub("_", name).strip().rstrip(". ")
    stem = name.split(".")[0].upper()
    if not name:
        name = "unnamed"
    if stem in _RESERVED:
        name = "_" + name
    return name[:200]


def file_name(filename: str, kind: str, file_type: str) -> str:
    """Name on disk for one part of an item, next to its siblings:
    IMG_0001.HEIC, IMG_0001.MOV (Live Photo video), IMG_0001-edited.JPG, IMG_0001.DNG (RAW)."""
    base = safe_name(filename)
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    type_ext = ITEM_TYPE_EXTENSIONS.get(file_type) or ("MP4" if file_type == "public.mpeg-4" else "")
    if kind == "original":
        return base if ext or not type_ext else f"{base}.{type_ext}"
    if kind == "live":
        return f"{stem}.{type_ext or 'MOV'}"
    if kind == "edited":
        return f"{stem}-edited.{type_ext or ext or 'JPG'}"
    alt = f"{stem}.{type_ext}" if type_ext else f"{stem}-alt.{ext}"
    return alt if alt.lower() != base.lower() else f"{stem}-alt.{type_ext or ext}"


def date_dir(created_utc: str | None) -> Path:
    """Year\\Month in local time, the way the photo shows in the Photos app."""
    if not created_utc:
        return Path("Unknown date")
    try:
        local = datetime.fromisoformat(created_utc).astimezone()
    except (ValueError, OSError, OverflowError):
        return Path("Unknown date")
    return Path(f"{local.year:04d}") / f"{local.month:02d}"


def place(part: Path, root: Path, rel_dir: Path, name: str) -> Path:
    """Move a finished temporary file to its final name without ever replacing a file."""
    folder = root / rel_dir
    folder.mkdir(parents=True, exist_ok=True)
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    for n in range(1, 1000):
        candidate = name if n == 1 else f"{stem} ({n}){'.' + ext if ext else ''}"
        target = folder / candidate
        if target.exists():
            continue
        try:
            os.rename(part, target)
        except FileExistsError:
            continue
        return rel_dir / candidate
    raise OSError(f"Too many files named {name} in {folder}")


def append_manifest(root: Path, entry: dict[str, Any]) -> None:
    with open(root / MANIFEST, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()
        os.fsync(f.fileno())
