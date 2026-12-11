<#
.SYNOPSIS
  Installs the free tools SIG Invest needs on Windows, using winget. Skips what is already present.
  PostGIS is added afterwards with the "Application Stack Builder" that ships with PostgreSQL
  (Spatial Extensions -> PostGIS 3.x bundle), or with the EDB PostGIS installer.
#>
$ErrorActionPreference = "Stop"

function Install-IfMissing($cmd, $wingetId) {
    if (Get-Command $cmd -ErrorAction SilentlyContinue) {
        Write-Output "[skip] $cmd already installed"
    } else {
        Write-Output "[install] $wingetId"
        winget install --id $wingetId -e --accept-package-agreements --accept-source-agreements --silent
    }
}

Install-IfMissing "git"    "Git.Git"
Install-IfMissing "python" "Python.Python.3.12"
Install-IfMissing "uv"     "astral-sh.uv"

if (-not (Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue)) {
    Write-Output "[install] PostgreSQL 16 (you will be asked for a superuser password; keep it private)"
    winget install --id PostgreSQL.PostgreSQL.16 -e --accept-package-agreements --accept-source-agreements
} else {
    Write-Output "[skip] PostgreSQL service already present"
}

Write-Output ""
Write-Output "Next: open 'Application Stack Builder' (Start menu > PostgreSQL 16) and install"
Write-Output "      Spatial Extensions > PostGIS 3.x for PostgreSQL 16. Then run scripts\windows\audit.ps1 again."
