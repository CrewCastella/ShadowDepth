# ShadowDepth installer for Windows.
#
# Keep this file ASCII only: Windows PowerShell 5.1 misreads UTF-8 without BOM, and a BOM
# breaks "irm | iex". Messages in Japanese are printed by installer\setup.py.
#
# Run from a downloaded folder:   install.cmd   (double click)
# Run without downloading first:  irm https://raw.githubusercontent.com/OWNER/ShadowDepth/main/install.ps1 | iex
#
# Options: -Backend auto|nvidia|amd|intel|cpu  -Gfx gfx1201  -SkipModel  -NoShortcut  -NoDesktop
#          -Force  -DryRun  -PauseOnError (used by the .exe installer, so the error stays readable)
[CmdletBinding()]
param(
    [ValidateSet('auto', 'nvidia', 'amd', 'intel', 'cpu')][string]$Backend = 'auto',
    [string]$Gfx = '',
    [switch]$SkipModel,
    [switch]$NoShortcut,
    [switch]$NoDesktop,
    [switch]$Force,
    [switch]$DryRun,
    [switch]$PauseOnError,
    # Used only when there is no local source next to this script.
    [string]$Repo = 'OWNER/ShadowDepth',
    [string]$Ref = 'main',
    [string]$InstallDir = "$env:LOCALAPPDATA\ShadowDepth"
)

function Install-ShadowDepth {
    $ErrorActionPreference = 'Stop'
    if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
        throw 'Please run this with 64-bit PowerShell.'
    }
    $ProgressPreference = 'SilentlyContinue'  # makes downloads much faster on PowerShell 5.1
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'installer\setup.py'))) {
        $root = $PSScriptRoot  # install in place
    } else {
        $root = Get-ShadowDepthSource
    }

    $uv = Get-Uv
    # uv and Python write progress to stderr. With 'Stop', Windows PowerShell 5.1 treats that as a
    # failure when the output is redirected, so rely on exit codes from here on.
    $ErrorActionPreference = 'Continue'
    Write-Host '==> Preparing Python 3.12'
    & $uv python install 3.12
    if ($LASTEXITCODE) { throw 'uv could not install Python 3.12.' }
    # The base interpreter managed by uv, never a venv: setup.py may recreate .venv.
    # Collect all output first. Piping a program into "Select-Object -First 1" stops the pipeline
    # while it may still be running, and Windows PowerShell 5.1 then reports exit code -1.
    $found = @(& $uv python find --managed-python --system 3.12)
    if ($LASTEXITCODE -or -not $found) { throw "Python 3.12 was not found after installation (uv exit code $LASTEXITCODE)." }
    $python = $found[0]

    $arguments = @('-I', (Join-Path $root 'installer\setup.py'), '--backend', $Backend)
    if ($Gfx) { $arguments += @('--gfx', $Gfx) }
    if ($SkipModel) { $arguments += '--skip-model' }
    if ($NoShortcut) { $arguments += '--no-shortcut' }
    if ($NoDesktop) { $arguments += '--no-desktop' }
    if ($Force) { $arguments += '--force' }
    if ($DryRun) { $arguments += '--dry-run' }

    $env:SHADOWDEPTH_UV = $uv
    & $python @arguments
    if ($LASTEXITCODE) { throw "Setup failed (exit code $LASTEXITCODE)." }
}

function Get-Uv {
    $command = Get-Command uv -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $local = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
    if (Test-Path $local) { return $local }

    Write-Host '==> Installing uv (https://docs.astral.sh/uv/)'
    # A child process, so that the uv installer cannot change or close this session.
    powershell -NoProfile -ExecutionPolicy ByPass -Command 'irm https://astral.sh/uv/install.ps1 | iex' | Out-Host
    if (Test-Path $local) { return $local }
    throw 'Could not install uv. See https://docs.astral.sh/uv/getting-started/installation/'
}

function Get-ShadowDepthSource {
    if ($Repo -like 'OWNER/*') {
        throw 'No source found next to install.ps1. Download the repository and run install.cmd, or pass -Repo owner/name.'
    }
    $marker = Join-Path $InstallDir '.shadowdepth-install'
    if ((Test-Path $InstallDir) -and -not (Test-Path $marker) -and (Get-ChildItem -Force $InstallDir | Select-Object -First 1)) {
        throw "$InstallDir is not empty and was not created by this installer. Choose another -InstallDir."
    }

    Write-Host "==> Downloading $Repo ($Ref)"
    $work = Join-Path ([IO.Path]::GetTempPath()) "shadowdepth-$([Guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Force $work | Out-Null
    try {
        $zip = Join-Path $work 'source.zip'
        Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$Repo/archive/$Ref.zip" -OutFile $zip
        Expand-Archive -Path $zip -DestinationPath (Join-Path $work 'source')
        $source = Get-ChildItem -Directory (Join-Path $work 'source') | Select-Object -First 1
        if (-not $source -or -not (Test-Path (Join-Path $source.FullName 'installer\setup.py'))) {
            throw 'The downloaded archive does not look like ShadowDepth.'
        }
        New-Item -ItemType Directory -Force $InstallDir | Out-Null
        Set-Content -Path $marker -Value "$Repo $Ref" -Encoding ASCII
        # Replace program folders on update. .venv, cache and out stay.
        foreach ($name in 'shadowdepth', 'installer') {
            $old = Join-Path $InstallDir $name
            if (Test-Path $old) { Remove-Item -Recurse -Force $old }
        }
        Copy-Item -Path (Join-Path $source.FullName '*') -Destination $InstallDir -Recurse -Force
    } finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }
    return $InstallDir
}

try {
    Install-ShadowDepth
} catch {
    Write-Host ''
    Write-Host "Installation failed: $($_.Exception.Message)" -ForegroundColor Red
    if ($PSScriptRoot) {
        try {
            $logDir = Join-Path $PSScriptRoot 'cache'
            New-Item -ItemType Directory -Force $logDir | Out-Null
            Add-Content -Encoding UTF8 -Path (Join-Path $logDir 'setup.log') -Value `
                "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') install.ps1 failed: $($_.Exception.Message) at $($_.InvocationInfo.PositionMessage)"
        } catch { }
    }
    if ($PauseOnError) { [void](Read-Host 'Press Enter to close this window') }
    # With "irm | iex", exit would close the user's terminal, so only exit when run as a file.
    if ($PSCommandPath) { exit 1 }
}
