# Registers one Task Scheduler task "Needful" for the current user: at logon and every 3 hours
# (catches up after sleep). Remove it with:  .\install_tasks.ps1 -Remove
param([switch]$Remove)
$name = "Needful"
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue; "removed $name"; return }
$script = Join-Path $PSScriptRoot "run_due.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory (Split-Path (Split-Path $PSScriptRoot)) `
  -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$triggers = @(
  (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME),
  (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 3)))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
$t = Get-ScheduledTask -TaskName $name
"{0,-5} {1,-28} state={2} triggers={3}" -f "PASS", "task_registered", $t.State, @($t.Triggers).Count
