@echo off
rem Launch the job monitor silently in the background (no console window).
cd /d "%~dp0"
start "" /B pythonw job_monitor.py
