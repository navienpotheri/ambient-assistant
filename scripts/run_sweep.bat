@echo off
cd /d "%~dp0.."
".venv\Scripts\python.exe" -m scripts.run_sweep >> sweep_cron.log 2>&1
