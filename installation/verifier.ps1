# Verification du poste (voir outils\verifier.py). Ne modifie rien.
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME, Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONUTF8 = "1"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$py = "$racine\python\python.exe"
if (Test-Path "$racine\.venv\Scripts\python.exe") { $py = "$racine\.venv\Scripts\python.exe" }
& $py "$racine\outils\verifier.py" --rapport "$racine\runtime\VERIFICATION.txt"
