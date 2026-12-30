# One-time setup of the ASX Range Scanner on Windows. Double-click Setup-Windows.bat to run it.
#
# Everything happens inside your own user account; no administrator rights are needed:
#   1. checks that the zip was extracted (Windows cannot run the app from inside a zip)
#   2. installs uv, a Python installer made by Astral, with winget (Microsoft's app installer),
#      unless uv is already there
#   3. uses uv to download Python 3.13 and the app's libraries (requirements.txt) into a
#      .venv folder inside this folder
#   4. puts an "ASX Range Scanner" shortcut on the desktop
#
# It needs the internet. Downloads come from winget's catalogue (uv), uv's own Python builds,
# and the Python package index (PyPI). Running it again is safe: it reuses what is there.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$PythonVersion = "3.13"
$AppName = "ASX Range Scanner"

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Fail($text) {
    Write-Host ""
    Write-Host $text -ForegroundColor Red
    exit 1
}

Set-Location $Root
Write-Host "Setting up the $AppName in $Root"

# 1. The folder must be extracted, and complete
if ($Root -like "*\AppData\Local\Temp\*") {
    Fail ("This is running from inside the zip file. Right-click the zip, choose 'Extract All...', " +
          "open the extracted folder and double-click Setup-Windows.bat again.")
}
if (-not (Test-Path (Join-Path $Root "app\streamlit_app.py"))) {
    Fail "Could not find app\streamlit_app.py. Keep all the folders from the zip together and try again."
}
# Files from a downloaded zip are marked as coming from the internet; clear that mark on the
# scripts so Windows stops asking about them each time
Get-ChildItem -Path $Root, (Join-Path $Root "windows") -File | Unblock-File

# 2. uv
Step "Checking for uv"
function Find-Uv {
    $command = Get-Command uv -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $places = @(
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe",
        "$env:USERPROFILE\.local\bin\uv.exe",
        "$env:USERPROFILE\.cargo\bin\uv.exe"
    )
    foreach ($place in $places) {
        if (Test-Path $place) { return $place }
    }
    $packages = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages"
    if (Test-Path $packages) {
        $found = Get-ChildItem $packages -Filter uv.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { return $found.FullName }
    }
    return $null
}
$Uv = Find-Uv
if (-not $Uv) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail ("winget (Microsoft's App Installer) is not available on this PC. Install uv by hand from " +
              "https://docs.astral.sh/uv/getting-started/installation/ and run Setup-Windows.bat again.")
    }
    Write-Host "Installing uv with winget..."
    winget install --id astral-sh.uv --exact --silent --accept-source-agreements --accept-package-agreements
    $Uv = Find-Uv
    if (-not $Uv) {
        Fail ("uv did not install. Install it by hand from https://docs.astral.sh/uv/getting-started/installation/ " +
              "and run Setup-Windows.bat again.")
    }
}
Write-Host "Using uv at $Uv"

# 3. Python and the libraries
Step "Installing Python $PythonVersion and the app's libraries (a few minutes the first time)"
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $Python)) {
    & $Uv venv --python $PythonVersion $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the Python environment. Check the internet connection and try again." }
}
& $Uv pip install --python $Python -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Could not install the app's libraries. Check the internet connection and try again." }
& $Python -c "import pandas, numpy, streamlit, plotly, yfinance"
if ($LASTEXITCODE -ne 0) { Fail "The libraries installed but do not load. Run Setup-Windows.bat again." }

# 4. Desktop shortcut
Step "Adding the desktop shortcut"
$Desktop = [Environment]::GetFolderPath("Desktop")
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $Desktop "$AppName.lnk"))
$Link.TargetPath = Join-Path $Root "Start-Windows.bat"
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
    Start-Process (Join-Path $Root "Start-Windows.bat") -WindowStyle Minimized
}
