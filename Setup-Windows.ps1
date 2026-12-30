# One-time setup of the ASX Range Scanner on Windows. Right-click this file and choose
# "Run with PowerShell" (double-clicking a .ps1 file only opens it in Notepad). Or, in PowerShell
# in this folder: powershell -NoProfile -ExecutionPolicy Bypass -File .\Setup-Windows.ps1
#
# Everything happens inside your own user account; no administrator rights are needed (and it
# works the same if the window was started as administrator):
#   1. checks that the zip was extracted (Windows cannot run the app from inside a zip)
#   2. downloads uv, a Python installer made by Astral, from its official GitHub release into
#      windows\tools, after checking the download against the checksum written below
#      (skipped when uv is already installed)
#   3. uses uv to download Python 3.13 and the app's libraries (requirements.txt) into a
#      .venv folder inside this folder
#   4. puts an "ASX Range Scanner" shortcut on the desktop
#
# It needs the internet. Downloads come from GitHub (uv and uv's Python builds) and the Python
# package index (PyPI). Running it again is safe: it reuses what is there.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Windows PowerShell's progress bar makes downloads very slow
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12   # GitHub needs TLS 1.2
$Root = $PSScriptRoot
$PythonVersion = "3.13"
$AppName = "ASX Range Scanner"
# uv release and the SHA-256 checksums GitHub publishes for its Windows zips
$UvVersion = "0.11.8"
$UvChecksums = @{
    "x86_64"  = "c84629a56e0706b69a47ea35862208af827cb6fbfa1d0ca763c52c67594637e8"
    "aarch64" = "bb48716e74e4998993f15bc57a55e4d0d73ccbd27a66d7cbed37605f7c67d747"
}

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Fail($text) {
    Write-Host ""
    Write-Host $text -ForegroundColor Red
    Read-Host "Press Enter to close"   # a script run from the right-click menu closes its window at the end
    exit 1
}

Set-Location $Root
Write-Host "Setting up the $AppName in $Root"
$Identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if ($Identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host ("Note: this window is running as administrator. That is not needed; next time just " +
                "run Setup-Windows.ps1 from the right-click menu. Carrying on.") -ForegroundColor Yellow
}

# 1. The folder must be extracted, and complete
if ($Root -like "*\AppData\Local\Temp\*") {
    Fail ("This is running from inside the zip file. Right-click the zip, choose 'Extract All...', " +
          "open the extracted folder and run Setup-Windows.ps1 again.")
}
if (-not (Test-Path (Join-Path $Root "app\streamlit_app.py"))) {
    Fail "Could not find app\streamlit_app.py. Keep all the folders from the zip together and try again."
}
# Files from a downloaded zip are marked as coming from the internet; clear that mark on the
# scripts so Windows stops asking about them each time
Get-ChildItem -Path $Root, (Join-Path $Root "windows") -File | Unblock-File

# 2. uv: the copy in windows\tools from an earlier run, one already installed, or a fresh download
Step "Checking for uv"
$Tools = Join-Path $Root "windows\tools"
$Uv = Join-Path $Tools "uv.exe"
if (-not (Test-Path $Uv)) {
    $installed = Get-Command uv -ErrorAction SilentlyContinue
    if ($installed) {
        $Uv = $installed.Source
    } else {
        $Arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "aarch64" } else { "x86_64" }
        $Zip = Join-Path $env:TEMP "uv-$UvVersion-$Arch.zip"
        $Url = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-$Arch-pc-windows-msvc.zip"
        Write-Host "Downloading uv $UvVersion from $Url"
        try {
            Invoke-WebRequest -Uri $Url -OutFile $Zip -UseBasicParsing
        } catch {
            Fail "Could not download uv ($($_.Exception.Message)). Check the internet connection and try again."
        }
        $Hash = (Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToLower()
        if ($Hash -ne $UvChecksums[$Arch]) {
            Remove-Item $Zip -ErrorAction SilentlyContinue
            Fail "The uv download did not match its published checksum, so it was not used. Try again later."
        }
        New-Item -ItemType Directory -Force -Path $Tools | Out-Null
        Expand-Archive -Path $Zip -DestinationPath $Tools -Force
        Remove-Item $Zip -ErrorAction SilentlyContinue
        if (-not (Test-Path $Uv)) { Fail "uv was downloaded but uv.exe is missing from $Tools." }
    }
}
Write-Host "Using uv at $Uv"

# 3. Python and the libraries
Step "Installing Python $PythonVersion and the app's libraries (a few minutes the first time)"
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
# The Microsoft Store's Python runs in a sandbox that hides the app's settings folder from other
# programs (such as ssh-keygen), so the app always uses uv's own Python. An environment an earlier
# setup built on the Store's Python is rebuilt.
$VenvConfig = Join-Path $Venv "pyvenv.cfg"
if ((Test-Path $VenvConfig) -and ((Get-Content $VenvConfig -Raw) -match "WindowsApps|PythonSoftwareFoundation")) {
    Write-Host "Rebuilding the Python environment: it was made with the Microsoft Store's Python."
    Remove-Item -Recurse -Force $Venv
}
if (-not (Test-Path $Python)) {
    & $Uv venv --python $PythonVersion --managed-python $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the Python environment. Check the internet connection and try again." }
}
# --link-mode copy: uv cannot hard-link from its cache into a folder on another drive or a synced folder
& $Uv pip install --link-mode copy --python $Python -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Could not install the app's libraries. Check the internet connection and try again." }
& $Python -c "import pandas, numpy, streamlit, plotly, yfinance"
if ($LASTEXITCODE -ne 0) { Fail "The libraries installed but do not load. Run Setup-Windows.ps1 again." }

# 4. Desktop shortcut
Step "Adding the desktop shortcut"
$Desktop = [Environment]::GetFolderPath("Desktop")
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $Desktop "$AppName.lnk"))
# Starts PowerShell itself, so it works on PCs that block .bat files
$Link.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$Link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Root 'windows\start.ps1')`""
$Link.WorkingDirectory = $Root
$Link.Description = "Open the ASX 300 range scanner in the browser"
$Link.IconLocation = (Join-Path $Root "windows\app.ico") + ",0"   # rising candles (windows\make_icon.py draws it)
$Link.WindowStyle = 7   # starts minimised: that window only keeps the app running
$Link.Save()

Write-Host ""
Write-Host "Setup finished." -ForegroundColor Green
Write-Host "Double-click '$AppName' on the desktop to open the app in your browser."
Write-Host "The first time, press 'Download prices'. To quit, close the '$AppName' window in the taskbar."
$answer = Read-Host "Open the app now? [Y/n]"
if ($answer -eq "" -or $answer -match "^[Yy]") {
    Start-Process powershell.exe -WindowStyle Minimized -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$(Join-Path $Root 'windows\start.ps1')`"")
}
