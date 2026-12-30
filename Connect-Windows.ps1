# Makes this copy of the ASX Range Scanner update itself from your friend repository on GitHub.
# Run it once, after Setup-Windows.ps1: right-click this file and choose "Run with PowerShell", or in
# PowerShell in the app folder:
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File .\Connect-Windows.ps1
#
# What it does, all inside this user account:
#   1. downloads a portable Git (MinGit) from its official GitHub release into
#      windows\tools\git, after checking it against the checksum written below (skipped when
#      Git is already installed)
#   2. asks for the repository (paste it, for example yourname/asx-range-scanner-app)
#   3. makes an access key on this PC, kept in this user's app-data folder (never in the app
#      folder), copies its public half and opens the repository's "Add deploy key" page
#   4. waits while you paste the key on GitHub (read-only: leave write access unticked)
#   5. checks GitHub accepts it, then turns this folder into a copy of the repository's stable
#      branch; the downloaded prices and results stay
# From then on, every start updates to the latest release. Removing the deploy key on GitHub
# locks the app (it shows only "Git error 128").

param([string]$Repository)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
# MinGit release and the SHA-256 checksums its release notes publish
$GitVersion = "2.56.1.2"
$GitTag = "v2.56.1.windows.2"
$GitChecksums = @{
    "64-bit" = "e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28"
    "arm64"  = "84ae1d8b39131a6ad363004a3681cc9fa7490ce8eb82bc4f956fa047a2701caf"
}

function Fail($text) {
    Write-Host ""
    Write-Host $text -ForegroundColor Red
    Read-Host "Press Enter to close"   # a script run from the right-click menu closes its window at the end
    exit 1
}

Set-Location $Root
if (-not (Test-Path $Python)) { Fail "Run Setup-Windows.ps1 first, then run this again." }

# 1. Git
$PortableGit = Join-Path $Root "windows\tools\git\cmd\git.exe"
if (-not (Test-Path $PortableGit) -and -not (Get-Command git -ErrorAction SilentlyContinue)) {
    $Arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "64-bit" }
    $Name = "MinGit-$GitVersion-$Arch.zip"
    $Url = "https://github.com/git-for-windows/git/releases/download/$GitTag/$Name"
    $Zip = Join-Path $env:TEMP $Name
    Write-Host "Downloading Git from $Url"
    try {
        Invoke-WebRequest -Uri $Url -OutFile $Zip -UseBasicParsing
    } catch {
        Fail "Could not download Git ($($_.Exception.Message)). Check the internet connection and try again."
    }
    if ((Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToLower() -ne $GitChecksums[$Arch]) {
        Remove-Item $Zip -ErrorAction SilentlyContinue
        Fail "The Git download did not match its published checksum, so it was not used. Try again later."
    }
    $GitFolder = Join-Path $Root "windows\tools\git"
    New-Item -ItemType Directory -Force -Path $GitFolder | Out-Null
    Expand-Archive -Path $Zip -DestinationPath $GitFolder -Force
    Remove-Item $Zip -ErrorAction SilentlyContinue
}

# 2-5. The repository, the key and the switch to updates (rangescan\selfupdate.py does the work)
while (-not $Repository -or -not $Repository.Trim()) {
    $Repository = Read-Host "Paste your friend repository (for example yourname/asx-range-scanner-app)"
}
& $Python -m rangescan.selfupdate connect $Repository
if ($LASTEXITCODE -ne 0) { Fail "Not connected. Fix the problem above and run this again." }
Write-Host "Done. Start the app from the desktop shortcut as usual." -ForegroundColor Green
Read-Host "Press Enter to close"
