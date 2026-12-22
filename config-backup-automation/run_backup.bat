@echo off
rem Launcher for Task Scheduler. Passes all options on and returns the exit code.
python "%~dp0backup_configs.py" --config "%~dp0config.json" %*
exit /b %ERRORLEVEL%
