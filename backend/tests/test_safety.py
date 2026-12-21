"""Guards for the security rules: data stays in Arbor's folder, passwords never go to plain files."""

import sys

from arbor_backend import config, credentials, paths


def test_data_stays_in_the_configured_folder(isolated_data_dir):
    for p in (paths.session_dir(), paths.log_dir(), paths.db_path(), paths.config_path()):
        assert isolated_data_dir in p.parents


def test_config_never_has_a_password_field():
    cfg = config.Config(apple_id="someone@example.com")
    config.save(cfg)
    text = paths.config_path().read_text(encoding="utf-8").lower()
    assert "password" not in text and "token" not in text
    assert config.load().apple_id == "someone@example.com"


def test_password_backend_is_windows_credential_manager_only():
    backend = credentials._backend()
    if sys.platform == "win32":
        assert type(backend).__name__ == "WinVaultKeyring"
    else:
        assert backend is None
