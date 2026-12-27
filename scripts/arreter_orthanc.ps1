# Arrete l'instance Orthanc VITAFILM de ce dossier (et seulement elle, jamais un autre Orthanc).
$racine = Split-Path -Parent $PSScriptRoot
$conf = Join-Path $racine "runtime\orthanc\orthanc.json"
$trouves = @(Get-CimInstance Win32_Process -Filter "Name='Orthanc.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($conf) })
foreach ($p in $trouves) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Orthanc VITAFILM arrete (processus $($p.ProcessId))."
}
if (-not $trouves.Count) { Write-Host "Orthanc VITAFILM n'etait pas demarre." }
Remove-Item (Join-Path $racine "runtime\orthanc.pid") -ErrorAction SilentlyContinue
