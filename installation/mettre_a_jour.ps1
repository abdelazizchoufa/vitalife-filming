# Mise a jour de Filming CT Vitalife. Lance par METTRE_A_JOUR.cmd (ou INSTALLER.cmd si deja installe).
# Rien n'est modifie tant que la nouvelle version n'a pas ete essayee sur ce PC ; en cas d'echec, l'ancienne est remise.
#   -Essai : test de developpement (ni administrateur, ni taches, ni pare-feu, ni questions).
param([string]$Source = (Split-Path -Parent $PSScriptRoot), [string]$Cible = "C:\VitalifeFilming", [switch]$Essai)
$ErrorActionPreference = "Stop"
Remove-Item Env:PYTHONHOME, Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"
$env:PYTHONDONTWRITEBYTECODE = "1"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$Source = (Resolve-Path $Source).Path.TrimEnd("\")

function Etape($t) { Write-Host ""; Write-Host "=== $t ===" -ForegroundColor Cyan }
function Echouer($t) {
    Write-Host ""; Write-Host "MISE A JOUR NON FAITE : $t" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path "$Cible\filming\main.py") -or -not (Test-Path "$Cible\python\python.exe")) {
    Echouer "Filming CT n'est pas (ou pas completement) installe dans $Cible. Faire l'installation complete avec INSTALLER.cmd (cle USB)."
}
$Cible = (Resolve-Path $Cible).Path.TrimEnd("\")
if ($Source -eq $Cible) { Echouer "la nouvelle version doit venir d'un autre dossier que $Cible." }
$py = "$Cible\python\python.exe"
$maj = "$Source\outils\maj.py"
New-Item -ItemType Directory -Force "$Cible\runtime" | Out-Null
try { Start-Transcript -Path "$Cible\runtime\mise_a_jour.log" -Append | Out-Null } catch {}

# Module de correction par IA (facultatif) : installe s'il manque et si Internet est la.
# Un echec ne bloque jamais la mise a jour : seul le bouton « Corriger avec l'IA » reste absent.
# « Continue » : avec PowerShell 5.1, un simple message d'erreur de python arreterait toute la mise a jour.
$ErrorActionPreference = "Continue"
& $py -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('anthropic') else 1)"
if ($LASTEXITCODE) {
    Write-Host "Installation du module de correction par IA (Internet)..."
    & $py -m pip install --quiet --disable-pip-version-check --retries 1 --timeout 15 anthropic
    if ($LASTEXITCODE) { Write-Host "Module IA non installe (pas d'Internet ou pip absent) : le reste fonctionne." -ForegroundColor Yellow }
}
$ErrorActionPreference = "Stop"

function Lancer-Maj { & $py $maj @args | Out-Host; return ($LASTEXITCODE -eq 0) }
function Lire-Config($expr) {
    Push-Location $Cible
    try { return (& $py -c "from filming import config; c=config.charger(); print($expr)") } finally { Pop-Location }
}
function Lire-Taches { if ($Essai) { @() } else { @(Get-ScheduledTask -TaskName "Vitalife Filming*" -ErrorAction SilentlyContinue | Sort-Object TaskName) } }

function Arreter-Services {
    # Desactivees le temps de la copie : sinon Windows les relance au bout d'une minute.
    Lire-Taches | Disable-ScheduledTask | Out-Null
    Lire-Taches | Stop-ScheduledTask -ErrorAction SilentlyContinue
    # Uniquement les programmes de CE dossier (jamais un autre Python ou un autre Orthanc de ce PC).
    for ($essaiArret = 0; $essaiArret -lt 10; $essaiArret++) {
        $restants = @(Get-CimInstance Win32_Process | Where-Object {
            $_.ProcessId -ne $PID -and (
                ($_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Cible\", "OrdinalIgnoreCase")) -or
                ($_.CommandLine -and ($_.CommandLine -like "*$Cible\scripts\lancer_*" -or $_.CommandLine -like "*$Cible\runtime\orthanc\orthanc.json*")))
        })
        if (-not $restants.Count) { return }
        $restants | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 700
    }
    throw "un programme de $Cible refuse de s'arreter. Redemarrez le PC puis recommencez."
}

function Demarrer-Services {
    $taches = Lire-Taches
    if ($taches.Count -ge 3) {
        $taches | Enable-ScheduledTask | Out-Null
        foreach ($t in $taches) { Start-ScheduledTask -TaskName $t.TaskName; Start-Sleep 3 }
    } else {
        foreach ($s in "lancer_orthanc.ps1", "lancer_impression.ps1", "lancer_app.ps1") {
            Start-Process powershell -WorkingDirectory $Cible -WindowStyle Hidden -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$Cible\scripts\$s`""
            Start-Sleep 3
        }
    }
}

function Tester-Services($empreinteVoulue) {
    # Vrai seulement si les trois services repondent ET que c'est bien la nouvelle version qui tourne.
    $limite = (Get-Date).AddSeconds($(if ($Essai) { 40 } else { 100 }))
    while ((Get-Date) -lt $limite) {
        Start-Sleep 2
        try {
            $e = Invoke-RestMethod "http://127.0.0.1:$portWeb/api/etat" -TimeoutSec 10
            $films = [bool](Get-NetTCPConnection -State Listen -LocalPort $portImp -ErrorAction SilentlyContinue)
            if ($e.orthanc_disponible -and $films -and (-not $empreinteVoulue -or $e.version.empreinte -eq $empreinteVoulue)) { return $true }
        } catch {}
    }
    return $false
}

function Lire-Envois {
    @(Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -in $portDicom, $portImp -and $_.RemoteAddress -notin "127.0.0.1", "::1" })
}

# ---------------------------------------------------------------- 1. controle (ne modifie rien)
Etape "1/5 Controle de la nouvelle version (rien n'est modifie)"
$nouvelle = & $py $maj empreinte $Source
$actuelle = & $py $maj empreinte $Cible
Write-Host "  Installee : $actuelle"
Write-Host "  Nouvelle  : $nouvelle"
if (-not (Lancer-Maj controler $Source $Cible)) { Echouer "voir le point [ KO ] ci-dessus. L'installation actuelle n'a pas ete touchee." }
$voulue = ($nouvelle -split " ")[-1]
if ($nouvelle -eq $actuelle) { Write-Host "  Ce PC a deja cette version : elle sera simplement reinstallee." -ForegroundColor Yellow }
$portDicom, $portImp, $portWeb = (Lire-Config "c.port_dicom, c.port_impression, c.port_web") -split " " | ForEach-Object { [int]$_ }
if (-not $Essai) {
    Write-Host ""
    Write-Host "Le scanner ne pourra pas envoyer pendant environ 1 minute." -ForegroundColor Yellow
    if ((Read-Host "Aucun examen ni impression en cours ? Lancer la mise a jour (O/N)") -notmatch "^[oOyY]") { Echouer "annulee." }
}
for ($a = 0; (Lire-Envois).Count -and $a -lt 36; $a++) {
    if ($a -eq 0) { Write-Host "  Un envoi est en cours : j'attends la fin (3 minutes au plus)..." -ForegroundColor Yellow }
    Start-Sleep 5
}
if ((Lire-Envois).Count) { Echouer "le scanner ou Myrian envoie encore des images. Recommencez apres." }

# ---------------------------------------------------------------- 2 a 4. arret, copie, redemarrage
$fait = $false
$copie = $false
try {
    Etape "2/5 Arret des services"
    Arreter-Services
    Etape "3/5 Sauvegarde puis copie"
    $copie = $true
    if (-not (Lancer-Maj appliquer $Source $Cible)) { throw "la copie a echoue." }
    if (-not $Essai) {
        # Un souci ici ne doit pas annuler la mise a jour : la verification finale le signalera.
        foreach ($s in "installation\services.ps1", "scripts\pare_feu.ps1") {
            try { & "$Cible\$s" } catch { Write-Host "  ATTENTION ($s) : $($_.Exception.Message)" -ForegroundColor Yellow }
        }
    }
    Etape "4/5 Redemarrage"
    Demarrer-Services
    if (-not (Tester-Services $voulue)) { throw "la nouvelle version ne demarre pas correctement." }
    Write-Host "  Reception, films et application repondent." -ForegroundColor Green
    $fait = $true
} catch {
    Write-Host ""; Write-Host "PROBLEME : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Retour a la version precedente..." -ForegroundColor Yellow
    try { Arreter-Services } catch { Write-Host $_.Exception.Message -ForegroundColor Red }
    $remise = $true
    if ($copie) { $remise = Lancer-Maj restaurer $Cible }
    Demarrer-Services
    if ($remise -and (Tester-Services $null)) { Write-Host "La version precedente fonctionne de nouveau. Aucune donnee perdue." -ForegroundColor Green }
    else { Write-Host "Les services ne repondent pas : redemarrez le PC, puis lancez « Vérifier Filming »." -ForegroundColor Red }
}

# ---------------------------------------------------------------- 5. verification
if ($fait) {
    Etape "5/5 Verification complete"
    & $py "$Cible\outils\verifier.py" --rapport "$Cible\runtime\VERIFICATION.txt" | Out-Host
    Write-Host ""
    Write-Host "MISE A JOUR REUSSIE : $nouvelle" -ForegroundColor Green
}
try { Stop-Transcript | Out-Null } catch {}
if (-not $fait) { exit 1 }
exit 0
