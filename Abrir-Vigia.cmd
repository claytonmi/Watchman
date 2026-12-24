@echo off
cd /d "%~dp0"
"%USERPROFILE%\.venvs\vigia\Scripts\python.exe" servidor.py %*
if errorlevel 1 pause
