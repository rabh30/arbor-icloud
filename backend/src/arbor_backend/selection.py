"""What the user chose to back up, and what that means in files and bytes."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from typing import Any

PARTS = ("original", "live", "edited", "alternative")


@dataclass
class Selection:
    media: str = "all"  # all | photo | video
    year_from: int | None = None
    year_to: int | None = None
    album_ids: list[str] | None = None  # None: whole library
    parts: list[str] = field(default_factory=lambda: list(PARTS))

    @classmethod
    def from_json(cls, text: str | None) -> "Selection":
        raw = json.loads(text) if text else {}
        if not isinstance(raw, dict):
            raise ValueError("selection must be a JSON object")
        sel = cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
        if sel.media not in ("all", "photo", "video"):
            raise ValueError("media must be all, photo or video")
        sel.parts = [p for p in sel.parts if p in PARTS]
        if "original" not in sel.parts:
            sel.parts.insert(0, "original")  # an archive always has the original
        for y in (sel.year_from, sel.year_to):
            if y is not None and not (1800 <= int(y) <= 3000):
                raise ValueError("year out of range")
        if sel.album_ids is not None and not isinstance(sel.album_ids, list):
            raise ValueError("album_ids must be a list")
        return sel

    def to_json(self) -> str:
        return json.dumps(asdict(self))


def _where(sel: Selection) -> tuple[str, list[Any]]:
    clauses = ["a.in_library = 1", f"r.kind IN ({','.join('?' * len(sel.parts))})"]
    params: list[Any] = list(sel.parts)
    if sel.media != "all":
        clauses.append("a.kind = ?")
        params.append(sel.media)
    if sel.year_from is not None:
        clauses.append("CAST(substr(a.created_utc, 1, 4) AS INTEGER) >= ?")
        params.append(int(sel.year_from))
    if sel.year_to is not None:
        clauses.append("CAST(substr(a.created_utc, 1, 4) AS INTEGER) <= ?")
        params.append(int(sel.year_to))
    if sel.album_ids is not None:
        ids = sel.album_ids or ["-none-"]
        clauses.append(f"a.id IN (SELECT asset_id FROM album_items WHERE album_id IN ({','.join('?' * len(ids))}))")
        params += ids
    return " AND ".join(clauses), params


def wanted(conn: sqlite3.Connection, sel: Selection) -> list[sqlite3.Row]:
    """Parts in the selection that aren't in the archive yet."""
    where, params = _where(sel)
    return conn.execute(
        f"""SELECT r.asset_id, r.kind, r.size, r.file_type, a.filename, a.created_utc, a.kind AS media
            FROM resources r JOIN assets a ON a.id = r.asset_id
            LEFT JOIN archive_files f ON f.asset_id = r.asset_id AND f.kind = r.kind AND f.status = 'done'
            WHERE {where} AND f.asset_id IS NULL
            ORDER BY a.created_utc DESC""",
        params,
    ).fetchall()


def plan(conn: sqlite3.Connection, sel: Selection) -> dict[str, Any]:
    where, params = _where(sel)
    row = conn.execute(
        f"""SELECT COUNT(DISTINCT a.id) AS items,
                   COUNT(DISTINCT CASE WHEN a.kind = 'photo' THEN a.id END) AS photos,
                   COUNT(DISTINCT CASE WHEN a.kind = 'video' THEN a.id END) AS videos,
                   COUNT(*) AS files, COALESCE(SUM(r.size), 0) AS bytes,
                   COUNT(f.asset_id) AS done_files, COALESCE(SUM(CASE WHEN f.asset_id IS NOT NULL THEN r.size END), 0) AS done_bytes
            FROM resources r JOIN assets a ON a.id = r.asset_id
            LEFT JOIN archive_files f ON f.asset_id = r.asset_id AND f.kind = r.kind AND f.status = 'done'
            WHERE {where}""",
        params,
    ).fetchone()
    d = dict(row)
    d["todo_files"] = d["files"] - d["done_files"]
    d["todo_bytes"] = d["bytes"] - d["done_bytes"]
    return d
