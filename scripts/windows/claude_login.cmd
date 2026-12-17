@echo off
REM Signs in the Claude Code CLI that the viewer's "Chat IA" tab uses (one time only).
REM It finds the newest claude.exe with the same search the server uses (PATH,
REM %USERPROFILE%\.local\bin, %APPDATA%\Claude\claude-code, %LOCALAPPDATA%\Claude-Data\...),
REM so it keeps working after the desktop app updates itself. Sign in with your Claude
REM subscription account in the browser window that opens (not an API account).
setlocal
cd /d "%~dp0..\.."
".venv\Scripts\python.exe" -m core.chat.provider --login
echo.
pause
endlocal
