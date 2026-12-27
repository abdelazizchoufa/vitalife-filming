@echo off
rem Diagnostic d installation Filming CT Vitalife. Ecrit DIAGNOSTIC_RESULTAT.txt a cote de ce fichier.
set "R=%~dp0DIAGNOSTIC_RESULTAT.txt"
if not exist "%~dp0." set "R=%USERPROFILE%\Desktop\DIAGNOSTIC_RESULTAT.txt"
echo Diagnostic en cours, patientez...
> "%R%" echo === DIAGNOSTIC FILMING CT VITALIFE ===
>> "%R%" echo Date : %DATE% %TIME%
>> "%R%" echo Dossier du fichier : %~dp0
>> "%R%" echo Ordinateur : %COMPUTERNAME%   Architecture : %PROCESSOR_ARCHITECTURE% %PROCESSOR_ARCHITEW6432%
>> "%R%" ver
>> "%R%" echo.
>> "%R%" echo --- Droits administrateur ---
net session >nul 2>&1 && (>> "%R%" echo OUI) || (>> "%R%" echo NON)
>> "%R%" echo --- Contenu du dossier ---
>> "%R%" dir /b "%~dp0"
>> "%R%" echo --- Fichiers cles ---
for %%F in ("VitalifeFilming\installation\installer.ps1" "VitalifeFilming\python\python.exe" "VitalifeFilming\filming\main.py") do (if exist "%~dp0%%~F" (>> "%R%" echo OK      %%~F) else (>> "%R%" echo ABSENT  %%~F))
>> "%R%" echo --- PowerShell ---
where powershell >> "%R%" 2>&1
powershell -NoProfile -Command "$PSVersionTable.PSVersion.ToString(); Get-ExecutionPolicy -List | Out-String" >> "%R%" 2>&1
>> "%R%" echo --- Python embarque ---
"%~dp0VitalifeFilming\python\python.exe" -c "import sys; print(sys.version)" >> "%R%" 2>&1
"%~dp0VitalifeFilming\python\python.exe" -c "import fastapi, pydicom, pynetdicom, numpy, PIL, reportlab; print(\"modules OK\")" >> "%R%" 2>&1
>> "%R%" echo --- Reseau ---
ipconfig | findstr /i "IPv4 passerelle gateway" >> "%R%"
>> "%R%" echo --- Installation precedente ---
if exist C:\VitalifeFilming\config\filming.toml (>> "%R%" echo C:\VitalifeFilming existe) else (>> "%R%" echo pas d installation dans C:\VitalifeFilming)
>> "%R%" echo --- Essai de l installateur (sans rien installer : verification de lecture du script) ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $null = [scriptblock]::Create((Get-Content -Raw '%~dp0VitalifeFilming\installation\installer.ps1')); 'script lisible OK' } catch { 'ERREUR script : ' + $_ }" >> "%R%" 2>&1
echo.
echo Termine. Resultat : %R%
notepad "%R%"
