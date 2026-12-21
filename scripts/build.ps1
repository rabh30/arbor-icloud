# Builds the Windows installer on this PC: tests, the bundled backend, then the app.
# Output: app\src-tauri\target\release\bundle\nsis\Arbor iCloud_<version>_x64-setup.exe
#
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1 [-SkipTests]
#
# Needs: Python 3.12 with backend\.venv set up (see README), Node.js, Rust, VS C++ Build Tools.
# If .secrets\updater.key exists the installer is also signed for the auto-updater.
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$env:Path = "C:\Program Files\nodejs;$env:USERPROFILE\.cargo\bin;$env:Path"
$env:PIP_CACHE_DIR = "$root\.dev\pip-cache"
$py = "$root\backend\.venv\Scripts\python.exe"

Push-Location "$root\backend"
try {
    if (-not $SkipTests) {
        & $py -m pytest -q
        if ($LASTEXITCODE) { throw "Backend tests failed" }
    }
    & $py build_backend.py
    if ($LASTEXITCODE) { throw "Bundling the backend failed" }
} finally { Pop-Location }

$key = "$root\.secrets\updater.key"
$extra = @()
if (Test-Path $key) {
    $env:TAURI_SIGNING_PRIVATE_KEY = (Get-Content $key -Raw).Trim()
    $env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = (Get-Content "$key.password" -Raw).Trim()
} else {
    Write-Warning "No update key in .secrets: building an installer without update signatures."
    $extra = @("--config", '{"bundle":{"createUpdaterArtifacts":false}}')
}

Push-Location "$root\app"
try {
    npm ci --no-fund --no-audit
    if ($LASTEXITCODE) { throw "npm ci failed" }
    npx tauri build @extra
    if ($LASTEXITCODE) { throw "App build failed" }
} finally {
    Pop-Location
    Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY, Env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD -ErrorAction SilentlyContinue
}
Get-ChildItem "$root\app\src-tauri\target\release\bundle\nsis" | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
