import json

from arbor_backend import api, cli, db, paths
from arbor_backend.icloud import AlbumInfo
from arbor_backend.scan import run_scan

from test_scan import FakeSource, make


def lines(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]


def test_status_without_account(capsys):
    assert cli.main(["api", "status"]) == 0
    (out,) = lines(capsys)
    assert out["ok"] and out["apple_id"] is None and out["has_session"] is False
    assert "password" not in json.dumps(out).replace("password_saved", "")


def test_session_and_scan_ask_for_login_instead_of_prompting(capsys):
    assert cli.main(["api", "session"]) == 0
    assert lines(capsys) == [{"ok": False, "need": "login", "message": "No Apple Account set yet"}]
    assert cli.main(["api", "scan"]) == 3
    assert lines(capsys)[0]["need"] == "login"


def test_expired_session_without_password_gives_a_plain_message(monkeypatch, tmp_path):
    from pyicloud_ipd.exceptions import PyiCloudFailedLoginException

    from arbor_backend import icloud

    class FakeService:
        def __init__(self, _domain, _id, password_provider, cookie_directory):
            password_provider()
            raise PyiCloudFailedLoginException("Run icloudpd with a password provider")

    monkeypatch.setattr(icloud, "PyiCloudService", FakeService)
    account = icloud.ICloud("someone@example.invalid", tmp_path)
    try:
        account.sign_in(lambda: None, interactive=False)
    except icloud.SignInError as error:
        assert "icloudpd" not in str(error) and "Sign in again" in str(error)
    else:
        raise AssertionError("expected SignInError")


def test_inventory_before_and_after_a_scan(capsys):
    assert cli.main(["api", "inventory"]) == 0
    assert lines(capsys) == [{"ok": True, "last_scan": None}]

    conn = db.connect(paths.db_path())
    run_scan(conn, FakeSource([make(i, live=i == 0) for i in range(5)] + [make(9, kind="video")],
                              {AlbumInfo("AL1", "Trips/Goa"): ["M0", "M1"]}), "PrimarySync")
    conn.close()

    assert cli.main(["api", "inventory"]) == 0
    (inv,) = lines(capsys)
    assert (inv["photos"], inv["videos"]) == (5, 1)
    assert inv["has_complete_scan"] is True
    goa = inv["albums"][0]
    assert goa["path"] == "Trips/Goa" and goa["items"] == 2 and goa["bytes"] == 1000 + 500 + 1001
    assert inv["total_bytes"] == sum(p["bytes"] for p in inv["parts"])


def test_scan_events_are_json_lines(capsys, monkeypatch):
    class FakeAccount:
        def library(self, _name):
            return FakeSource([make(i) for i in range(3)], {})

    monkeypatch.setattr(api, "_account", lambda _cfg: FakeAccount())
    assert cli.main(["api", "scan"]) == 0
    events = lines(capsys)
    assert events[0]["event"] == "progress"
    assert events[-1] == {"event": "finished", "status": "done", "scan_id": 1, "items": 3, "albums": 0}
