@echo off
REM AstraQuant: full verification + architect ZIP. Double-click to run.
REM Output: logs\verify_latest.log (logs\ is excluded from the architect ZIP).
REM Note: batch passes at most 9 command tokens to :step, so long commands or commands
REM containing '=' or '<' are wrapped as: cmd /c "full command".
setlocal
cd /d "%~dp0.."
if not exist logs mkdir logs
set "LOG=logs\verify_latest.log"
echo AstraQuant verify run %date% %time% > "%LOG%"
echo Running AstraQuant verification... output goes to %LOG%

call :step "docker compose up -d" docker compose up -d
timeout /t 10 /nobreak >nul
call :step "docker compose ps" docker compose ps
call :step "uv sync" uv sync
call :step "uv run alembic upgrade head" uv run alembic upgrade head
call :step "uv run alembic current" uv run alembic current
REM ---- Fresh, disposable PostgreSQL/TimescaleDB migration test (random free localhost port) ----
REM The existing dev database (astraquant_timescaledb, port 5433) is never reset or modified here.
set "FRESH=astraquant_migration_test"
set "FRESH_URI=postgresql://astraquant_dev:disposable_test_only@127.0.0.1:5432/astraquant_migtest"
docker rm -f %FRESH% >nul 2>&1
call :step "fresh DB: start disposable TimescaleDB container (no volume, Docker-assigned port)" cmd /c "docker run -d --rm --name %FRESH% -e POSTGRES_DB=astraquant_migtest -e POSTGRES_USER=astraquant_dev -e POSTGRES_PASSWORD=disposable_test_only -p 127.0.0.1::5432 timescale/timescaledb:2.20.3-pg16"
set "FRESH_PORT="
for /f "tokens=2 delims=:" %%p in ('docker port %FRESH% 5432/tcp') do set "FRESH_PORT=%%p"
if not defined FRESH_PORT goto freshfailed
set /a WAITS=0
:waitfresh
docker exec %FRESH% pg_isready -h 127.0.0.1 -U astraquant_dev -d astraquant_migtest >nul 2>&1
if not errorlevel 1 goto freshready
set /a WAITS+=1
if %WAITS% GEQ 90 goto freshready
timeout /t 2 /nobreak >nul
goto waitfresh
:freshready
timeout /t 3 /nobreak >nul
echo.>> "%LOG%"
echo [fresh DB ready after %WAITS% polls on 127.0.0.1:%FRESH_PORT%]>> "%LOG%"
set "ASTRAQUANT_DATABASE_URL=postgresql+psycopg://astraquant_dev:disposable_test_only@127.0.0.1:%FRESH_PORT%/astraquant_migtest"
call :step "fresh DB: alembic current (expect no revision)" uv run alembic current
call :step "fresh DB: alembic upgrade head (from empty)" uv run alembic upgrade head
call :step "fresh DB: alembic current" uv run alembic current
call :step "fresh DB: alembic downgrade 20261208_0011" uv run alembic downgrade 20261208_0011
call :step "fresh DB: alembic upgrade head (re-apply 0012)" uv run alembic upgrade head
call :step "fresh DB: alembic current (final)" uv run alembic current
call :step "fresh DB: schema + CHECK enforcement (psql)" cmd /c "docker exec -i %FRESH% psql %FRESH_URI% -v ON_ERROR_STOP=1 < scripts\sql\pg_fresh_migration_checks.sql"
set "ASTRAQUANT_DATABASE_URL="
call :step "fresh DB: stop and remove disposable container" docker stop %FRESH%
goto freshdone
:freshfailed
echo.>> "%LOG%"
echo ===== fresh DB: FAILED to start disposable container - fresh migration test NOT run =====>> "%LOG%"
docker rm -f %FRESH% >nul 2>&1
:freshdone
call :step "dev DB still at head (unchanged)" uv run alembic current

call :step "uv run pytest -q" uv run pytest -q
call :step "uv run ruff check ." uv run ruff check .
call :step "uv run mypy backend" uv run mypy backend
call :step "npm run typecheck" cmd /c "cd frontend && npm run typecheck"
call :step "npm run lint" cmd /c "cd frontend && npm run lint"
call :step "npm test" cmd /c "cd frontend && npm test"
call :step "npm run build" cmd /c "cd frontend && npm run build"
call :step "architect zip (for Zip.md)" powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_architect_zip.ps1

echo.>> "%LOG%"
echo === ALL_STEPS_FINISHED %date% %time% ===>> "%LOG%"
echo Done. See %LOG%
timeout /t 15
exit /b 0

:step
echo.>> "%LOG%"
echo ===== %~1 =====>> "%LOG%"
echo [%time%] %~1
shift
%1 %2 %3 %4 %5 %6 %7 %8 %9 >> "%LOG%" 2>&1
echo [exit code %errorlevel%]>> "%LOG%"
exit /b 0
