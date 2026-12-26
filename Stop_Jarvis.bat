@echo off
cd /d "%~dp0"
if exist jarvis.pid (
    set /p JPID=<jarvis.pid
    taskkill /PID %JPID% /F >nul 2>&1
    del jarvis.pid >nul 2>&1
)
