@echo off
rem Installation complete de Filming CT Vitalife (cle USB). Double-cliquer.
rem Deja installe ? METTRE_A_JOUR.cmd suffit.
setlocal
title Installation Filming CT Vitalife
set "FICHIER=%~f0"
set "SCRIPT=%~dp0VitalifeFilming\installation\installer.ps1"
net session >nul 2>&1
if errorlevel 1 (
  echo Demande des droits administrateur... Repondez OUI a la question de Windows.
  powershell -NoProfile -Command "try { Start-Process -FilePath $env:FICHIER -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
  if errorlevel 1 (
    echo ECHEC : impossible d obtenir les droits administrateur.
    echo Clic droit sur INSTALLER.cmd puis "Executer en tant qu administrateur".
    pause
  )
  exit /b
)
echo Droits administrateur : OK
if not exist "%SCRIPT%" (
  echo ERREUR : dossier VitalifeFilming introuvable a cote de ce fichier.
  echo Si vous avez ouvert le zip : clic droit sur le zip, "Extraire tout", puis lancer INSTALLER.cmd
  echo depuis le dossier extrait.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" && (echo. & echo Installation terminee.) || (echo. & echo L INSTALLATION A ECHOUE : prenez une photo de cette fenetre.)
pause
