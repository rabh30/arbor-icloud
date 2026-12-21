# Sets the app version everywhere it's written, e.g.:
#   powershell -ExecutionPolicy Bypass -File scripts\set-version.ps1 0.2.0
param([Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = "Stop"
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Use a version like 0.2.0" }
$root = Split-Path $PSScriptRoot -Parent
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Set-InFile($rel, $pattern, $replacement) {
    $path = Join-Path $root $rel
    $text = [IO.File]::ReadAllText($path)
    $regex = New-Object System.Text.RegularExpressions.Regex($pattern, [System.Text.RegularExpressions.RegexOptions]::Multiline)
    if (-not $regex.IsMatch($text)) { throw "No version found in $rel" }
    [IO.File]::WriteAllText($path, $regex.Replace($text, $replacement, 1), $utf8)
    Write-Host "  $rel"
}

Set-InFile "app\src-tauri\tauri.conf.json" '"version": "[^"]+"' "`"version`": `"$Version`""
Set-InFile "app\src-tauri\Cargo.toml" '^version = "[^"]+"' "version = `"$Version`""
Set-InFile "app\package.json" '"version": "[^"]+"' "`"version`": `"$Version`""
Set-InFile "backend\pyproject.toml" '^version = "[^"]+"' "version = `"$Version`""
Set-InFile "backend\src\arbor_backend\__init__.py" '^__version__ = "[^"]+"' "__version__ = `"$Version`""
Write-Host "Version set to $Version. Commit, then: git tag v$Version; git push origin main v$Version"
