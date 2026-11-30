# Builds dist\ShadowDepth-Setup-<version>.exe with NSIS 3 (https://nsis.sourceforge.io/).
# Usage: powershell -ExecutionPolicy Bypass -File installer\build.ps1
# The version comes from shadowdepth\version.py, so the exe and the app's update check always agree.
# Keep this file ASCII only (Windows PowerShell 5.1).
$ErrorActionPreference = 'Stop'

$versionFile = Join-Path (Split-Path $PSScriptRoot -Parent) 'shadowdepth\version.py'
$match = Select-String -Path $versionFile -Pattern '^VERSION = "(\d+\.\d+\.\d+)"' -Encoding UTF8
if (-not $match) { throw "VERSION was not found in $versionFile" }
$Version = $match.Matches[0].Groups[1].Value

$command = Get-Command makensis -ErrorAction SilentlyContinue
$makensis = if ($command) { $command.Source } else {
    "${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe" |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $makensis) { throw 'NSIS was not found. Install it: winget install NSIS.NSIS' }

$root = Split-Path $PSScriptRoot -Parent
New-Item -ItemType Directory -Force (Join-Path $root 'dist\wizard') | Out-Null

# The installer window (WPF). It uses the C# compiler that ships with Windows (.NET Framework 4.8).
$framework = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$csc = Join-Path $framework 'csc.exe'
if (-not (Test-Path $csc)) { throw "The C# compiler was not found: $csc" }
$wizard = Join-Path $PSScriptRoot 'wizard'
$icon = Join-Path $root 'shadowdepth\shadowdepth.ico'
$references = @('System.Xaml.dll', 'WPF\WindowsBase.dll', 'WPF\PresentationCore.dll', 'WPF\PresentationFramework.dll') |
    ForEach-Object { "/reference:$(Join-Path $framework $_)" }
& $csc /nologo /target:winexe /platform:anycpu /optimize+ /warn:4 /warnaserror+ /utf8output /codepage:65001 `
    "/out:$(Join-Path $root 'dist\wizard\ShadowDepthSetup.exe')" `
    "/win32icon:$icon" "/win32manifest:$(Join-Path $wizard 'app.manifest')" `
    "/resource:$(Join-Path $wizard 'Wizard.xaml'),Wizard.xaml" `
    "/resource:$icon,shadowdepth.ico" "/resource:$(Join-Path $root 'LICENSE'),LICENSE" `
    @references (Join-Path $wizard 'Wizard.cs')
if ($LASTEXITCODE) { throw "csc failed (exit code $LASTEXITCODE)." }

# The script contains Japanese text and has no BOM, so tell NSIS it is UTF-8.
& $makensis /INPUTCHARSET UTF8 /V2 "/DVERSION=$Version" (Join-Path $PSScriptRoot 'ShadowDepth.nsi')
if ($LASTEXITCODE) { throw "makensis failed (exit code $LASTEXITCODE)." }

$exe = Get-Item (Join-Path $root "dist\ShadowDepth-Setup-$Version.exe")
"{0} ({1:N0} KB)" -f $exe.FullName, ($exe.Length / 1KB)
"SHA256: $((Get-FileHash $exe).Hash)"
