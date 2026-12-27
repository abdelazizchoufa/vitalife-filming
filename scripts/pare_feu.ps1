# Regles de pare-feu du PC manip (a executer en administrateur).
# Ouvre les ports DICOM (reception 11112 + impression virtuelle 11120) UNIQUEMENT pour l'IP du scanner,
# et la reception 11112 pour le poste Myrian s'il est renseigne (myrian.ip).
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Set-Location $racine   # sinon Python ne trouve pas le programme
$py = $(if (Test-Path "$racine\.venv\Scripts\python.exe") { "$racine\.venv\Scripts\python.exe" } else { "$racine\python\python.exe" })
$ip = & $py -c "from filming import config; print(config.charger().scanner_ip or '')"
$ports = & $py -c "from filming import config; c=config.charger(); print(c.port_dicom, c.port_impression)"
if (-not $ip) { throw "IP du scanner non renseignee (scanner.ip dans config/filming.toml)." }
Get-NetFirewallRule -DisplayName "Vitalife filming*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "Vitalife filming - DICOM depuis le scanner" `
    -Direction Inbound -Protocol TCP -LocalPort ($ports -split ' ') -RemoteAddress $ip -Action Allow -Profile Any | Out-Null
Write-Host "Pare-feu : ports $ports ouverts pour $ip uniquement."
$ipMyrian = & $py -c "from filming import config; print(config.charger().myrian_ip or '')"
if ($ipMyrian) {
    $recep = ($ports -split ' ')[0]
    New-NetFirewallRule -DisplayName "Vitalife filming - images Myrian" `
        -Direction Inbound -Protocol TCP -LocalPort $recep -RemoteAddress $ipMyrian -Action Allow -Profile Any | Out-Null
    Write-Host "Pare-feu : port $recep ouvert pour Myrian ($ipMyrian) uniquement."
} else {
    Write-Host "Myrian : adresse non renseignee (myrian.ip), ses images seront refusees." -ForegroundColor Yellow
}
