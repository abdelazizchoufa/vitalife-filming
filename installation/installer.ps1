# Installation complete (ou mise a jour depuis la cle) de Filming CT Vitalife sur le PC manip. A lancer via INSTALLER.cmd.
$ErrorActionPreference = "Stop"
$source = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # racine de la cle USB
$cible = "C:\VitalifeFilming"
Write-Host "Filming CT Vitalife - installation dans $cible" -ForegroundColor Cyan

function Copier($de, $vers) {
    if (-not (Test-Path $de)) { throw "Dossier absent de la cle : $de" }
    # /R:2 /W:2 : un fichier bloque donne une erreur claire au lieu d'attendre sans fin.
    robocopy $de $vers /E /R:2 /W:2 /NFL /NDL /NJH /NJS /XD "$de\data" "$de\.git" /XF secret.toml bmvie.ini | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copie impossible : $de (fichier utilise par un autre programme ?)" }
}

# 1. Deja installe : on complete ce que GitHub ne contient pas, puis mise a jour normale
#    (essai avant, sauvegarde, retour arriere). Donnees, reglages et identifiants sont gardes.
if ((Test-Path "$cible\config\filming.toml") -and (Test-Path "$cible\python\python.exe")) {
    Write-Host "Filming CT est deja installe : mise a jour (donnees et reglages conserves)."
    if (-not (Test-Path "$cible\vendor\grammalecte")) { Copier "$source\VitalifeFilming\vendor" "$cible\vendor" }
    if (-not (Test-Path "$cible\config\livret\dos.jpg")) { Copier "$source\VitalifeFilming\config\livret" "$cible\config\livret" }
    # Ancienne copie de Python incomplete ou trop vieille : on la complete depuis la cle.
    & "$cible\python\python.exe" -c "import fastapi, uvicorn, httpx, pydicom, pynetdicom, numpy, PIL, reportlab, pypdf, striprtf, win32print, pypdfium2"
    if ($LASTEXITCODE -or -not (Test-Path "$cible\orthanc\Orthanc.exe")) {
        Write-Host "Python ou Orthanc incomplet sur ce PC : je le complete."
        & "$cible\scripts\arreter.ps1"
        Copier "$source\VitalifeFilming\python" "$cible\python"
        Copier "$source\VitalifeFilming\orthanc" "$cible\orthanc"
    }
    & "$source\VitalifeFilming\installation\mettre_a_jour.ps1" -Source "$source\VitalifeFilming"
    if ($LASTEXITCODE) { exit 1 }
    if ((Read-Host "Refaire aussi la configuration (IP, scanner, BMVie, imprimante) ? (O/N) [N]") -match "^[oOyY]") { & "$cible\installation\configurer.ps1" }
    exit 0
}
Copier "$source\VitalifeFilming" $cible
New-Item -ItemType Directory -Force "$cible\data", "$cible\runtime" | Out-Null
if (Test-Path "$source\pilote_konica") { Copier "$source\pilote_konica" "$cible\pilote_konica" }

# 2. Configuration (reseau, scanner, BMVie, imprimante, pare-feu)
& "$cible\installation\configurer.ps1"

# 3. Demarrage automatique + raccourcis
& "$cible\installation\services.ps1"

# 4. Demarrage maintenant + verification
Get-ScheduledTask -TaskName "Vitalife Filming*" | Sort-Object TaskName | ForEach-Object { Start-ScheduledTask -TaskName $_.TaskName; Start-Sleep 6 }
Write-Host "Demarrage des services (30 s)..."
Start-Sleep 30
& "$cible\installation\verifier.ps1"
Write-Host ""
Write-Host "Ouvrez « Filming CT » sur le bureau. Pensez a regler le scanner (LISEZ-MOI.txt)." -ForegroundColor Cyan
