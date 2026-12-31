@echo off
rem Run one iFinD collection (falls back to free source on failure). Used by Windows Task Scheduler.
rem Set IFIND_ENABLED=0 before calling this script to force the free-source mode.
cd /d "%~dp0.."
"C:\Users\Allen\.workbuddy\binaries\python\versions\3.13.12\python.exe" -X utf8 scripts\collect_ifind.py >> config\ifind_run.log 2>&1
