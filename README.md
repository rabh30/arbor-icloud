# Arbor iCloud

A Windows app that keeps a complete, verified archive of an iCloud Photos library on your own
drives. It is an independent project, not made by Apple and not affiliated with or endorsed by Apple.

**Download:** the latest `Arbor iCloud_x.y.z_x64-setup.exe` from
[Releases](https://github.com/rabh30/arbor-icloud/releases). If Windows says "Windows protected
your PC", choose **More info → Run anyway**. No admin needed.

**Updates happen inside the app** (from 0.2.0): Settings → Updates and about → Check now (or the
pill under Settings when a new version is out) → Get the update → Install and restart. Arbor iCloud
downloads the new version itself, checks its signature, stops a running backup cleanly (it picks
up where it left off), installs, and opens again. You can turn automatic checks off there.

## What it does

- **Sign in** with your Apple Account, in a pop-up: either with the passkey on your iPhone, in
  Apple's own iCloud sign-in page (Windows shows a QR code to scan; Arbor never sees a password),
  or with your password and Apple's two-factor code. The password goes only to Apple and is kept
  only if you tick "Remember me" (in Windows Credential Manager). Arbor never turns off any Apple
  security setting, and works with Advanced Data Protection when "Access iCloud Data on the Web"
  is on.
- **Scan** the library (read-only): every photo and video with its parts (original, Live Photo
  video, edited version, RAW), your albums and folders, and iCloud's own counts.
- **Back up** what you choose: everything, photos or videos only, a range of years, chosen
  albums, with or without Live Photo videos, edits and RAW files. Files are saved as
  `Year\Month\name` with the date the photo was taken.
  - Downloads resume where they stopped; each file is hashed (SHA-256) and size-checked.
  - A file is never overwritten; same names get " (2)".
  - Arbor stops before a drive goes below the free space you choose. When the drives are full,
    add another drive and continue; drives are recognised by a marker file even if the letter changes.
  - Each drive has `arbor-manifest.jsonl` listing what's on it, so an archive stays readable
    without this PC.
- **Check** the archive: re-reads every file and compares it with its fingerprint. Anything missing
  or damaged is downloaded again on the next run (next to the old file, never replacing it).
- Nothing in iCloud is ever changed or deleted.

Your data stays on your PC: `%LOCALAPPDATA%\Arbor iCloud\` holds the sign-in session, the
inventory (`arbor.db`, SQLite) and `logs\`: `app.log` (starts, jobs, sign-in outcomes),
`updates.log` (every update step), `arbor.log` (the backend) and `crash.log`. Logs never hold a
password, a code or a sign-in cookie. A password is only stored if you ask, and then only in
Windows Credential Manager. Nothing is sent anywhere except to Apple, and update checks to GitHub.

## How it's built

| Part | What | Where |
|---|---|---|
| Desktop app | Tauri 2 (Rust) + React + TypeScript | `app/` |
| Backend | Python 3.12: sign-in, scan, downloads, verification | `backend/` |
| iCloud access | [icloudpd](https://github.com/icloud-photos-downloader/icloud_photos_downloader) v1.36.2 (MIT), only used from `backend/src/arbor_backend/icloud.py` | |

The app runs the backend as a separate program (bundled with PyInstaller into the installer) and
talks to it with JSON (`arbor api ...`).

## Developing

Needs Python 3.12, Git, Node.js, Rust (MSVC) and the Visual Studio C++ Build Tools.

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-build.txt
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m pytest          # offline tests with a fake iCloud; test files go to .dev\
cd ..\app
npm ci
npx tauri dev                           # runs the app against backend\.venv
```

PyPI only ships icloudpd for Windows as a compiled program with no importable code, so
`requirements.txt` installs it from the source of the v1.36.2 release (exact commit).

Build the installer: `scripts\build.ps1`. Publish a release: see [RELEASING.md](RELEASING.md).

## Backend commands

| Command | What it does |
|---|---|
| `arbor doctor` | Versions, data folder, free space, sign-in state |
| `arbor login --apple-id you@example.com [--remember] [--adp]` | Sign in in the terminal |
| `arbor scan` / `arbor summary` | Scan the library / report the last scan |
| `arbor logout` | Forget the saved password and session; keeps the inventory and archive |
| `arbor api status\|session\|inventory\|volumes\|plan\|add-volume\|set-keep-free\|scan\|download\|verify` | JSON interface used by the app |

## Licence

MIT, see [LICENSE](LICENSE). Bundled software: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
