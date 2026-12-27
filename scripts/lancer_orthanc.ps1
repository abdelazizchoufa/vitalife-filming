# Lance l'instance Orthanc VITAFILM (reception des images du scanner).
# Developpement : lancement manuel. Production (phase 5) : service Windows.
$ErrorActionPreference = "Stop"
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue   # PYTHONHOME pointe vers ZKBioTime
Set-Location $racine   # sinon Python ne trouve pas le programme (ou prend celui d'un autre dossier)
$py = $(if (Test-Path "$racine\.venv\Scripts\python.exe") { "$racine\.venv\Scripts\python.exe" } else { "$racine\python\python.exe" })
& $py -c "from filming import config, orthanc_config; print(orthanc_config.ecrire(config.charger()))"
if ($LASTEXITCODE) { throw "Configuration d'Orthanc non ecrite." }
if (Get-NetTCPConnection -State Listen -LocalPort (& $py -c "from filming import config; print(config.charger().port_dicom)") -ErrorAction SilentlyContinue) {
    Write-Host "La reception est deja demarree."; exit 0
}
$conf = Join-Path $racine "runtime\orthanc\orthanc.json"
$logs = Join-Path $racine "runtime\orthanc"
$exe = (& $py -c "from filming import config; print(config.charger().orthanc_exe)")
$p = Start-Process $exe -ArgumentList "`"$conf`"", "--logdir=`"$logs`"" -WindowStyle Hidden -PassThru
Set-Content -Path (Join-Path $racine "runtime\orthanc.pid") -Value $p.Id
Write-Host "Orthanc VITAFILM demarre (processus $($p.Id))."
