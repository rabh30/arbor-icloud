"""What the inventory holds: counts and sizes, as data (for the app) or as text (for the terminal).
Read-only."""

from __future__ import annotations

import sqlite3
from typing import Any

GB = 1024**3


def data(conn: sqlite3.Connection) -> dict[str, Any]:
    scan = conn.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 1").fetchone()
    if scan is None:
        return {"last_scan": None}
    last_done = conn.execute("SELECT id FROM scans WHERE status = 'done' ORDER BY id DESC LIMIT 1").fetchone()

    kinds = {r["kind"]: r["n"] for r in conn.execute(
        "SELECT kind, COUNT(*) AS n FROM assets WHERE in_library = 1 GROUP BY kind")}
    parts = [dict(r) for r in conn.execute(
        """SELECT r.kind, COUNT(*) AS files, SUM(r.size) AS bytes FROM resources r
           JOIN assets a ON a.id = r.asset_id WHERE a.in_library = 1
           GROUP BY r.kind ORDER BY bytes DESC""")]
    by_kind_bytes = {r["kind"]: r["bytes"] for r in conn.execute(
        """SELECT a.kind, SUM(r.size) AS bytes FROM assets a JOIN resources r ON r.asset_id = a.id
           WHERE a.in_library = 1 GROUP BY a.kind""")}
    years = [dict(r) for r in conn.execute(
        """SELECT COALESCE(substr(a.created_utc, 1, 4), 'unknown') AS year,
                  SUM(a.kind = 'photo') AS photos, SUM(a.kind = 'video') AS videos,
                  SUM((SELECT COALESCE(SUM(size), 0) FROM resources r WHERE r.asset_id = a.id)) AS bytes
           FROM assets a WHERE a.in_library = 1 GROUP BY year ORDER BY year""")]
    albums = [dict(r) for r in conn.execute(
        """SELECT al.id, al.path, al.item_count AS items,
                  COALESCE(SUM(r.size), 0) AS bytes
           FROM albums al
           LEFT JOIN album_items ai ON ai.album_id = al.id
           LEFT JOIN resources r ON r.asset_id = ai.asset_id
           WHERE al.in_library = 1 GROUP BY al.id ORDER BY al.path""")]
    archived = conn.execute(
        """SELECT COUNT(*) AS files, COALESCE(SUM(f.size), 0) AS bytes,
                  COUNT(DISTINCT f.asset_id) AS items
           FROM archive_files f JOIN assets a ON a.id = f.asset_id
           WHERE f.status = 'done' AND a.in_library = 1""").fetchone()
    failed = conn.execute("SELECT COUNT(*) FROM archive_files WHERE status = 'failed'").fetchone()[0]
    check = conn.execute(
        """SELECT MAX(verified_utc) AS checked_utc, SUM(verify_result = 'ok') AS ok,
                  SUM(status = 'failed' AND verify_result IS NOT NULL AND verify_result != 'ok') AS problems,
                  SUM(verified_utc IS NULL AND status = 'done') AS unchecked
           FROM archive_files""").fetchone()
    run = conn.execute("SELECT started_utc, finished_utc, status FROM download_runs ORDER BY id DESC LIMIT 1").fetchone()
    smart_scan = last_done["id"] if last_done else scan["id"]
    smart = {r["name"]: r["item_count"] for r in conn.execute(
        "SELECT name, item_count FROM smart_counts WHERE scan_id = ?", (smart_scan,))}

    return {
        "last_scan": dict(scan),
        "has_complete_scan": last_done is not None,
        "photos": kinds.get("photo", 0),
        "videos": kinds.get("video", 0),
        "photo_bytes": by_kind_bytes.get("photo", 0) or 0,
        "video_bytes": by_kind_bytes.get("video", 0) or 0,
        "total_bytes": sum((p["bytes"] or 0) for p in parts),
        "total_files": sum(p["files"] for p in parts),
        "archived_files": archived["files"],
        "archived_bytes": archived["bytes"],
        "archived_items": archived["items"],
        "failed_files": failed,
        "last_check": {"checked_utc": check["checked_utc"], "ok": check["ok"] or 0,
                       "problems": check["problems"] or 0, "unchecked": check["unchecked"] or 0},
        "last_run": dict(run) if run else None,
        "parts": parts,
        "years": years,
        "albums": albums,
        "icloud_counts": smart,
    }


def _gb(n: int | None) -> str:
    return f"{(n or 0) / GB:,.1f} GB"


def report(conn: sqlite3.Connection) -> str:
    d = data(conn)
    scan = d["last_scan"]
    if scan is None:
        return "No scan yet. Run `arbor scan`."
    lines = [
        f"Last scan #{scan['id']} of {scan['library']}: {scan['status']}, "
        f"started {scan['started_utc']}, {scan['items_seen']:,} items listed",
    ]
    if scan["status"] != "done":
        lines.append(f"  (unfinished: {scan['error'] or 'interrupted'})")
    lines.append(f"\nIn the library: {d['photos']:,} photos, {d['videos']:,} videos")
    lines.append("\nSize by part (what a full backup would download):")
    for p in d["parts"]:
        lines.append(f"  {p['kind']:<12} {p['files']:>8,} files  {_gb(p['bytes']):>10}")
    lines.append(f"  {'total':<12} {'':>8}        {_gb(d['total_bytes']):>10}")
    lines.append("\nBy year taken:")
    for y in d["years"]:
        lines.append(f"  {y['year']}  {y['photos'] + y['videos']:>7,} items  {_gb(y['bytes']):>10}")
    if d["icloud_counts"]:
        lines.append("\niCloud's own counts:")
        for name in sorted(d["icloud_counts"]):
            count = d["icloud_counts"][name]
            lines.append(f"  {name:<18} {'unavailable' if count is None else f'{count:,}'}")
    lines.append(f"\nAlbums ({len(d['albums'])}):")
    for a in d["albums"]:
        lines.append(f"  {a['path']:<48} {a['items']:>7,}  {_gb(a['bytes']):>10}")
    return "\n".join(lines)
