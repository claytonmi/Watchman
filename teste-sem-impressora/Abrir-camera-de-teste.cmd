@echo off
start "" http://localhost:8620
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0camera-de-teste.ps1"
pause
