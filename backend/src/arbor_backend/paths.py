"""Where Arbor iCloud keeps its own data on this PC.

Everything lives under %LOCALAPPDATA%\\Arbor iCloud\\, which only the signed-in Windows user can read.
Nothing here is ever written into the photo archive or the source repository.
Set ARBOR_DATA_DIR to use another folder (the tests do this).
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Arbor iCloud"


def data_dir() -> Path:
    override = os.environ.get("ARBOR_DATA_DIR")
    if override:
        base = Path(override)
    else:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sub(name: str) -> Path:
    path = data_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_dir() -> Path:
    """Apple session cookies written by pyicloud_ipd. Treat as secret."""
    return _sub("session")


def log_dir() -> Path:
    return _sub("logs")


def db_path() -> Path:
    return data_dir() / "arbor.db"


def config_path() -> Path:
    return data_dir() / "config.json"
