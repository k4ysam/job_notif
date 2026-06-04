@echo off
rem Start the background scraper silently (no console window).
rem This is the process to add to the Windows Startup folder.
cd /d "%~dp0"
start "" /B pythonw job_monitor.py
