# Verifie que tout est en place sur le PC manip. Ne modifie rien.
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
$py = "$racine\python\python.exe"
if (Test-Path "$racine\.venv\Scripts\python.exe") { $py = "$racine\.venv\Scripts\python.exe" }
Set-Location $racine
$ko = 0
function Res($ok, $texte, $aide) {
    if ($ok) { Write-Host "[ OK ] $texte" -ForegroundColor Green }
    else { Write-Host "[ KO ] $texte" -ForegroundColor Red; if ($aide) { Write-Host "       -> $aide" }; $script:ko++ }
}
$m = & $py -c "import filming.main, win32print, pypdfium2, reportlab, pynetdicom; print('ok')" 2>&1
Res ($m -eq "ok") "Python et modules" "$m"
$c = & $py -c "from filming import config; c=config.charger(); print(c.scanner_ip or '', c.imprimante, c.port_dicom, c.port_impression, c.port_web, ','.join(c.a_relever) if hasattr(c,'a_relever') else '', sep='|')"
$scanner, $file, $pDicom, $pImp, $pWeb, $arelever = $c -split '\|'
foreach ($p in "arial.ttf","arialbd.ttf","arialbi.ttf","ariali.ttf","calibrib.ttf","times.ttf","timesbd.ttf","seguisb.ttf") {
    Res (Test-Path "C:\Windows\Fonts\$p") "Police $p" "Copier la police dans C:\Windows\Fonts"
}
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$langues = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }
Res (($langues -join ' ') -match "fr") "Lecture OCR en francais ($($langues -join ', '))" "Parametres Windows > Heure et langue > Langue : ajouter Francais (avec reconnaissance de texte)"
Res ([bool](Get-Printer -Name $file -ErrorAction SilentlyContinue)) "Imprimante « $file »" "Relancer installation\configurer.ps1"
Res ([bool]$scanner) "IP du scanner renseignee ($scanner)" "Relancer installation\configurer.ps1"
if ($scanner) { Res (Test-Connection $scanner -Count 1 -Quiet) "Scanner joignable" "Verifier le cable / l'IP du scanner" }
$ini = & $py -c "from filming import config; print(config.charger().bmvie_identifiants or '')"
Res ($ini -and (Test-Path $ini)) "Identifiants BMVie" "Relancer installation\configurer.ps1"
Res ([bool](Get-NetFirewallRule -DisplayName "Vitalife filming*" -ErrorAction SilentlyContinue)) "Pare-feu (ports DICOM pour le scanner)" "Executer scripts\pare_feu.ps1 en administrateur"
foreach ($p in @($pDicom, $pImp, $pWeb)) {
    Res ([bool](Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue)) "Service a l'ecoute sur le port $p" "Redemarrer le PC ou lancer les taches « Vitalife Filming »"
}
$ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1)
$dhcp = (Get-NetIPInterface -InterfaceAlias $ip.InterfaceAlias -AddressFamily IPv4).Dhcp
Write-Host ""
Write-Host "IP de ce PC : $(($ip.IPv4Address | Select-Object -First 1).IPAddress)  (DHCP : $dhcp - si Enabled, faire une reservation dans la box)"
if ($ko) { Write-Host "$ko point(s) a corriger." -ForegroundColor Red } else { Write-Host "Tout est pret." -ForegroundColor Green }
