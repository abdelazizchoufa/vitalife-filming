# Installation (ou mise a jour) de Filming CT Vitalife sur le PC manip. A lancer via INSTALLER.cmd.
$ErrorActionPreference = "Stop"
$source = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # racine de la cle USB
$cible = "C:\VitalifeFilming"
Write-Host "Filming CT Vitalife - installation dans $cible" -ForegroundColor Cyan

# 1. Copie (mise a jour : on garde donnees, configuration et identifiants de ce PC)
$maj = Test-Path "$cible\config\filming.toml"
$exclus = @("data", "runtime", "config\filming.toml", "config\secret.toml", "config\bmvie.ini")
if ($maj) {
    Write-Host "Installation existante : mise a jour du programme (donnees et reglages conserves)."
    Get-ScheduledTask -TaskName "Vitalife Filming*" -ErrorAction SilentlyContinue | Stop-ScheduledTask
    foreach ($p in 8090, 11120) {
        Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    }
    robocopy "$source\VitalifeFilming" $cible /E /NFL /NDL /NJH /NJS /XD "$source\VitalifeFilming\data" "$source\VitalifeFilming\runtime" /XF filming.toml secret.toml bmvie.ini | Out-Null
} else {
    robocopy "$source\VitalifeFilming" $cible /E /NFL /NDL /NJH /NJS | Out-Null
}
New-Item -ItemType Directory -Force "$cible\data", "$cible\runtime" | Out-Null
Copy-Item "$source\pilote_konica" "$cible\pilote_konica" -Recurse -Force -ErrorAction SilentlyContinue

# 2. Configuration (reseau, scanner, BMVie, imprimante, pare-feu)
if (-not $maj -or ((Read-Host "Refaire la configuration (IP, scanner, BMVie, imprimante) ? (O/N) [N]") -match "^[oOyY]")) {
    & "$cible\installation\configurer.ps1"
}

# 3. Demarrage automatique a l'ouverture de session
$util = "$env:USERDOMAIN\$env:USERNAME"
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$reglages = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$qui = New-ScheduledTaskPrincipal -UserId $util -LogonType Interactive -RunLevel Limited
foreach ($t in @(@("1 Reception (Orthanc)", "lancer_orthanc.ps1", 0), @("2 Impression DICOM", "lancer_impression.ps1", 20), @("3 Application", "lancer_app.ps1", 25))) {
    $nom = "Vitalife Filming - " + $t[0]
    $action = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$cible\scripts\$($t[1])`"" -WorkingDirectory $cible
    $declencheur = New-ScheduledTaskTrigger -AtLogOn -User $util
    $declencheur.Delay = "PT$($t[2])S"
    Register-ScheduledTask -TaskName $nom -Action $action -Trigger $declencheur -Principal $qui -Settings $reglages -Force | Out-Null
}
Write-Host "Demarrage automatique programme (a chaque ouverture de session de $util)." -ForegroundColor Green

# 4. Raccourci sur le bureau
$lien = "$env:PUBLIC\Desktop\Filming CT.url"
Set-Content -Path $lien -Encoding ASCII -Value @("[InternetShortcut]", "URL=http://127.0.0.1:8090/", "IconFile=$cible\installation\filming.ico", "IconIndex=0")
$coquille = New-Object -ComObject WScript.Shell
foreach ($r in @(@("Démarrer Filming", "demarrer.ps1", "Minimized"), @("Arrêter Filming", "arreter.ps1", "Normal"))) {
    $l = $coquille.CreateShortcut("$env:PUBLIC\Desktop\$($r[0]).lnk")
    $l.TargetPath = $ps
    $l.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$cible\scripts\$($r[1])`""
    $l.WorkingDirectory = $cible
    $l.IconLocation = "$cible\installation\filming.ico"
    $l.WindowStyle = $(if ($r[2] -eq "Minimized") { 7 } else { 1 })
    $l.Save()
}
Write-Host "Raccourcis « Filming CT », « Démarrer Filming » et « Arrêter Filming » crees sur le bureau." -ForegroundColor Green

# 5. Demarrage maintenant + verification
Get-ScheduledTask -TaskName "Vitalife Filming*" | Sort-Object TaskName | ForEach-Object { Start-ScheduledTask -TaskName $_.TaskName; Start-Sleep 6 }
Write-Host "Demarrage des services (30 s)..."
Start-Sleep 30
& "$cible\installation\verifier.ps1"
Write-Host ""
Write-Host "Ouvrez « Filming CT » sur le bureau. Pensez a regler le scanner (LISEZ-MOI.txt)." -ForegroundColor Cyan
