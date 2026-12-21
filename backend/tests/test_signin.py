"""In-app sign-in: password + code over stdin, and adopting a sign-in made in Apple's page.
Apple is faked; nothing here contacts Apple or touches Windows Credential Manager."""

import http.cookiejar
import json

import pytest

from arbor_backend import config, credentials, icloud, paths, signin

ID = "someone@example.invalid"
SECRET = "correct horse battery staple"


@pytest.fixture(autouse=True)
def fake_vault(monkeypatch):
    vault: dict[str, str] = {}
    monkeypatch.setattr(credentials, "save_password", lambda a, p: vault.__setitem__(a, p) or True)
    monkeypatch.setattr(credentials, "forget_password", lambda a: vault.pop(a, None) is not None)
    monkeypatch.setattr(credentials, "get_password", lambda a: vault.get(a))
    return vault


class FakeService:
    """Just enough of PyiCloudService. `needs_code`: Apple wants a 2FA code."""

    needs_code = True
    phones = [type("P", (), {"id": 7, "obfuscated_number": "(•••) •••-••12"})()]
    instances: list["FakeService"] = []

    def __init__(self, domain, apple_id, password_provider, cookie_directory):
        self.cookie_directory = cookie_directory
        self.validated = False
        self.sms_sent: list[int] = []
        self.data = {}
        session_file = f"{cookie_directory}/{''.join(c for c in apple_id if c.isalnum() or c == '_')}.session"
        try:
            token = json.load(open(session_file, encoding="utf-8")).get("session_token")
        except OSError:
            token = None
        if token:  # a saved session: Apple checks the cookies
            jar = http.cookiejar.LWPCookieJar(session_file[: -len(".session")])
            jar.load(ignore_discard=True, ignore_expires=True)
            if any(c.name == "X-APPLE-WEBAUTH-TOKEN" and c.value == "good" for c in jar):
                self.validated = True
                self.data = {"dsInfo": {"hsaVersion": 2, "hasICloudQualifyingDevice": True}, "hsaTrustedBrowser": True}
                FakeService.instances.append(self)
                return
        password = password_provider()
        if password != SECRET:
            raise icloud.PyiCloudFailedLoginException("Invalid email/password combination.")
        self.data = {"dsInfo": {"hsaVersion": 2, "hasICloudQualifyingDevice": True},
                     "hsaTrustedBrowser": not self.needs_code}
        FakeService.instances.append(self)

    @property
    def requires_2fa(self):
        return not self.data["hsaTrustedBrowser"]

    requires_2sa = requires_2fa

    @property
    def is_trusted_session(self):
        return self.data["hsaTrustedBrowser"]

    def get_trusted_phone_numbers(self):
        return self.phones

    def trigger_push_notification(self):
        return True

    def send_2fa_code_sms(self, phone_id):
        self.sms_sent.append(phone_id)
        return True

    def validate_2fa_code(self, code):
        if code == "123456":
            self.data["hsaTrustedBrowser"] = True
            return True
        return False

    def validate_2fa_code_sms(self, phone_id, code):
        return self.validate_2fa_code(code)

    def request_pcs_consent(self, _app):
        self.data["pcs"] = True


@pytest.fixture(autouse=True)
def fake_apple(monkeypatch):
    FakeService.instances = []
    FakeService.needs_code = True
    monkeypatch.setattr(icloud, "PyiCloudService", FakeService)


def run(fn, answers):
    events = []
    queue = list(answers)

    def read():
        return queue.pop(0) if queue else "stop"

    code = fn(events.append, read)
    return code, events


def test_password_then_code_signs_in_and_remembers(fake_vault):
    start = {"apple_id": ID, "password": SECRET, "remember": True, "adp": False}
    code, events = run(signin.login, [start, {"code": "000000"}, {"code": "123456"}])
    assert code == 0
    assert [e.get("what") or e["event"] for e in events] == ["code", "code", "finished"]
    assert events[0]["phones"] == [{"id": 7, "number": "(•••) •••-••12"}] and events[0]["pushed"]
    assert events[1]["wrong"] is True
    assert events[-1] == {"event": "finished", "status": "done", "trusted": True, "password_saved": True}
    assert fake_vault == {ID: SECRET}
    cfg = config.load()
    assert cfg.apple_id == ID and cfg.sign_in_method == "password" and cfg.signed_in_utc
    # the password is never echoed back to the app
    assert SECRET not in json.dumps(events)


def test_text_message_then_code():
    start = {"apple_id": ID, "password": SECRET}
    code, events = run(signin.login, [start, {"sms": 7}, {"code": "123456"}])
    assert code == 0 and events[1]["sms_sent"] is True
    assert FakeService.instances[-1].sms_sent == [7]


def test_wrong_password_and_cancel(fake_vault):
    code, events = run(signin.login, [{"apple_id": ID, "password": "nope"}])
    assert code == 3 and events == [{"event": "error", "message": "Apple didn't accept that email and password."}]
    code, events = run(signin.login, [{"apple_id": ID, "password": SECRET, "remember": True}, "stop"])
    assert code == 130 and events[-1]["status"] == "stopped"
    assert fake_vault == {} and config.load().apple_id is None


def test_no_code_needed_and_adp():
    FakeService.needs_code = False
    code, events = run(signin.login, [{"apple_id": ID, "password": SECRET, "adp": True}])
    assert code == 0 and events == [{"event": "finished", "status": "done", "trusted": True, "password_saved": False}]
    assert FakeService.instances[-1].data["pcs"] is True
    assert config.load().adp_web_access is True


def test_switching_account_forgets_the_old_password(fake_vault):
    fake_vault["old@example.invalid"] = "old"
    config.save(config.Config(apple_id="old@example.invalid"))
    FakeService.needs_code = False
    assert run(signin.login, [{"apple_id": ID, "password": SECRET}])[0] == 0
    assert "old@example.invalid" not in fake_vault


def cookie(name, value, domain=".icloud.com"):
    return {"name": name, "value": value, "domain": domain, "path": "/", "secure": True,
            "http_only": True, "expires": None}


def test_web_session_is_stored_where_icloudpd_reads_it():
    cookies = [cookie("X-APPLE-WEBAUTH-TOKEN", "good"), cookie("X-APPLE-WEBAUTH-USER", "u"),
               cookie("tracker", "x", ".example.com")]
    code, events = run(signin.import_web_session, [{"apple_id": ID, "cookies": cookies}])
    assert code == 0 and events == [{"ok": True, "trusted": True}]
    assert FakeService.instances[-1].validated
    jar = http.cookiejar.LWPCookieJar(str(paths.session_dir() / "someoneexampleinvalid"))
    jar.load(ignore_discard=True, ignore_expires=True)
    assert sorted(c.name for c in jar) == ["X-APPLE-WEBAUTH-TOKEN", "X-APPLE-WEBAUTH-USER"]
    assert config.load().sign_in_method == "passkey"


def test_web_session_apple_refuses_leaves_nothing_behind():
    code, events = run(signin.import_web_session, [{"apple_id": ID, "cookies": [cookie("X-APPLE-WEBAUTH-TOKEN", "expired")]}])
    assert code == 3 and not events[0]["ok"]
    assert list(paths.session_dir().iterdir()) == []
    assert config.load().apple_id is None


def test_web_session_without_apple_cookies():
    code, events = run(signin.import_web_session, [{"apple_id": ID, "cookies": [cookie("a", "b", ".example.com")]}])
    assert code == 3 and events[0]["message"].startswith("Apple's page didn't finish")
