# Lance le serveur d'impression DICOM (films de l'impression virtuelle du scanner).
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Set-Location $racine
& $(if (Test-Path "$racine\.venv\Scripts\python.exe") { "$racine\.venv\Scripts\python.exe" } else { "$racine\python\python.exe" }) -m filming.impression
