"""The download engine against a fake iCloud. Test drives are folders under pytest's temp dir
(inside the project, see pyproject.toml); nothing real is touched."""

import hashlib
import json
import os
import threading
from pathlib import Path

import pytest

from arbor_backend import archive, db, paths
from arbor_backend.download import run_download
from arbor_backend.icloud import AlbumInfo, RemoteAsset, Resource
from arbor_backend.scan import run_scan
from arbor_backend.selection import Selection, plan
from arbor_backend.verify import run_verify


def content(name: str, size: int) -> bytes:
    return (hashlib.sha256(name.encode()).digest() * (size // 32 + 1))[:size]


class Item:
    def __init__(self, i, kind="photo", live=False, edited=False, year=2024, size=3000, name=None):
        self.id = f"M{i}"
        self.name = name or (f"IMG_{i:04}.HEIC" if kind == "photo" else f"IMG_{i:04}.MOV")
        self.kind = kind
        self.created = f"{year}-07-15T12:00:00+00:00"
        self.parts = {"original": content(f"{i}o", size)}
        if live:
            self.parts["live"] = content(f"{i}l", size // 2)
        if edited:
            self.parts["edited"] = content(f"{i}e", size // 3)

    TYPES = {"original": "public.heic", "live": "com.apple.quicktime-movie", "edited": "public.jpeg"}

    def remote(self):
        types = dict(self.TYPES, original="public.heic" if self.kind == "photo" else "com.apple.quicktime-movie")
        res = tuple(Resource(k, len(v), types[k], "x") for k, v in self.parts.items())
        return RemoteAsset(self.id, "A" + self.id, self.name, self.kind, self.created, None, 1, 1, False, False, res)


class FakeResp:
    def __init__(self, body, status, start, total):
        self.body, self.status_code = body, status
        self.headers = {} if status == 200 else {"Content-Range": f"bytes {start}-{total - 1}/{total}"}
        self.closed = False

    def iter_content(self, chunk_size):
        for i in range(0, len(self.body), 1000):
            yield self.body[i:i + 1000]

    def close(self):
        self.closed = True


class FakeICloud:
    """Serves items like iCloud: listing with links, ranged GETs. Options simulate bad behaviour."""

    def __init__(self, items, albums=None, ignore_range=False, fail_urls=(), cut_after=None):
        self.items, self.albums = items, albums or {}
        self.ignore_range, self.fail_urls, self.cut_after = ignore_range, set(fail_urls), cut_after
        self.requests = []

    # scan side
    def iter_all(self):
        return (it.remote() for it in self.items)

    def user_albums(self):
        return list(self.albums)

    def iter_album_member_ids(self, album):
        return iter(self.albums[album])

    def smart_counts(self):
        return {"Library": len(self.items)}

    # download side
    def iter_downloadable(self):
        for it in self.items:
            yield it.remote(), {k: f"https://example.invalid/{it.id}/{k}" for k in it.parts}

    def open(self, url, start=0):
        self.requests.append((url, start))
        if url in self.fail_urls:
            return FakeResp(b"", 500, 0, 0)
        _, _, _, mid, kind = url.split("/")
        data = next(it for it in self.items if it.id == mid).parts[kind]
        if self.ignore_range or start == 0:
            body, status, s = data, 200, 0
        else:
            body, status, s = data[start:], 206, start
        if self.cut_after is not None:
            body = body[: self.cut_after]
        return FakeResp(body, status, s, len(data))


@pytest.fixture
def conn():
    c = db.connect(paths.db_path())
    yield c
    c.close()


@pytest.fixture
def drives(tmp_path, monkeypatch):
    """Fake capacities per test drive: free space = capacity - what's in the folder."""
    capacity = {}

    def free_bytes(self):
        used = sum(f.stat().st_size for f in Path(self.path).rglob("*") if f.is_file())
        return capacity.get(Path(self.path).name, 10**12) - used

    monkeypatch.setattr(archive.Volume, "free_bytes", free_bytes)

    def make(name, cap=None, keep_free=0):
        if cap is not None:
            capacity[name] = cap
        return tmp_path / name, keep_free

    return make


def scan(conn, fake):
    run_scan(conn, fake, "PrimarySync")


def download(conn, fake, sel=None, stop=None):
    events = []
    result = run_download(conn, fake, sel or Selection(), events.append, stop or threading.Event())
    return result, events


def test_full_download_places_hashes_and_records_everything(conn, drives):
    fake = FakeICloud([Item(1, live=True), Item(2, edited=True), Item(3, kind="video", year=2019)])
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)

    result, events = download(conn, fake)

    assert result["status"] == "done" and result["files_done"] == 5 and result["files_failed"] == 0
    assert events[0]["files_total"] == 5
    month = path / "2024" / "07"
    assert sorted(p.name for p in month.iterdir()) == ["IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0002-edited.JPG", "IMG_0002.HEIC"]
    assert (path / "2019" / "07" / "IMG_0003.MOV").read_bytes() == fake.items[2].parts["original"]
    rows = conn.execute("SELECT * FROM archive_files WHERE status = 'done'").fetchall()
    assert len(rows) == 5
    for r in rows:
        f = path / r["rel_path"]
        assert hashlib.sha256(f.read_bytes()).hexdigest() == r["sha256"]
    manifest = [json.loads(line) for line in (path / archive.MANIFEST).read_text().splitlines()]
    assert len(manifest) == 5
    assert abs(os.path.getmtime(month / "IMG_0001.HEIC") - 1721044800) < 2  # taken date, not today
    assert not list((path / archive.PARTIAL_DIR).iterdir())

    again, events = download(conn, fake)
    assert again["status"] == "done" and events[0]["files_total"] == 0


def test_stop_keeps_the_partial_file_and_the_next_run_resumes(conn, drives):
    fake = FakeICloud([Item(1, size=50_000)])
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)

    stop = threading.Event()

    class StopAfterFirstChunk(FakeICloud):
        def open(self, url, start=0):
            resp = super().open(url, start)
            inner = resp.iter_content

            def chunks(chunk_size):
                for i, c in enumerate(inner(chunk_size)):
                    if i == 3:
                        stop.set()
                    yield c

            resp.iter_content = chunks
            return resp

    first, _ = download(conn, StopAfterFirstChunk(fake.items), stop=stop)
    assert first["status"] == "stopped"
    parts = list((path / archive.PARTIAL_DIR).iterdir())
    kept = parts[0].stat().st_size
    assert len(parts) == 1 and 0 < kept < 50_000

    second, _ = download(conn, fake)
    assert second["status"] == "done"
    assert fake.requests == [("https://example.invalid/M1/original", kept)]  # resumed, not restarted
    row = conn.execute("SELECT * FROM archive_files").fetchone()
    assert (path / row["rel_path"]).read_bytes() == fake.items[0].parts["original"]
    assert row["sha256"] == hashlib.sha256(fake.items[0].parts["original"]).hexdigest()


def test_server_ignoring_resume_and_short_responses_still_give_the_exact_file(conn, drives):
    items = [Item(1, size=20_000)]
    scan(conn, FakeICloud(items))
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)

    class Flaky(FakeICloud):
        """First answer stops after 7000 bytes; later answers ignore the range (send everything)."""

        def open(self, url, start=0):
            self.cut_after = 7000 if not self.requests else None
            self.ignore_range = bool(self.requests)
            return super().open(url, start)

    fake = Flaky(items)
    result, _ = download(conn, fake)
    assert result["status"] == "done"
    assert [s for _, s in fake.requests] == [0, 7000]
    row = conn.execute("SELECT * FROM archive_files").fetchone()
    assert (path / row["rel_path"]).read_bytes() == items[0].parts["original"]
    assert row["sha256"] == hashlib.sha256(items[0].parts["original"]).hexdigest()


def test_an_existing_file_is_never_overwritten(conn, drives):
    fake = FakeICloud([Item(1)])
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)
    mine = path / "2024" / "07" / "IMG_0001.HEIC"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"the user's own file")

    download(conn, fake)

    assert mine.read_bytes() == b"the user's own file"
    assert (mine.parent / "IMG_0001 (2).HEIC").read_bytes() == fake.items[0].parts["original"]


def test_full_drive_pauses_then_continues_on_the_next_drive(conn, drives):
    fake = FakeICloud([Item(i, size=4000) for i in range(1, 6)])
    scan(conn, fake)
    a, keep = drives("A", cap=10_000)
    archive.add_volume(conn, str(a), keep)

    first, _ = download(conn, fake)
    assert first["status"] == "drive_full" and first["files_done"] == 2

    b, keep = drives("B")
    archive.add_volume(conn, str(b), keep)
    second, _ = download(conn, fake)
    assert second["status"] == "done" and second["files_done"] == 3
    per_drive = dict(conn.execute("SELECT v.label, COUNT(*) FROM archive_files f JOIN volumes v ON v.id = f.volume_id GROUP BY v.id").fetchall())
    assert sorted(per_drive.values()) == [2, 3]


def test_keep_free_space_is_respected(conn, drives):
    fake = FakeICloud([Item(1, size=4000), Item(2, size=4000)])
    scan(conn, fake)
    a, _ = drives("A", cap=12_000)
    archive.add_volume(conn, str(a), keep_free_bytes=5_000)
    result, _ = download(conn, fake)
    assert result["status"] == "drive_full" and result["files_done"] == 1


def test_failures_are_recorded_and_other_files_continue(conn, drives):
    items = [Item(1), Item(2), Item(3)]
    fake = FakeICloud(items, fail_urls={"https://example.invalid/M2/original"})
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)

    result, _ = download(conn, fake)
    assert result["files_done"] == 2 and result["files_failed"] == 1
    failed = conn.execute("SELECT * FROM archive_files WHERE status = 'failed'").fetchone()
    assert failed["asset_id"] == "M2" and "500" in failed["last_error"]

    retry, _ = download(conn, FakeICloud(items))
    assert retry["files_done"] == 1 and retry["files_failed"] == 0


def test_no_drive_means_no_download(conn):
    fake = FakeICloud([Item(1)])
    scan(conn, fake)
    result, _ = download(conn, fake)
    assert result["status"] == "failed" and "drive" in result["message"]
    assert fake.requests == []


def test_selection_and_plan(conn, drives):
    items = [Item(1, live=True), Item(2, kind="video", year=2019), Item(3, year=2021)]
    fake = FakeICloud(items, albums={AlbumInfo("AL", "Trips/Goa"): ["M3"]})
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)

    assert plan(conn, Selection())["files"] == 4
    assert plan(conn, Selection(media="video"))["items"] == 1
    assert plan(conn, Selection(year_from=2020, year_to=2022))["items"] == 1
    assert plan(conn, Selection(album_ids=["AL"]))["items"] == 1
    assert plan(conn, Selection(parts=["original"]))["files"] == 3

    download(conn, fake, Selection(media="photo", parts=["original"]))
    p = plan(conn, Selection())
    assert (p["done_files"], p["todo_files"]) == (2, 2)


def test_verify_finds_missing_and_changed_files_and_changes_nothing(conn, drives):
    fake = FakeICloud([Item(1), Item(2), Item(3)])
    scan(conn, fake)
    path, keep = drives("A")
    archive.add_volume(conn, str(path), keep)
    download(conn, fake)
    month = path / "2024" / "07"
    (month / "IMG_0001.HEIC").unlink()
    changed = month / "IMG_0002.HEIC"
    changed.write_bytes(b"x" * changed.stat().st_size)
    before = {p: p.read_bytes() for p in month.iterdir()}

    events = []
    counts = run_verify(conn, events.append, threading.Event())

    assert counts == {"ok": 1, "missing": 1, "changed": 1, "offline": 0}
    assert {p: p.read_bytes() for p in month.iterdir()} == before
    assert {e["result"] for e in events[-1]["problems"]} == {"missing", "changed"}

    # The next backup brings both back; the damaged file is left as it is, the fresh copy goes next to it.
    result, _ = download(conn, fake)
    assert result["files_done"] == 2
    assert changed.read_bytes() == before[changed]
    assert (month / "IMG_0001.HEIC").read_bytes() == fake.items[0].parts["original"]
    assert (month / "IMG_0002 (2).HEIC").read_bytes() == fake.items[1].parts["original"]


def test_volumes_are_recognised_by_their_marker(conn, tmp_path, isolated_data_dir):
    with pytest.raises(ValueError):
        archive.add_volume(conn, "relative\\folder")
    with pytest.raises(ValueError):
        archive.add_volume(conn, str(isolated_data_dir / "inside"))
    first = archive.add_volume(conn, str(tmp_path / "Archive"))
    again = archive.add_volume(conn, str(tmp_path / "Archive"))
    assert first["id"] == again["id"] and again["reconnected"]
    assert len(archive.describe(conn)) == 1


def test_names_on_disk():
    assert archive.file_name("IMG_1.HEIC", "original", "public.heic") == "IMG_1.HEIC"
    assert archive.file_name("IMG_1.HEIC", "live", "com.apple.quicktime-movie") == "IMG_1.MOV"
    assert archive.file_name("IMG_1.HEIC", "edited", "public.jpeg") == "IMG_1-edited.JPG"
    assert archive.file_name("IMG_1.JPG", "alternative", "com.adobe.raw-image") == "IMG_1.DNG"
    assert archive.file_name("IMG_1.DNG", "alternative", "com.adobe.raw-image") == "IMG_1-alt.DNG"
    assert archive.safe_name('a:b/c*?.jpg') == "a_b_c__.jpg"
    assert archive.safe_name("CON.jpg") == "_CON.jpg"
    assert archive.date_dir(None) == Path("Unknown date")
