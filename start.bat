@echo off
REM ===== baleen one-click startup =====
REM Order matters: docker (db+redis) -> worker -> API -> wait until healthy -> frontend.
REM Frontend talks to the API on first paint, so it must start last.
REM To stop everything use stop.bat. X-ing a window is NOT reliable: the real
REM worker processes (multiprocessing spawn) keep running as orphans.
REM Re-running this script ADDS a second set (only the docker step is idempotent).
setlocal

echo [1/4] Starting database and Redis...
cd /d "%~dp0backend"
docker compose up -d
if errorlevel 1 (
  echo.
  echo   ERROR: docker compose failed. Diagnosing...
  docker info >nul 2>&1
  if errorlevel 1 (
    echo     Docker Desktop is not running. Start it and re-run this script.
  ) else (
    echo     Docker Desktop IS running, so the db/redis images most likely failed
    echo     to pull - Docker Hub is unreachable without a proxy.
    echo     Fix A: start your proxy app, then re-run this script.
    echo     Fix B: no proxy? load images copied from a configured machine:
    echo       save there : docker save -o baleen-images.tar pgvector/pgvector:pg17 redis:7-alpine
    echo       load here  : docker load -i baleen-images.tar
  )
  echo     The full docker error is printed above.
  pause
  exit /b 1
)

echo [2/4] Starting worker (import pipeline)...
start "baleen-worker" cmd /k "cd /d %~dp0backend && uv run arq app.worker.worker.WorkerSettings"

echo [3/4] Starting API...
start "baleen-api" cmd /k "cd /d %~dp0backend && uv run fastapi dev"

REM ---- wait for API: poll /healthz until status=ok (db+redis both up) ----
REM healthz returns HTTP 200 even when db/redis are down, so check the body.
REM curl ships with Windows 10 1803+; if missing, fall back to a fixed wait
REM (no probe possible) instead of spinning until the timeout.
where curl >nul 2>&1
if errorlevel 1 (
  echo       WARNING: curl not found - cannot probe the API.
  echo       Waiting 20s instead, then starting the frontend.
  timeout /t 20 /nobreak >nul
  goto startweb
)

echo       Waiting for API to be ready...
set /a tries=0
:waitloop
set /a tries+=1
curl -s -m 2 http://127.0.0.1:8000/healthz 2>nul | findstr /C:"\"status\":\"ok\"" >nul
if not errorlevel 1 goto ready
if %tries% GEQ 45 goto timeout
timeout /t 2 /nobreak >nul
goto waitloop

:ready
echo       API is ready (after %tries% checks).
goto startweb

:timeout
echo       WARNING: API did not become healthy within ~90s.
echo       Starting frontend anyway; check the baleen-api window for errors.

:startweb
echo [4/4] Starting frontend...
start "baleen-web" cmd /k "cd /d %~dp0frontend && pnpm dev"

echo.
echo All started:
echo   worker = import pipeline (closes = imports stuck at queued)
echo   API    = http://127.0.0.1:8000/docs
echo   web    = http://localhost:5173
echo.
echo Notes:
echo   - To stop: run stop.bat. Do NOT rely on X-ing windows (orphan processes
echo     survive and hold the port/queue). Do NOT re-run start.bat to "restart"
echo     - it stacks a second set of services.
echo   - First run is slow: bge model loads on first import, API warms up.
echo   - The web window may print its port after the API window is ready.
pause
