@echo off
rem Open the Job Board UI window (no console window).
rem This is what the "Open App" toast button and you click to view jobs.
cd /d "%~dp0"
start "" /B pythonw app.py
