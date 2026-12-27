# Demarre Filming CT (reception, impression DICOM, application) puis ouvre la page.
$racine = Split-Path -Parent $PSScriptRoot
function Ecoute($p) { [bool](Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue) }
$taches = Get-ScheduledTask -TaskName "Vitalife Filming*" -ErrorAction SilentlyContinue | Sort-Object TaskName
$services = @(@{ port = 11112; script = "lancer_orthanc.ps1" }, @{ port = 11120; script = "lancer_impression.ps1" }, @{ port = 8090; script = "lancer_app.ps1" })
for ($i = 0; $i -lt 3; $i++) {
    if (Ecoute $services[$i].port) { continue }
    if ($taches -and $taches.Count -ge 3) { Start-ScheduledTask -TaskName $taches[$i].TaskName }
    else { Start-Process powershell -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$racine\scripts\$($services[$i].script)`"" -WorkingDirectory $racine -WindowStyle Hidden }
    Start-Sleep 5
}
Write-Host "Demarrage de Filming CT..."
for ($s = 0; $s -lt 60 -and -not (Ecoute 8090); $s++) { Start-Sleep 1 }
Start-Process "http://127.0.0.1:8090/"
