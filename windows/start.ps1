# Starts the ASX Range Scanner and opens it in the browser; the desktop shortcut runs this.
# The app only listens on this PC (127.0.0.1), not on the network, and sends no usage
# statistics. Closing this window stops the app.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Port = 8501
$Url = "http://localhost:$Port"
$Host.UI.RawUI.WindowTitle = "ASX Range Scanner (close this window to quit)"
Set-Location $Root

if (-not (Test-Path $Python)) {
    Write-Host "The app is not set up yet. Run Setup-Windows.ps1 first (right-click it, Run with PowerShell)." -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}

function Test-App {
    try {
        $client = New-Object Net.Sockets.TcpClient
        $client.Connect("127.0.0.1", $Port)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

# Already running (opened earlier): just show it again
if (Test-App) {
    Start-Process $Url
    exit 0
}

# A self-updating copy (see Connect-Windows.ps1) gets the latest release first; a copy whose access
# was removed, or that a release switched off, only shows the error. Other copies are not touched.
& $Python -m rangescan.selfupdate start
if ($LASTEXITCODE -eq 10) {
    Add-Type -AssemblyName System.Windows.Forms
    $Owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }   # in front of other windows
    [System.Windows.Forms.MessageBox]::Show($Owner, "Git error 128", "ASX Range Scanner") | Out-Null
    exit 1
}

# Open the browser as soon as the app answers, while the app runs in this window
Start-Job -ArgumentList $Port, $Url -ScriptBlock {
    param($Port, $Url)
    for ($i = 0; $i -lt 240; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $client = New-Object Net.Sockets.TcpClient
            $client.Connect("127.0.0.1", $Port)
            $client.Close()
            Start-Process $Url
            return
        } catch { }
    }
} | Out-Null

Write-Host "Starting the ASX Range Scanner. It opens in your browser at $Url"
Write-Host "Keep this window open while you use the app; close it to quit."
& $Python -m streamlit run (Join-Path $Root "app\streamlit_app.py") `
    --server.address 127.0.0.1 --server.port $Port --server.headless true --browser.gatherUsageStats false
Write-Host ""
Read-Host "The app has stopped. Press Enter to close this window"
