# Arrete completement Filming CT. ATTENTION : le scanner ne peut plus envoyer d'images ni de films.
$racine = Split-Path -Parent $PSScriptRoot
Get-ScheduledTask -TaskName "Vitalife Filming*" -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
foreach ($p in 8090, 11120) {
    Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}
& "$racine\scripts\arreter_orthanc.ps1"
Write-Host "Filming CT est arrete. Pour le relancer : raccourci « Démarrer Filming » (ou redemarrer le PC)."
Start-Sleep 4
