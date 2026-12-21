"""Apple password storage, only in Windows Credential Manager.

We use the Windows backend directly instead of keyring's automatic choice: icloudpd pulls in
keyrings.alt, whose backends can write passwords to plain files. Arbor never does that, so on any
other system remembering a password is simply not offered.
"""

from __future__ import annotations

import sys

SERVICE = "Arbor iCloud"


def _backend():  # type: ignore[no-untyped-def]
    if sys.platform != "win32":
        return None
    from keyring.backends.Windows import WinVaultKeyring

    return WinVaultKeyring()


def available() -> bool:
    return _backend() is not None


def get_password(apple_id: str) -> str | None:
    backend = _backend()
    if backend is None:
        return None
    try:
        return backend.get_password(SERVICE, apple_id)
    except Exception:  # a broken vault must not block signing in by typing the password
        return None


def save_password(apple_id: str, password: str) -> bool:
    backend = _backend()
    if backend is None:
        return False
    backend.set_password(SERVICE, apple_id, password)
    return True


def forget_password(apple_id: str) -> bool:
    backend = _backend()
    if backend is None:
        return False
    try:
        backend.delete_password(SERVICE, apple_id)
    except Exception:
        return False
    return True
