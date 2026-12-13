# Registers the daily job (daily.ps1) in Windows Task Scheduler, for the signed-in user, every day at
# 07:00 and also at sign-in if the computer was off at 07:00. Run it once; run it again to update.
#   powershell -ExecutionPolicy Bypass -File apps\api\scripts\real\register-tasks.ps1
# Remove it with:  Unregister-ScheduledTask -TaskName "Property Manager daily" -Confirm:$false
$ErrorActionPreference = "Stop"
$script = Resolve-Path "$PSScriptRoot\daily.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At 7:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "Property Manager daily" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "Registered 'Property Manager daily': every day at 07:00 (or as soon as the computer is on)."
