"""Machine-readable commands for the desktop app: `arbor api <command> [options]`.

Each prints JSON to stdout: one object for queries, and one object per line (events) for the long
jobs (scan, download, verify). Never prints a password, token or cookie. Never asks for input:
anything that needs the user (password, two-factor code) answers {"need": "login"} instead.
Long jobs stop cleanly when the app writes "stop" to stdin, or closes it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
from typing import Any, Callable

from . import __version__, archive, config, credentials, db, paths, summary
from .download import run_download
from .icloud import ICloud, ICloudError, SignInError
from .scan import run_scan
from .selection import Selection, plan as plan_selection
from .verify import run_verify

GB = 1024**3


def emit(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, default=str) + "\n")
    sys.stdout.flush()


def _account(cfg: config.Config) -> ICloud:
    if not cfg.apple_id:
        raise SignInError("No Apple Account set yet")
    account = ICloud(cfg.apple_id, paths.session_dir(), cfg.domain)
    account.sign_in(lambda: credentials.get_password(cfg.apple_id or ""), False, cfg.adp_web_access)
    return account


def _db():  # type: ignore[no-untyped-def]
    return db.connect(paths.db_path())


def _stop_event() -> threading.Event:
    """Set when the app writes "stop" to stdin, or closes it (the app quit)."""
    stop = threading.Event()

    def watch() -> None:
        try:
            while True:
                line = sys.stdin.readline()
                if line == "" or line.strip() == "stop":
                    stop.set()
                    return
        except (OSError, ValueError):  # no usable stdin (e.g. under a test runner): nothing to watch
            return

    threading.Thread(target=watch, daemon=True).start()
    return stop


# --- queries ------------------------------------------------------------------------------------

def status(_args: argparse.Namespace) -> int:
    cfg = config.load()
    disk = shutil.disk_usage(paths.data_dir())
    emit({
        "ok": True,
        "version": __version__,
        "apple_id": cfg.apple_id,
        "library": cfg.library,
        "adp_web_access": cfg.adp_web_access,
        "sign_in_method": cfg.sign_in_method,
        "signed_in_utc": cfg.signed_in_utc,
        "has_session": any(paths.session_dir().iterdir()),
        "password_saved": bool(cfg.apple_id and credentials.get_password(cfg.apple_id)),
        "data_dir": str(paths.data_dir()),
        "data_dir_free_bytes": disk.free,
        "inventory_exists": paths.db_path().exists(),
    })
    return 0


def session(_args: argparse.Namespace) -> int:
    """Contacts Apple to see whether the saved sign-in still works."""
    try:
        account = _account(config.load())
    except SignInError as error:
        emit({"ok": False, "need": "login", "message": str(error)})
        return 0
    emit({"ok": True, "trusted": account.is_trusted})
    return 0


def inventory(_args: argparse.Namespace) -> int:
    if not paths.db_path().exists():
        emit({"ok": True, "last_scan": None})
        return 0
    conn = _db()
    try:
        emit({"ok": True, **summary.data(conn)})
    finally:
        conn.close()
    return 0


def volumes(_args: argparse.Namespace) -> int:
    conn = _db()
    try:
        emit({"ok": True, "volumes": archive.describe(conn)})
    finally:
        conn.close()
    return 0


def add_volume(args: argparse.Namespace) -> int:
    if not args.path:
        emit({"ok": False, "message": "No folder given"})
        return 2
    conn = _db()
    try:
        keep = int((args.keep_free_gb if args.keep_free_gb is not None else 10) * GB)
        added = archive.add_volume(conn, args.path, keep)
        emit({"ok": True, **added})
        return 0
    except (ValueError, OSError) as error:
        emit({"ok": False, "message": str(error)})
        return 2
    finally:
        conn.close()


def set_keep_free(args: argparse.Namespace) -> int:
    conn = _db()
    try:
        archive.set_keep_free(conn, args.volume_id, int(args.keep_free_gb * GB))
        emit({"ok": True})
        return 0
    except (ValueError, TypeError) as error:
        emit({"ok": False, "message": str(error)})
        return 2
    finally:
        conn.close()


def plan(args: argparse.Namespace) -> int:
    try:
        sel = Selection.from_json(args.selection)
    except (ValueError, TypeError) as error:
        emit({"ok": False, "message": f"Invalid selection: {error}"})
        return 2
    conn = _db()
    try:
        vols = archive.describe(conn)
        room = sum(v["room_bytes"] or 0 for v in vols if v["online"])
        emit({"ok": True, **plan_selection(conn, sel), "room_bytes": room,
              "drives_online": sum(v["online"] for v in vols), "drives_total": len(vols)})
    finally:
        conn.close()
    return 0


# --- long jobs ----------------------------------------------------------------------------------

def _with_library(job: Callable[[Any, Any, config.Config], int]) -> int:
    cfg = config.load()
    try:
        source = _account(cfg).library(cfg.library)
    except SignInError as error:
        emit({"event": "error", "need": "login", "message": str(error)})
        return 3
    except ICloudError as error:
        emit({"event": "error", "message": str(error)})
        return 4
    conn = _db()
    try:
        return job(conn, source, cfg)
    except Exception as error:  # reported to the app; the job's own row says what happened
        emit({"event": "error", "message": f"{type(error).__name__}: {error}"})
        return 1
    finally:
        conn.close()


def scan(_args: argparse.Namespace) -> int:
    stop = _stop_event()

    def job(conn: Any, source: Any, cfg: config.Config) -> int:
        def progress(m: str, done: int, total: int | None) -> None:
            if stop.is_set():
                raise KeyboardInterrupt
            emit({"event": "progress", "message": m, "done": done, "total": total})

        try:
            result = run_scan(conn, source, cfg.library, progress=progress)
        except KeyboardInterrupt:
            emit({"event": "finished", "status": "stopped", "message": "Stopped. What was listed so far is kept."})
            return 130
        emit({"event": "finished", "status": "done", "scan_id": result.scan_id, "items": result.items, "albums": result.albums})
        return 0

    return _with_library(job)


def download(args: argparse.Namespace) -> int:
    try:
        sel = Selection.from_json(args.selection)
    except (ValueError, TypeError) as error:
        emit({"event": "error", "message": f"Invalid selection: {error}"})
        return 2
    stop = _stop_event()

    def job(conn: Any, source: Any, _cfg: config.Config) -> int:
        _keep_awake(True)
        try:
            result = run_download(conn, source, sel, emit, stop)
        finally:
            _keep_awake(False)
        return 0 if result["status"] in ("done", "stopped") else 1

    return _with_library(job)


def _keep_awake(on: bool) -> None:
    """Ask Windows not to sleep while a backup runs (the screen may still turn off)."""
    if sys.platform != "win32":
        return
    import ctypes

    es_continuous, es_system_required = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(es_continuous | (es_system_required if on else 0))


def verify(_args: argparse.Namespace) -> int:
    stop = _stop_event()
    conn = _db()
    try:
        run_verify(conn, emit, stop)
        return 0
    finally:
        conn.close()


def login(_args: argparse.Namespace) -> int:
    from . import signin

    return signin.login(emit)


def import_web_session(_args: argparse.Namespace) -> int:
    from . import signin

    return signin.import_web_session(emit)


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "status": status, "session": session, "inventory": inventory, "volumes": volumes,
    "add-volume": add_volume, "set-keep-free": set_keep_free, "plan": plan,
    "scan": scan, "download": download, "verify": verify,
    "login": login, "import-web-session": import_web_session,
}


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("api_command", choices=sorted(COMMANDS))
    p.add_argument("--path", help="add-volume: the archive folder")
    p.add_argument("--keep-free-gb", type=float, help="space to leave free on that drive")
    p.add_argument("--volume-id")
    p.add_argument("--selection", help="plan/download: JSON, see selection.Selection")
