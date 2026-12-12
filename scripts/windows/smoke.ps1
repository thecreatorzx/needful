# One check for the whole app. Run from anywhere:  powershell -ExecutionPolicy Bypass -File .\scripts\windows\smoke.ps1
# Runs scripts\smoke.py (starts Needful if needed, same checks as the /status page). Report: data\smoke_report.txt
# PASS/FAIL/INFO lines with counts and error types only. For the laptop/GPU/encryption checks run check_laptop.ps1.
$root = Split-Path (Split-Path $PSScriptRoot)
Set-Location $root
uv run python scripts\smoke.py
