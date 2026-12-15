@echo off
REM AstraQuant: rebuild the architect ZIP only (after the handoff report is updated).
REM Output appended to logs\package_latest.log.
setlocal
cd /d "%~dp0.."
if not exist logs mkdir logs
set "LOG=logs\package_latest.log"
echo AstraQuant package run %date% %time% > "%LOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_architect_zip.ps1 >> "%LOG%" 2>&1
echo [exit code %errorlevel%]>> "%LOG%"
echo === PACKAGE_FINISHED %date% %time% ===>> "%LOG%"
timeout /t 5
exit /b 0
