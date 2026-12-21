"""Small non-secret settings (which Apple Account, which library). Never holds a password or token."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from . import paths


@dataclass
class Config:
    apple_id: str | None = None
    domain: str = "com"  # "cn" for accounts in mainland China
    library: str = "PrimarySync"
    adp_web_access: bool = False  # set when the account has Advanced Data Protection
    sign_in_method: str | None = None  # "password" or "passkey", shown in the app
    signed_in_utc: str | None = None  # when that sign-in happened


def load() -> Config:
    try:
        raw = json.loads(paths.config_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return Config()
    known = {k: v for k, v in raw.items() if k in Config.__dataclass_fields__}
    return Config(**known)


def save(cfg: Config) -> None:
    target = paths.config_path()
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    tmp.replace(target)
