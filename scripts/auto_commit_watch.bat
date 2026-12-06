@echo off
rem Qihang auto-commit watcher: double-click to start, keep this window open
rem Change 60 to your preferred quiet seconds if needed
title Qihang AutoCommit Watcher
cd /d D:\qihang
"D:\qihang\.venv\Scripts\python.exe" scripts\auto_commit.py --watch 60
pause
