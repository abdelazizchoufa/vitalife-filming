# Lance l'application web de filming (http://127.0.0.1:8090 par defaut).
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Set-Location $racine
$py = $(if (Test-Path "$racine\.venv\Scripts\python.exe") { "$racine\.venv\Scripts\python.exe" } else { "$racine\python\python.exe" })
$hote = & $py -c "from filming import config; print(config.charger().hote)"
$port = & $py -c "from filming import config; print(config.charger().port_web)"
& $py -m uvicorn filming.main:creer_app --factory --host $hote --port $port
