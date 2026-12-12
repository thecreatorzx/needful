# Makes sure the Needful app is running, then asks it to run any jobs that are due.
# Called by the Task Scheduler task (install_tasks.ps1); safe to run by hand.
$root = Split-Path (Split-Path $PSScriptRoot)
$base = "http://127.0.0.1:8765"
function Alive { try { (Invoke-WebRequest -UseBasicParsing "$base/health" -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }
if (-not (Alive)) {
  Start-Process (Join-Path $root ".venv\Scripts\needful.exe") -WorkingDirectory $root -WindowStyle Hidden
  for ($i = 0; $i -lt 30 -and -not (Alive); $i++) { Start-Sleep -Seconds 1 }
}
if (Alive) {
  $r = Invoke-RestMethod -Method Post -Uri "$base/jobs/run-due" -Headers @{ Origin = $base } -TimeoutSec 600
  ($r.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join " "
} else { "FAIL app_not_running" }
