@echo off
rem Double-click this once to set up the ASX Range Scanner on Windows.
rem It runs windows\setup.ps1 with PowerShell, which comes with Windows; read that file to see each step.
rem "-ExecutionPolicy Bypass" lets Windows run that one unsigned script; it changes no setting.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\setup.ps1"
pause
