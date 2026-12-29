@echo off
rem ============================================================
rem  Compatibility wrapper: delegates to the sole official launcher
rem  scripts\start_qihang.bat. Kept so old habits/doc links keep
rem  working; no second port or logic lives here.
rem  Usage: start_dev.bat [port] [--check]
rem ============================================================
setlocal
set "ROOT=%~dp0"
call "%ROOT%scripts\start_qihang.bat" %*
exit /b %errorlevel%
