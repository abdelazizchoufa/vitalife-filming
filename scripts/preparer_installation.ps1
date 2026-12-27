# Fabrique le dossier d'installation complet (hors ligne) pour un autre PC.
# Usage : scripts\preparer_installation.ps1 [-Sortie C:\Users\PA\VitalifeFilming_Installation]
param([string]$Sortie = "$env:USERPROFILE\VitalifeFilming_Installation")
$ErrorActionPreference = "Stop"
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
$venv = "$racine\.venv"
$base = (Get-Content "$venv\pyvenv.cfg" | Where-Object { $_ -like "home = *" }).Substring(7).Trim()
$app = "$Sortie\VitalifeFilming"
if (Test-Path $Sortie) { Remove-Item $Sortie -Recurse -Force }
New-Item -ItemType Directory -Force $app | Out-Null
function Copier($de, $vers, [string[]]$xd = @(), [string[]]$xf = @()) {
    $a = @($de, $vers, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/R:1", "/W:1")
    if ($xd.Count) { $a += "/XD"; $a += $xd }
    if ($xf.Count) { $a += "/XF"; $a += $xf }
    robocopy @a | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copie impossible : $de" }
}
Write-Host "1/5 Programme (sans donnees patients, sans secrets)"
Copier $racine $app @("$racine\.git", "$racine\.venv", "$racine\data", "$racine\runtime", "$racine\exports", "$racine\tests", "__pycache__", ".pytest_cache") @("secret.toml", "bmvie.ini", "*.pyc", "*.zip")
New-Item -ItemType Directory -Force "$app\runtime" | Out-Null
foreach ($f in "lexique_ajouts.txt", "phrases.json") { if (Test-Path "$racine\runtime\$f") { Copy-Item "$racine\runtime\$f" "$app\runtime\" } }

Write-Host "2/5 Python $base + modules"
Copier $base "$app\python" @("$base\Lib\site-packages", "$base\Scripts", "$base\Doc", "$base\Lib\test", "$base\Lib\idlelib", "$base\tcl", "$base\Lib\tkinter", "$base\include", "$base\libs", "__pycache__")
Copier "$venv\Lib\site-packages" "$app\python\Lib\site-packages" @("__pycache__")

Write-Host "3/5 Orthanc"
$orthanc = & "$venv\Scripts\python.exe" -c "from filming import config; print(config.charger().orthanc_exe)"
New-Item -ItemType Directory -Force "$app\orthanc" | Out-Null
Copy-Item $orthanc "$app\orthanc\"
Copy-Item (Join-Path (Split-Path $orthanc) "License.rtf") "$app\orthanc\" -ErrorAction SilentlyContinue

Write-Host "4/5 Pilote Konica"
$inf = (Get-PrinterDriver -Name "KONICA MINOLTA Universal PCL").InfPath
Copier (Split-Path $inf) "$Sortie\pilote_konica"

Write-Host "5/5 Configuration type + lanceurs"
$py = "$app\python\python.exe"
& $py "$app\installation\regler_config.py" orthanc executable "orthanc/Orthanc.exe" | Out-Null
& $py "$app\installation\regler_config.py" bmvie fichier_identifiants "config/bmvie.ini" | Out-Null
& $py "$app\installation\regler_config.py" pc_manip ip "A_RELEVER" | Out-Null
& $py "$app\outils\maj.py" marquer $app
if ($LASTEXITCODE) { throw "VERSION.json non ecrit" }
Copy-Item "$racine\installation\INSTALLER.cmd", "$racine\installation\DIAGNOSTIC.cmd", "$racine\installation\LISEZ-MOI.txt" $Sortie
& $py -c "from PIL import Image, ImageDraw; im=Image.new('RGBA',(64,64),(21,101,192,255)); d=ImageDraw.Draw(im); d.rectangle((14,10,50,54),fill='white'); d.rectangle((20,18,44,30),fill=(21,101,192)); d.rectangle((20,36,44,48),fill=(21,101,192)); im.save(r'$app\installation\filming.ico', sizes=[(16,16),(32,32),(48,48),(64,64)])"

$taille = [math]::Round(((Get-ChildItem $Sortie -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB)
Write-Host "Dossier pret : $Sortie ($taille Mo)" -ForegroundColor Green
