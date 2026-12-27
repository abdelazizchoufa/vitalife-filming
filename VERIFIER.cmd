@echo off
rem Verification complete de Filming CT Vitalife. Double-cliquer. Ne modifie rien.
setlocal
title Verification Filming CT Vitalife
set PYTHONHOME=
set PYTHONPATH=
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
chcp 65001 >nul
set "RAC=%~dp0"
if not exist "%RAC%outils\verifier.py" set "RAC=C:\VitalifeFilming\"
if not exist "%RAC%outils\verifier.py" (
  echo Filming CT n est pas installe sur ce PC, ou la version est trop ancienne : lancez METTRE_A_JOUR.cmd.
  pause
  exit /b 1
)
set "PY=%RAC%python\python.exe"
if exist "%RAC%.venv\Scripts\python.exe" set "PY=%RAC%.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Python est absent de %RAC% : refaire l installation complete avec INSTALLER.cmd.
  pause
  exit /b 1
)
"%PY%" "%RAC%outils\verifier.py" --rapport "%USERPROFILE%\Desktop\VERIFICATION_FILMING.txt"
echo.
pause
