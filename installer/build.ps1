# Builds dist\ShadowDepth-Setup-<version>.exe with NSIS 3 (https://nsis.sourceforge.io/).
# Usage: powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 0.1.0
# Keep this file ASCII only (Windows PowerShell 5.1).
param([ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version = '0.1.0')
$ErrorActionPreference = 'Stop'

$command = Get-Command makensis -ErrorAction SilentlyContinue
$makensis = if ($command) { $command.Source } else {
    "${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe" |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $makensis) { throw 'NSIS was not found. Install it: winget install NSIS.NSIS' }

$root = Split-Path $PSScriptRoot -Parent
New-Item -ItemType Directory -Force (Join-Path $root 'dist') | Out-Null
# The script contains Japanese text and has no BOM, so tell NSIS it is UTF-8.
& $makensis /INPUTCHARSET UTF8 /V2 "/DVERSION=$Version" (Join-Path $PSScriptRoot 'ShadowDepth.nsi')
if ($LASTEXITCODE) { throw "makensis failed (exit code $LASTEXITCODE)." }

$exe = Get-Item (Join-Path $root "dist\ShadowDepth-Setup-$Version.exe")
"{0} ({1:N0} KB)" -f $exe.FullName, ($exe.Length / 1KB)
"SHA256: $((Get-FileHash $exe).Hash)"
