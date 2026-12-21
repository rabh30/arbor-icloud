"""Bundle the backend and Python into backend/dist/arbor-backend/ (arbor-backend.exe + its files).
The desktop app ships that folder inside its installer. Run from the backend folder:

    .venv\\Scripts\\python build_backend.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
WORK = HERE / "build"


def main() -> int:
    # Keep PyInstaller's cache inside the project.
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(WORK / "pyinstaller-config")
    shutil.rmtree(DIST / "arbor-backend", ignore_errors=True)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--console",
        "--name", "arbor-backend",
        "--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(WORK),
        "--paths", str(HERE / "src"),
        # Loaded by name at runtime, so PyInstaller can't see them:
        "--hidden-import", "keyring.backends.Windows",
        "--collect-submodules", "pyicloud_ipd",
        "--collect-data", "tzdata",
        "--collect-data", "certifi",
        # icloudpd's optional web interface isn't used by Arbor.
        "--exclude-module", "flask", "--exclude-module", "waitress",
        "--exclude-module", "tkinter",
        str(HERE / "packaging" / "arbor_backend_main.py"),
    ]
    result = subprocess.run(cmd, cwd=HERE)
    if result.returncode != 0:
        return result.returncode
    exe = DIST / "arbor-backend" / "arbor-backend.exe"
    check = subprocess.run([str(exe), "api", "status"], capture_output=True, text=True,
                           env={**os.environ, "ARBOR_DATA_DIR": str(WORK / "smoke-data")})
    print("smoke test:", check.returncode, check.stdout.strip()[:200], check.stderr.strip()[-500:])
    return check.returncode


if __name__ == "__main__":
    raise SystemExit(main())
