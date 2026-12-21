"""Entry point of the bundled backend (arbor-backend.exe), which the desktop app runs."""

from arbor_backend.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
