# Weekly judicial-auction run (La Patria + Rama Judicial) for the Manizales pilot.
# Collects the notices of the last 14 days, updates the database, closes past auctions and
# writes the COP 300-350 M shortlist to data/reports/. Safe to run any number of times
# (idempotent: repeated notices only refresh the same records).
# Log: data/logs/auctions_YYYYMMDD_HHMM.log
$ErrorActionPreference = "Continue"  # native stderr (logging) must not abort the run
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Repo
$LogDir = Join-Path $Repo "data\logs"
New-Item -ItemType Directory -Force $LogDir | Out-Null
$Log = Join-Path $LogDir ("auctions_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmm"))
$Py = Join-Path $Repo ".venv\Scripts\python.exe"
$env:PYTHONIOENCODING = "utf-8"
"[{0}] weekly auctions run start" -f (Get-Date -Format s) | Out-File $Log -Encoding ascii
# cmd.exe does the redirection so Python's log lines on stderr are written as plain text.
cmd.exe /c "`"$Py`" -m core.auctions.cli ingest --market co_manizales --days 14 >> `"$Log`" 2>&1"
$ingest = $LASTEXITCODE
# Rama Judicial "Publicaciones Procesales" (official notices; OECM index + OneDrive notices)
cmd.exe /c "`"$Py`" -m core.auctions.cli ingest --market co_manizales --days 14 --source rama_judicial >> `"$Log`" 2>&1"
if ($LASTEXITCODE -ne 0) { $ingest = $LASTEXITCODE }
cmd.exe /c "`"$Py`" -m core.auctions.cli shortlist --market co_manizales --min 300000000 --max 350000000 >> `"$Log`" 2>&1"
"[{0}] done (ingest exit {1}, shortlist exit {2})" -f (Get-Date -Format s), $ingest, $LASTEXITCODE |
    Out-File $Log -Append -Encoding ascii
exit $ingest
