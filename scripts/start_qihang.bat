@echo off
rem ============================================================
rem  Qihang local one-click launcher (sole official entry)
rem  Binds 127.0.0.1 only. No LAN / public / remote modes.
rem  Usage: scripts\start_qihang.bat [port] [--check]
rem    port    optional, default 8000; --check may come first or second
rem    --check only verify env + build artifacts, do not start
rem ============================================================
setlocal EnableExtensions
pushd "%~dp0.."
set "ROOT=%CD%\"
popd
set "PORT=8000"
set "CHECKMODE=0"
set "ARG1=%~1"
set "ARG2=%~2"

if /i "%ARG1%"=="--check" set "CHECKMODE=1"
if /i "%ARG2%"=="--check" set "CHECKMODE=1"
if not "%ARG1%"=="" if not "%ARG1%"=="--check" (
    echo %ARG1%^| findstr /r "^[0-9][0-9]*$" >nul
    if errorlevel 1 (
        echo [ERROR] unknown argument: %ARG1%
        echo Usage: scripts\start_qihang.bat [port] [--check]
        exit /b 2
    )
    set "PORT=%ARG1%"
)
if not "%ARG2%"=="" if not "%ARG2%"=="--check" (
    echo %ARG2%^| findstr /r "^[0-9][0-9]*$" >nul
    if errorlevel 1 (
        echo [ERROR] unknown argument: %ARG2%
        echo Usage: scripts\start_qihang.bat [port] [--check]
        exit /b 2
    )
    set "PORT=%ARG2%"
)

set "ENV_OK=1"

rem --- 1. Python venv ---
if not exist "%ROOT%.venv\Scripts\python.exe" (
    echo [MISSING] .venv not found at %ROOT%.venv
    echo          run: py -3.12 -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    set "ENV_OK=0"
)
if exist "%ROOT%.venv\Scripts\python.exe" (
    "%ROOT%.venv\Scripts\python.exe" --version >nul 2>&1
    if errorlevel 1 (
        echo [MISSING] .venv python failed to run
        set "ENV_OK=0"
    )
)

rem --- 2. .env ---
if not exist "%ROOT%.env" (
    echo [MISSING] .env not found. Copy .env.example to .env and fill in values.
    set "ENV_OK=0"
)

rem --- 3. Node / npm ---
where node >nul 2>&1
if errorlevel 1 (
    echo [MISSING] node not found in PATH. Install Node.js 18+ and retry.
    set "ENV_OK=0"
)
where npm >nul 2>&1
if errorlevel 1 (
    echo [MISSING] npm not found in PATH. Install Node.js 18+ and retry.
    set "ENV_OK=0"
)

rem --- 4. frontend deps + dist ---
if not exist "%ROOT%web\node_modules" (
    if "%CHECKMODE%"=="1" (
        echo [MISSING] web\node_modules missing ^(run npm install in web\ first^)
        set "ENV_OK=0"
    ) else (
        echo [INSTALL] web\node_modules missing. Installing frontend dependencies...
        pushd "%ROOT%web"
        call npm install
        set "RC=%errorlevel%"
        popd
        if not "%RC%"=="0" (
            echo [ERROR] npm install failed
            exit /b 3
        )
    )
)
if not exist "%ROOT%web\dist\index.html" (
    if "%CHECKMODE%"=="1" (
        echo [MISSING] web\dist\index.html missing ^(run scripts\build_web.ps1 first^)
        set "ENV_OK=0"
    ) else (
        echo [BUILD] web\dist missing. Running build_web.ps1 ...
        powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\build_web.ps1"
        if errorlevel 1 (
            echo [ERROR] frontend build failed; refusing to start API-only
            exit /b 3
        )
    )
)

if "%ENV_OK%"=="0" (
    echo.
    echo [RESULT] environment check FAILED. Fix the items above and retry.
    exit /b 1
)

if "%CHECKMODE%"=="1" (
    echo.
    echo [RESULT] environment check PASSED. Nothing started in --check mode.
    exit /b 0
)

rem --- start backend (127.0.0.1 only) as a detached child process ---
rem    output goes to logs\ so a failed start is diagnosable
if not exist "%ROOT%logs" mkdir "%ROOT%logs"
powershell -NoProfile -Command "Start-Process -FilePath '%ROOT%.venv\Scripts\python.exe' -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','%PORT%' -WorkingDirectory '%ROOT%' -RedirectStandardOutput '%ROOT%logs\backend_%PORT%.out.log' -RedirectStandardError '%ROOT%logs\backend_%PORT%.err.log'"

rem --- poll /health until status/db/duckdb all ok (max ~60s) ---
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 30;$i++){ try { $r=Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:%PORT%/health; $j=$r.Content|ConvertFrom-Json; if($j.status -eq 'ok' -and $j.db -eq 'ok' -and $j.duckdb -eq 'ok'){ $ok=$true; break } } catch {}; Start-Sleep -Seconds 2 }; if($ok){ exit 0 } else { exit 1 }"
if errorlevel 1 (
    echo.
    echo [FAIL] backend did not pass /health check - status/db/duckdb must all be ok.
    echo        See startup logs: %ROOT%logs\backend_%PORT%.out.log and .err.log
    exit /b 1
)

echo.
echo [OK] backend healthy at http://127.0.0.1:%PORT%
echo        local accounts: see README and the local account notes; passwords are never printed.
start "" "http://127.0.0.1:%PORT%/"
exit /b 0
