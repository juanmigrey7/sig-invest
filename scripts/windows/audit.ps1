<#
.SYNOPSIS
  Read-only audit of the developer machine for SIG Invest. Changes nothing.
#>
$ErrorActionPreference = "Continue"

function Show-Tool($name, $cmd, $versionArgs) {
    $found = Get-Command $cmd -ErrorAction SilentlyContinue
    if ($found) {
        $v = & $cmd $versionArgs 2>&1 | Select-Object -First 1
        Write-Output ("[OK]      {0,-12} {1}  ({2})" -f $name, $v, $found.Source)
    } else {
        Write-Output ("[MISSING] {0}" -f $name)
    }
}

$os  = Get-CimInstance Win32_OperatingSystem
$cs  = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$gpu = Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"

Write-Output "== Machine =="
Write-Output ("Model:      {0} {1}" -f $cs.Manufacturer, $cs.Model)
Write-Output ("OS:         {0} (build {1}, {2})" -f $os.Caption, $os.BuildNumber, $os.OSArchitecture)
Write-Output ("CPU:        {0} ({1} cores / {2} threads)" -f $cpu.Name.Trim(), $cpu.NumberOfCores, $cpu.NumberOfLogicalProcessors)
Write-Output ("RAM total:  {0:N1} GB   free now: {1:N1} GB" -f ($cs.TotalPhysicalMemory/1GB), ($os.FreePhysicalMemory*1KB/1GB))
Write-Output ("GPU:        {0}" -f ($gpu -join "; "))
Write-Output ("Disk C:     {0:N0} GB free of {1:N0} GB" -f ($disk.FreeSpace/1GB), ($disk.Size/1GB))

Write-Output ""
Write-Output "== Tools =="
Show-Tool "winget" "winget" "--version"
Show-Tool "git" "git" "--version"
Show-Tool "python" "python" "--version"
Show-Tool "py launcher" "py" "--version"
Show-Tool "uv" "uv" "--version"
Show-Tool "psql" "psql" "--version"
Show-Tool "wsl" "wsl" "--status"

Write-Output ""
Write-Output "== PostgreSQL services =="
$svc = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue
if ($svc) { $svc | ForEach-Object { Write-Output ("{0}  {1}" -f $_.Name, $_.Status) } } else { Write-Output "none" }
$pgDirs = Get-ChildItem "C:\Program Files\PostgreSQL" -Directory -ErrorAction SilentlyContinue
if ($pgDirs) { Write-Output ("Installed versions: {0}" -f (($pgDirs | ForEach-Object Name) -join ", ")) }

Write-Output ""
Write-Output "== Top memory users (MB) =="
Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 8 |
  ForEach-Object { Write-Output ("{0,-30} {1,8:N0}" -f $_.ProcessName, ($_.WorkingSet64/1MB)) }
