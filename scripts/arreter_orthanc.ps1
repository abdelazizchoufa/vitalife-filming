# Arrete l'instance Orthanc VITAFILM lancee par lancer_orthanc.ps1 (et seulement elle).
$racine = Split-Path -Parent $PSScriptRoot
$fichier = Join-Path $racine "runtime\orthanc.pid"
if (Test-Path $fichier) {
    $id = [int](Get-Content $fichier)
    Stop-Process -Id $id -ErrorAction SilentlyContinue
    Remove-Item $fichier
    Write-Host "Orthanc VITAFILM arrete (processus $id)."
} else { Write-Host "Aucune instance VITAFILM lancee par ce script." }
