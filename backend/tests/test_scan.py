import pytest

from arbor_backend import db, paths, summary
from arbor_backend.icloud import AlbumInfo, RemoteAsset, Resource
from arbor_backend.scan import run_scan


def make(i, kind="photo", live=False):
    parts = [Resource("original", 1000 + i, "public.heic", f"c{i}")]
    if live:
        parts.append(Resource("live", 500, "com.apple.quicktime-movie", f"l{i}"))
    return RemoteAsset(f"M{i}", f"A{i}", f"IMG_{i:04}.HEIC", kind, f"20{10 + i % 10}-05-01T10:00:00+00:00",
                       None, 100, 100, False, i % 2 == 0, tuple(parts))


class FakeSource:
    def __init__(self, assets, albums, fail_after=None):
        self.assets, self.albums, self.fail_after = assets, albums, fail_after

    def iter_all(self):
        for n, a in enumerate(self.assets):
            if self.fail_after is not None and n == self.fail_after:
                raise ConnectionError("network dropped")
            yield a

    def user_albums(self):
        return list(self.albums)

    def iter_album_member_ids(self, album):
        return iter(self.albums[album])

    def smart_counts(self):
        return {"Library": len(self.assets), "Hidden": None}


@pytest.fixture
def conn():
    c = db.connect(paths.db_path())
    yield c
    c.close()


def count(conn, sql, *args):
    return conn.execute(sql, args).fetchone()[0]


def test_scan_lists_items_parts_and_albums(conn):
    assets = [make(i, live=i < 3) for i in range(1200)] + [make(5000, kind="video")]
    trips = AlbumInfo("AL1", "Trips/Goa")
    src = FakeSource(assets, {trips: ["M1", "M2", "M3"], AlbumInfo("AL2", "Empty"): []})

    result = run_scan(conn, src, "PrimarySync")

    assert (result.items, result.albums) == (1201, 2)
    assert count(conn, "SELECT COUNT(*) FROM assets WHERE in_library = 1") == 1201
    assert count(conn, "SELECT COUNT(*) FROM resources WHERE kind = 'live'") == 3
    assert count(conn, "SELECT item_count FROM albums WHERE path = 'Trips/Goa'") == 3
    assert count(conn, "SELECT status FROM scans WHERE id = ?", result.scan_id) == "done"
    text = summary.report(conn)
    assert "1,200 photos, 1 videos" in text and "Trips/Goa" in text and "unavailable" in text


def test_rescan_marks_missing_items_but_keeps_their_rows(conn):
    run_scan(conn, FakeSource([make(i) for i in range(10)], {}), "PrimarySync")
    run_scan(conn, FakeSource([make(i) for i in range(8)], {}), "PrimarySync")
    assert count(conn, "SELECT COUNT(*) FROM assets") == 10
    assert count(conn, "SELECT COUNT(*) FROM assets WHERE in_library = 0") == 2


def test_interrupted_scan_keeps_progress_and_marks_nothing_missing(conn):
    run_scan(conn, FakeSource([make(i) for i in range(1000)], {}), "PrimarySync")
    with pytest.raises(ConnectionError):
        run_scan(conn, FakeSource([make(i) for i in range(1000)], {}, fail_after=600), "PrimarySync")
    assert count(conn, "SELECT COUNT(*) FROM assets WHERE in_library = 1") == 1000
    last = conn.execute("SELECT status, error FROM scans ORDER BY id DESC").fetchone()
    assert last["status"] == "failed" and "network dropped" in last["error"]


def test_database_refuses_newer_schema(conn):
    conn.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    conn.commit()
    with pytest.raises(RuntimeError):
        db.connect(paths.db_path())
