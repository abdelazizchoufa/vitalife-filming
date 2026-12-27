@echo off
rem Mise a jour de Filming CT Vitalife depuis GitHub. Double-cliquer.
rem Sans internet : poser vitalife-filming-main.zip (telecharge sur GitHub) a cote de ce fichier.
setlocal
title Mise a jour Filming CT Vitalife
set "FICHIER=%~f0"
set "ICI=%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo Demande des droits administrateur... Repondez OUI a la question de Windows.
  powershell -NoProfile -Command "try { Start-Process -FilePath $env:FICHIER -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
  if errorlevel 1 (
    echo ECHEC : droits administrateur refuses.
    echo Clic droit sur METTRE_A_JOUR.cmd puis "Executer en tant qu administrateur".
    pause
  )
  exit /b
)
set "SOURCE="
set "TRAVAIL=%TEMP%\VitalifeFilming_maj"
rem Lance depuis un dossier GitHub deja extrait : on utilise ce dossier, sans telecharger.
if exist "%ICI%filming\main.py" if exist "%ICI%installation\mettre_a_jour.ps1" set "SOURCE=%ICI%."
if /i "%ICI%"=="C:\VitalifeFilming\" set "SOURCE="
if not defined SOURCE powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; try { if (Test-Path $env:TRAVAIL) { Remove-Item $env:TRAVAIL -Recurse -Force }; $null = New-Item -ItemType Directory $env:TRAVAIL; $z = Join-Path $env:TRAVAIL 'maj.zip'; $local = Join-Path $env:ICI 'vitalife-filming-main.zip'; if (Test-Path $local) { Write-Host 'Fichier vitalife-filming-main.zip trouve : pas de telechargement.'; Copy-Item $local $z } else { Write-Host 'Telechargement depuis GitHub...'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest 'https://github.com/abdelazizchoufa/vitalife-filming/archive/refs/heads/main.zip' -OutFile $z -UseBasicParsing }; Expand-Archive $z $env:TRAVAIL } catch { Write-Host ('ECHEC : ' + $_.Exception.Message) -ForegroundColor Red; exit 1 }"
if not defined SOURCE if errorlevel 1 (
  echo Pas d acces a GitHub. Sur un autre PC, telecharger le zip sur GitHub [Code puis Download ZIP],
  echo le copier a cote de ce fichier sous le nom vitalife-filming-main.zip, puis relancer.
  pause
  exit /b 1
)
if not defined SOURCE set "SOURCE=%TRAVAIL%\vitalife-filming-main"
if not exist "%SOURCE%\installation\mettre_a_jour.ps1" (
  echo ECHEC : la version telechargee est incomplete. Recommencez dans quelques minutes.
  pause
  exit /b 1
)
rem Une seule ligne : ce fichier est lui-meme remplace pendant la mise a jour.
powershell -NoProfile -ExecutionPolicy Bypass -File "%SOURCE%\installation\mettre_a_jour.ps1" -Source "%SOURCE%" || (echo. & echo MISE A JOUR NON FAITE : prenez une photo de cette fenetre.) & echo. & pause & exit /b
