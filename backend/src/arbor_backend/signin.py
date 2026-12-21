"""Sign-in for the desktop app, without a terminal window.

    arbor api login               password sign-in, then the code Apple asks for
    arbor api import-web-session  adopt a sign-in made in Apple's own iCloud page (e.g. a passkey)

Both read their input from stdin as JSON lines, never from the command line, so a password or
cookie never shows up in a process list. Nothing here logs or prints a password, code or cookie.

login protocol (one JSON object per line):
  app -> {"apple_id", "password", "remember", "adp", "domain"}
  arbor <- {"event": "need", "what": "code", "phones": [{"id", "number"}], "pushed": bool}
  app -> {"code": "123456"}  |  {"sms": phone_id}  |  "stop"
  arbor <- {"event": "need", "what": "code", ...} again after a wrong code ("wrong": true)
  arbor <- {"event": "need", "what": "device", "devices": [...]}  (older two-step accounts)
  app -> {"device": index}
  arbor <- {"event": "need", "what": "security_key"}  (accounts with FIDO keys: touch the key)
  arbor <- {"event": "finished", "status": "done", "trusted": bool}  |  {"event": "error", ...}
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable

from . import config, credentials, paths
from .icloud import ICloud, PendingSignIn, SignInError

Emit = Callable[[dict[str, Any]], None]


def _read_line() -> Any:
    line = sys.stdin.readline()
    if line == "":
        return "stop"
    line = line.strip()
    if line == "stop":
        return "stop"
    try:
        return json.loads(line)
    except ValueError:
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _remember_account(apple_id: str, domain: str, adp: bool, method: str) -> None:
    cfg = config.load()
    if cfg.apple_id and cfg.apple_id.lower() != apple_id.lower():
        # A different account: its saved password must not be used for this one.
        credentials.forget_password(cfg.apple_id)
    cfg.apple_id, cfg.domain, cfg.adp_web_access = apple_id, domain, adp
    cfg.sign_in_method, cfg.signed_in_utc = method, _now()
    config.save(cfg)


def _start(request: Any) -> tuple[str, str, bool, bool, str]:
    if not isinstance(request, dict):
        raise SignInError("The sign-in was cancelled.")
    apple_id = str(request.get("apple_id") or "").strip()
    if "@" not in apple_id and not apple_id.lstrip("+").isdigit():
        raise SignInError("Type the email (or phone number) of your Apple Account.")
    domain = "cn" if request.get("domain") == "cn" else "com"
    return apple_id, str(request.get("password") or ""), bool(request.get("remember")), bool(request.get("adp")), domain


def login(emit: Emit, read: Callable[[], Any] = _read_line, make_account: Callable[..., ICloud] = ICloud) -> int:
    try:
        apple_id, password, remember, adp, domain = _start(read())
        if not password:
            raise SignInError("Type your Apple Account password.")
        account = make_account(apple_id, paths.session_dir(), domain)
        pending = account.start_password_sign_in(password)
        if not _second_factor(pending, emit, read):
            emit({"event": "finished", "status": "stopped", "message": "Sign-in cancelled."})
            return 130
        trusted = pending.finish(adp)
    except SignInError as error:
        emit({"event": "error", "message": str(error)})
        return 3
    _remember_account(apple_id, domain, adp, "password")
    saved = False
    if remember:
        saved = credentials.save_password(apple_id, password)
    emit({"event": "finished", "status": "done", "trusted": trusted, "password_saved": saved})
    return 0


def _second_factor(pending: PendingSignIn, emit: Emit, read: Callable[[], Any]) -> bool:
    """Ask the app for whatever Apple wants. False when the user cancelled."""
    needs = pending.needs
    if needs is None:
        return True
    if needs == "2sa":
        devices = pending.devices_2sa()
        emit({"event": "need", "what": "device", "devices": devices})
        while True:
            answer = read()
            if answer == "stop":
                return False
            if isinstance(answer, dict) and isinstance(answer.get("device"), int) and 0 <= answer["device"] < len(devices):
                break
        index = answer["device"]
        if not pending.send_2sa(index):
            raise SignInError("Apple couldn't send the verification code. Try again later.")
        return _codes(lambda code: pending.check_code(code, index), emit, read, {"phones": [], "pushed": True})

    phones = pending.phones()
    if not phones:
        challenge = pending.security_key_challenge()
        if challenge:
            emit({"event": "need", "what": "security_key"})
            if not pending.confirm_security_key(challenge):
                raise SignInError("The security key wasn't confirmed.")
            return True
    pushed = pending.push_to_devices()

    def on_sms(phone_id: int) -> None:
        if not pending.send_sms(phone_id):
            raise SignInError("Apple couldn't send the text message. Use a code from your iPhone instead.")

    return _codes(pending.check_code, emit, read, {"phones": phones, "pushed": pushed}, on_sms)


def _codes(check: Callable[[str], bool], emit: Emit, read: Callable[[], Any], info: dict[str, Any],
           on_sms: Callable[[int], None] | None = None) -> bool:
    emit({"event": "need", "what": "code", **info})
    tries = 0
    while True:
        answer = read()
        if answer == "stop":
            return False
        if not isinstance(answer, dict):
            continue
        if on_sms and isinstance(answer.get("sms"), int):
            on_sms(answer["sms"])
            emit({"event": "need", "what": "code", **info, "sms_sent": True})
            continue
        code = str(answer.get("code") or "").strip()
        if len(code) != 6 or not code.isdigit():
            emit({"event": "need", "what": "code", **info, "wrong": True})
            continue
        if check(code):
            return True
        tries += 1
        if tries >= 5:
            raise SignInError("Too many wrong codes. Wait a few minutes and sign in again.")
        emit({"event": "need", "what": "code", **info, "wrong": True})


def import_web_session(emit: Emit, read: Callable[[], Any] = _read_line,
                       make_account: Callable[..., ICloud] = ICloud) -> int:
    """{"apple_id", "adp", "domain", "cookies": [...]} on stdin -> {"ok": ...} on stdout."""
    request = read()
    try:
        apple_id, _password, _remember, adp, domain = _start(request)
        cookies = request.get("cookies") if isinstance(request, dict) else None
        if not isinstance(cookies, list):
            raise SignInError("Apple's page didn't finish signing in. Try again.")
        account = make_account(apple_id, paths.session_dir(), domain)
        account.adopt_web_session(cookies, adp)
    except SignInError as error:
        emit({"ok": False, "message": str(error)})
        return 3
    _remember_account(apple_id, domain, adp, "passkey")
    emit({"ok": True, "trusted": account.is_trusted})
    return 0
