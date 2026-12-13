# Registers the weekly auction run in Windows Task Scheduler for the CURRENT user (no admin).
# Every Monday 06:00 local time, only while the user is logged on; if the PC was off at that
# time, it runs at the next start-up/logon (StartWhenAvailable). It never wakes the PC.
# Remove with:  powershell -File scripts\windows\uninstall_weekly_auctions.ps1
$ErrorActionPreference = "Stop"
$TaskName = "SIG Invest - weekly auctions"
$Script = Join-Path $PSScriptRoot "weekly_auctions.ps1"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument ("-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"{0}`"" -f $Script)
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "06:00"
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Principal $Principal -Description "SIG Invest: La Patria auction notices, weekly (see docs/STATUS.md)" -Force |
    Select-Object TaskName, State
