"""Command line for Phase 1: sign in, scan the library read-only, report.

    arbor doctor                     check this PC and Arbor's folders
    arbor login --apple-id ID        sign in (password and two-factor code typed here)
    arbor libraries                  list the photo libraries on the account
    arbor scan                       list the whole library into the local inventory (no downloads)
    arbor summary                    report what the last scan found
    arbor logout                     forget the saved password and Apple session
"""

from __future__ import annotations

import argparse
import getpass
import logging
import shutil
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version

from . import __version__, api, config, credentials, db, paths, summary
from .icloud import ICloud, ICloudError, SignInError
from .scan import run_scan


def _setup_logging(verbose: bool) -> None:
    handler = logging.FileHandler(paths.log_dir() / "arbor.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(logging.Formatter("%(message)s"))
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    logging.getLogger("arbor").addHandler(console)
    # icloudpd's own debug output includes request details; keep it out of our log.
    logging.getLogger("pyicloud_ipd").setLevel(logging.WARNING)


def _password_provider(apple_id: str, interactive: bool, typed: list[str]):  # type: ignore[no-untyped-def]
    def provide() -> str | None:
        saved = credentials.get_password(apple_id)
        if saved:
            return saved
        if not interactive:
            return None
        password = getpass.getpass(f"Apple Account password for {apple_id} (not shown): ")
        typed.append(password)
        return password or None

    return provide


def _sign_in(cfg: config.Config, interactive: bool) -> ICloud:
    if not cfg.apple_id:
        raise SignInError("No Apple Account yet. Run `arbor login --apple-id you@example.com` first.")
    account = ICloud(cfg.apple_id, paths.session_dir(), cfg.domain)
    account.sign_in(_password_provider(cfg.apple_id, interactive, []), interactive, cfg.adp_web_access)
    return account


def cmd_doctor(_args: argparse.Namespace) -> int:
    cfg = config.load()
    try:
        icloudpd_version = version("icloudpd")
    except PackageNotFoundError:
        icloudpd_version = "missing"
    sessions = list(paths.session_dir().glob("*"))
    free = shutil.disk_usage(paths.data_dir()).free / 1024**3
    print(f"Arbor iCloud backend {__version__}")
    print(f"Python        {sys.version.split()[0]}")
    print(f"icloudpd      {icloudpd_version}")
    print(f"Data folder   {paths.data_dir()}  ({free:,.1f} GB free)")
    print(f"Inventory     {paths.db_path()}  ({'exists' if paths.db_path().exists() else 'not yet'})")
    print(f"Apple Account {cfg.apple_id or 'not set'}  (library {cfg.library}, ADP web access {cfg.adp_web_access})")
    print(f"Session files {len(sessions)}")
    print(f"Password      {'saved in Windows Credential Manager' if cfg.apple_id and credentials.get_password(cfg.apple_id) else 'not saved'}")
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    cfg = config.load()
    if args.apple_id:
        cfg.apple_id = args.apple_id.strip()
    if args.adp:
        cfg.adp_web_access = True
    if args.domain:
        cfg.domain = args.domain
    if not cfg.apple_id:
        print("Give your Apple Account email: arbor login --apple-id you@example.com", file=sys.stderr)
        return 2
    typed: list[str] = []
    account = ICloud(cfg.apple_id, paths.session_dir(), cfg.domain)
    account.sign_in(_password_provider(cfg.apple_id, True, typed), True, cfg.adp_web_access)
    config.save(cfg)
    if args.remember and typed:
        if credentials.save_password(cfg.apple_id, typed[-1]):
            print("Password saved in Windows Credential Manager.")
        else:
            print("Could not save the password on this system; you'll be asked again when needed.")
    print(f"Signed in as {cfg.apple_id}. Trusted session: {'yes' if account.is_trusted else 'no'}.")
    print("Apple keeps this sign-in trusted for about two months; after that you'll be asked for a code again.")
    return 0


def cmd_libraries(_args: argparse.Namespace) -> int:
    account = _sign_in(config.load(), sys.stdin.isatty())
    for name in account.library_names():
        print(name)
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    cfg = config.load()
    library = args.library or cfg.library
    account = _sign_in(cfg, sys.stdin.isatty())
    source = account.library(library)
    conn = db.connect(paths.db_path())
    try:
        result = run_scan(conn, source, library, progress=lambda m, _d, _t: print(m, flush=True))
        print(f"\nScan #{result.scan_id} done: {result.items:,} items, {result.albums} albums.\n")
        print(summary.report(conn))
    finally:
        conn.close()
    return 0


def cmd_summary(_args: argparse.Namespace) -> int:
    if not paths.db_path().exists():
        print("No inventory yet. Run `arbor scan`.")
        return 1
    conn = db.connect(paths.db_path())
    try:
        print(summary.report(conn))
    finally:
        conn.close()
    return 0


def cmd_logout(_args: argparse.Namespace) -> int:
    cfg = config.load()
    if cfg.apple_id:
        credentials.forget_password(cfg.apple_id)
    removed = 0
    for f in paths.session_dir().glob("*"):
        if f.is_file():
            f.unlink()
            removed += 1
    print(f"Signed out: saved password forgotten, {removed} session file(s) removed. Your inventory is kept.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="arbor", description="Arbor iCloud backend (Phase 1)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    p = sub.add_parser("login")
    p.add_argument("--apple-id")
    p.add_argument("--remember", action="store_true", help="save the password in Windows Credential Manager")
    p.add_argument("--adp", action="store_true", help="the account has Advanced Data Protection")
    p.add_argument("--domain", choices=["com", "cn"])
    p.add_argument("--pause", action="store_true", help="wait for Enter before closing (used by the app)")
    p.set_defaults(func=cmd_login)
    sub.add_parser("libraries").set_defaults(func=cmd_libraries)
    p = sub.add_parser("scan")
    p.add_argument("--library", help="default: PrimarySync, your personal library")
    p.set_defaults(func=cmd_scan)
    sub.add_parser("summary").set_defaults(func=cmd_summary)
    sub.add_parser("logout").set_defaults(func=cmd_logout)
    p = sub.add_parser("api", help="JSON output for the desktop app")
    api.add_arguments(p)
    p.set_defaults(func=lambda a: api.COMMANDS[a.api_command](a))

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    code = _run(args)
    if getattr(args, "pause", False):
        print("\nYou can go back to Arbor iCloud now." if code == 0 else "")
        input("Press Enter to close this window...")
    return code


def _run(args: argparse.Namespace) -> int:
    try:
        return int(args.func(args))
    except SignInError as error:
        print(f"Sign-in problem: {error}", file=sys.stderr)
        return 3
    except ICloudError as error:
        print(f"iCloud problem: {error}", file=sys.stderr)
        return 4
    except sqlite3.Error as error:
        print(f"Inventory database problem: {error}", file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("\nStopped. What was listed so far is kept; run the scan again to finish.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
