@echo off
chcp 65001 >nul
title CampusFlow Setup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\project\scripts\setup_portable.ps1"
pause