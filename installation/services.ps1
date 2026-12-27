# Demarrage automatique + raccourcis du bureau (administrateur). Relancable sans risque.
$ErrorActionPreference = "Stop"
$cible = Split-Path -Parent $PSScriptRoot
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"

# L'utilisateur de la session ouverte, pas le compte administrateur qui a repondu a Windows.
$util = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $util) { $util = "$env:USERDOMAIN\$env:USERNAME" }
$reglages = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$qui = New-ScheduledTaskPrincipal -UserId $util -LogonType Interactive -RunLevel Limited
foreach ($t in @(@("1 Reception (Orthanc)", "lancer_orthanc.ps1", 0), @("2 Impression DICOM", "lancer_impression.ps1", 20), @("3 Application", "lancer_app.ps1", 25))) {
    $action = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$cible\scripts\$($t[1])`"" -WorkingDirectory $cible
    $declencheur = New-ScheduledTaskTrigger -AtLogOn -User $util
    $declencheur.Delay = "PT$($t[2])S"
    Register-ScheduledTask -TaskName ("Vitalife Filming - " + $t[0]) -Action $action -Trigger $declencheur -Principal $qui -Settings $reglages -Force | Out-Null
}
Write-Host "Demarrage automatique programme (a chaque ouverture de session de $util)." -ForegroundColor Green

$bureau = "$env:PUBLIC\Desktop"
Set-Content -Path "$bureau\Filming CT.url" -Encoding ASCII -Value @("[InternetShortcut]", "URL=http://127.0.0.1:8090/", "IconFile=$cible\installation\filming.ico", "IconIndex=0")
$coquille = New-Object -ComObject WScript.Shell
function Creer-Raccourci($nom, $programme, $arguments, $fenetre) {
    $l = $coquille.CreateShortcut("$bureau\$nom.lnk")
    $l.TargetPath = $programme
    $l.Arguments = $arguments
    $l.WorkingDirectory = $cible
    if (Test-Path "$cible\installation\filming.ico") { $l.IconLocation = "$cible\installation\filming.ico" }
    $l.WindowStyle = $fenetre
    $l.Save()
}
Creer-Raccourci "Démarrer Filming" $ps "-NoProfile -ExecutionPolicy Bypass -File `"$cible\scripts\demarrer.ps1`"" 7
Creer-Raccourci "Arrêter Filming" $ps "-NoProfile -ExecutionPolicy Bypass -File `"$cible\scripts\arreter.ps1`"" 1
Creer-Raccourci "Vérifier Filming" "$cible\VERIFIER.cmd" "" 1
Creer-Raccourci "Mettre à jour Filming" "$cible\METTRE_A_JOUR.cmd" "" 1
Write-Host "Raccourcis crees sur le bureau : Filming CT, Démarrer, Arrêter, Vérifier, Mettre à jour." -ForegroundColor Green
