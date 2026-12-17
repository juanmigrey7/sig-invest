@echo off
REM One-click launcher: starts the SIG Invest API (which also serves the map viewer)
REM and opens the viewer in the default browser. PostgreSQL runs as a Windows service
REM (starts automatically with the PC), so it is only checked here, not started.
setlocal
cd /d "%~dp0..\.."
set "URL=http://127.0.0.1:8000/"

REM Already running? Restart it, so the shortcut always serves the latest code
REM (an old server left open would miss new pages and endpoints).
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; foreach ($x in $c) { $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $x.OwningProcess); if ($p.CommandLine -match 'uvicorn') { $pp = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p.ParentProcessId); Stop-Process -Id $p.ProcessId -Force; if ($pp -and $pp.CommandLine -match 'uvicorn') { $g = $pp.ParentProcessId; Stop-Process -Id $pp.ProcessId -Force; $gp = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $g); if ($gp -and $gp.CommandLine -match 'uvicorn') { Stop-Process -Id $g -Force } } } }"

sc query postgresql-x64-16 | find "RUNNING" >nul
if errorlevel 1 (
  echo La base de datos PostgreSQL no esta encendida. Reinicie el PC o abra "Servicios" y arranque postgresql-x64-16.
  pause
  exit /b 1
)

if not exist "data\logs" mkdir "data\logs"
echo Arrancando SIG Invest... (esta ventana se puede cerrar; el servidor sigue en otra ventana minimizada)
start "SIG Invest servidor (cerrar para apagar)" /min cmd /c ".venv\Scripts\python.exe -m uvicorn core.api.app:create_app --factory --host 127.0.0.1 --port 8000 >> data\logs\api.log 2>&1"

REM Wait up to 60 s for the server to answer.
powershell -NoProfile -Command "for ($i=0; $i -lt 60; $i++) { try { Invoke-WebRequest %URL%health -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { Start-Sleep 1 } }; exit 1"
if errorlevel 1 (
  echo El servidor no respondio. Revise data\logs\api.log
  pause
  exit /b 1
)

:open
start "" "%URL%"
endlocal
