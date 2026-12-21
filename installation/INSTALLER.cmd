@echo off
rem Lance l'installation en administrateur (Windows demande la confirmation).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File \"%~dp0VitalifeFilming\installation\installer.ps1\"'"
