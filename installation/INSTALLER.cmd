@echo off
rem Installation / mise a jour de Filming CT Vitalife. Double-cliquer.
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo Demande des droits administrateur... Repondez OUI a la question de Windows.
  powershell -NoProfile -Command "Start-Process -FilePath \"%~f0\" -Verb RunAs"
  if errorlevel 1 (
    echo.
    echo ECHEC : impossible d obtenir les droits administrateur.
    echo Faites un clic droit sur INSTALLER.cmd puis "Executer en tant qu administrateur".
    pause
  )
  exit /b
)
echo Droits administrateur : OK
if not exist "%~dp0VitalifeFilming\installation\installer.ps1" (
  echo ERREUR : dossier VitalifeFilming introuvable a cote de ce fichier.
  echo Copiez TOUT le dossier VitalifeFilming_Installation sur C:\ puis relancez.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0VitalifeFilming\installation\installer.ps1"
echo.
if errorlevel 1 (echo L INSTALLATION A ECHOUE : prenez une photo de cette fenetre.) else (echo Installation terminee.)
pause
