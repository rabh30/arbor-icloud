from pathlib import Path

import pytest


def pytest_configure(config):
    """The temp folder (set in pyproject.toml) lives in the project's .dev folder; make sure it exists."""
    if config.option.basetemp:
        Path(config.option.basetemp).resolve().parent.mkdir(parents=True, exist_ok=True)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own Arbor data folder; nothing touches the real %LOCALAPPDATA%."""
    monkeypatch.setenv("ARBOR_DATA_DIR", str(tmp_path / "arbor-data"))
    return tmp_path / "arbor-data"
