@echo off
chcp 65001 >nul
title CampusFlow Launcher
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\project\scripts\start_portable.ps1"
echo.
echo Launcher exited with code %errorlevel%.
pause