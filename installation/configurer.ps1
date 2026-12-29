# Assistant de configuration du PC manip (reseau, scanner, BMVie, imprimante, pare-feu).
# Relancable a tout moment : INSTALLER.cmd -> ou clic droit "Executer avec PowerShell" en administrateur.
param([switch]$SansImprimante)
$ErrorActionPreference = "Stop"
$racine = Split-Path -Parent $PSScriptRoot
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
$py = "$racine\python\python.exe"
if (Test-Path "$racine\.venv\Scripts\python.exe") { $py = "$racine\.venv\Scripts\python.exe" }
Set-Location $racine

function Lire-Config($expr) { & $py -c "from filming import config; c=config.charger(); print($expr)" }
function Regler($section, $cle, $valeur) { & $py "$PSScriptRoot\regler_config.py" $section $cle $valeur | Out-Host }
function Demander($question, $defaut) {
    $r = Read-Host "$question [$defaut]"
    if ([string]::IsNullOrWhiteSpace($r)) { return $defaut } else { return $r.Trim() }
}
function Tester($ip, $nom) {
    if (Test-Connection -ComputerName $ip -Count 2 -Quiet) { Write-Host "   OK : $nom ($ip) repond." -ForegroundColor Green; return $true }
    Write-Host "   ATTENTION : $nom ($ip) ne repond pas au ping (eteint, ou ping bloque)." -ForegroundColor Yellow; return $false
}
function Titre($t) { Write-Host ""; Write-Host "=== $t ===" -ForegroundColor Cyan }

# ---------------------------------------------------------------- 1. IP de ce PC
Titre "1. Adresse IP de ce PC"
$net = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1
if (-not $net) { throw "Aucune carte reseau connectee avec une passerelle. Branchez le PC au reseau du centre." }
$carte = $net.InterfaceAlias
$ipAct = ($net.IPv4Address | Select-Object -First 1).IPAddress
$prefixe = ($net.IPv4Address | Select-Object -First 1).PrefixLength
$passerelle = $net.IPv4DefaultGateway.NextHop
$dns = @($net.DNSServer | Where-Object { $_.AddressFamily -eq 2 } | ForEach-Object { $_.ServerAddresses })
$dhcp = (Get-NetIPInterface -InterfaceAlias $carte -AddressFamily IPv4).Dhcp
Write-Host "Carte : $carte   IP : $ipAct/$prefixe   Passerelle : $passerelle   DNS : $($dns -join ', ')   DHCP : $dhcp"
Write-Host "Le scanner envoie les images a CETTE adresse : elle ne doit jamais changer."
$ipPc = $ipAct
if ($dhcp -eq "Enabled") {
    Write-Host "L'adresse est donnee automatiquement (DHCP) : elle peut changer apres un redemarrage." -ForegroundColor Yellow
    Write-Host "Deux solutions : (a) reservation DHCP dans la box/routeur pour ce PC (recommande),"
    Write-Host "                 (b) fixer l'adresse ici dans Windows."
    if ((Demander "Fixer l'adresse IP dans Windows maintenant ? (O/N)" "N") -match "^[oOyY]") {
        $ipPc = Demander "Adresse IP fixe a donner a ce PC (choisissez-en une libre, hors plage DHCP)" $ipAct
        if ($ipPc -ne $ipAct -and (Test-Connection -ComputerName $ipPc -Count 2 -Quiet)) {
            throw "L'adresse $ipPc est deja utilisee par un autre appareil. Choisissez-en une autre."
        }
        Set-NetIPInterface -InterfaceAlias $carte -Dhcp Disabled
        Get-NetIPAddress -InterfaceAlias $carte -AddressFamily IPv4 -ErrorAction SilentlyContinue | Remove-NetIPAddress -Confirm:$false
        Get-NetRoute -InterfaceAlias $carte -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue | Remove-NetRoute -Confirm:$false
        New-NetIPAddress -InterfaceAlias $carte -IPAddress $ipPc -PrefixLength $prefixe -DefaultGateway $passerelle | Out-Null
        if ($dns.Count) { Set-DnsClientServerAddress -InterfaceAlias $carte -ServerAddresses $dns }
        Write-Host "   IP fixee : $ipPc (passerelle $passerelle)." -ForegroundColor Green
    }
}
Regler "pc_manip" "ip" $ipPc

# ---------------------------------------------------------------- 2. Scanner
Titre "2. Scanner (CT)"
$ipScanner = Demander "Adresse IP du scanner" (Lire-Config "c.scanner_ip or '192.168.1.213'")
Regler "scanner" "ip" $ipScanner
Tester $ipScanner "scanner" | Out-Null

# ---------------------------------------------------------------- 2 bis. Myrian
Titre "2 bis. Myrian (images ciblees du radiologue)"
Write-Host "Myrian envoie ses images vers VITAFILM, port 11112. Laissez vide si Myrian n'est pas utilise."
$ipMyrian = Demander "Adresse IP du serveur / PC Myrian" (Lire-Config "c.myrian_ip or ''")
if ($ipMyrian) {
    Regler "myrian" "ip" $ipMyrian
    Tester $ipMyrian "Myrian" | Out-Null
}

# ---------------------------------------------------------------- 3. BMVie
Titre "3. BMVie (lecture seule)"
$ini = "$racine\config\bmvie.ini"
$refaire = $true
if (Test-Path $ini) { $refaire = (Demander "Identifiants BMVie deja enregistres. Les remplacer ? (O/N)" "N") -match "^[oOyY]" }
if ($refaire) {
    $url = Demander "Adresse du serveur BMVie (sans /api)" "http://192.168.1.222"
    if ($url -notmatch "://") { $url = "http://$url" }
    $url = $url.TrimEnd("/")
    if ($url -match "/api$") { $url = $url.Substring(0, $url.Length - 4) }
    $util = Read-Host "Nom d'utilisateur BMVie (un compte en lecture suffit)"
    $sec = Read-Host "Mot de passe BMVie" -AsSecureString
    $mdp = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    Set-Content -Path $ini -Encoding UTF8 -Value @("BMVIE_URL=$url", "BMVIE_UTILISATEUR=$util", "BMVIE_MOT_DE_PASSE=$mdp")
    $mdp = $null
    # fichier lisible seulement par les administrateurs et l'utilisateur courant
    # (celui de la session, qui fait tourner le programme, meme si un autre compte a donne les droits admin)
    $session = (Get-CimInstance Win32_ComputerSystem).UserName
    if (-not $session) { $session = "$env:USERDOMAIN\$env:USERNAME" }
    icacls $ini /inheritance:r /grant:r "*S-1-5-32-544:F" "${session}:F" | Out-Null
    if ($LASTEXITCODE) { Write-Host "   ATTENTION : droits du fichier bmvie.ini non regles." -ForegroundColor Yellow }
}
Regler "bmvie" "fichier_identifiants" "config/bmvie.ini"
# Vrai test : connexion a BMVie avec ces identifiants (lecture seule, le mot de passe n'est jamais affiche)
$ErrorActionPreference = "Continue"   # un avertissement de Python ne doit pas arreter l'installation
$test = & $py "$PSScriptRoot\tester_bmvie.py" 2>$null | Select-Object -Last 1
$ErrorActionPreference = "Stop"
if ($test -like "OK*") { Write-Host "   $test" -ForegroundColor Green }
else {
    Write-Host "   ECHEC : $test" -ForegroundColor Red
    Write-Host "   Relancez installation\configurer.ps1 et ressaisissez l'utilisateur et le mot de passe BMVie."
}

# ---------------------------------------------------------------- 4. Imprimante
if (-not $SansImprimante) {
    Titre "4. Imprimante A3 (Konica bizhub C251i)"
    $file = Lire-Config "c.imprimante"
    $ipImp = Demander "Adresse IP de la Konica" "192.168.1.240"
    Tester $ipImp "imprimante" | Out-Null
    Regler "imprimante" "ip" $ipImp
    $pilote = "KONICA MINOLTA Universal PCL"
    if (-not (Get-PrinterDriver -Name $pilote -ErrorAction SilentlyContinue)) {
        $inf = Get-ChildItem "$(Split-Path -Parent $racine)\pilote_konica" -Filter *.inf -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $inf) { $inf = Get-ChildItem "$racine\pilote_konica" -Filter *.inf -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 }
        if (-not $inf) { throw "Pilote Konica introuvable (dossier pilote_konica)." }
        pnputil /add-driver "$($inf.FullName)" /install | Out-Null
        Add-PrinterDriver -Name $pilote
        Write-Host "   Pilote installe." -ForegroundColor Green
    }
    $port = "IP_$ipImp"
    if (-not (Get-PrinterPort -Name $port -ErrorAction SilentlyContinue)) { Add-PrinterPort -Name $port -PrinterHostAddress $ipImp }
    if (Get-Printer -Name $file -ErrorAction SilentlyContinue) {
        Set-Printer -Name $file -PortName $port -DriverName $pilote
    } else {
        Add-Printer -Name $file -DriverName $pilote -PortName $port
    }
    Set-PrintConfiguration -PrinterName $file -PaperSize A3 -DuplexingMode TwoSidedShortEdge -ErrorAction SilentlyContinue
    Write-Host "   File d'impression « $file » prete (A3, recto-verso bord court)." -ForegroundColor Green
}

# ---------------------------------------------------------------- 5. Pare-feu
Titre "5. Pare-feu"
& "$racine\scripts\pare_feu.ps1"

Titre "Configuration terminee"
Write-Host "A regler sur le SCANNER (voir LISEZ-MOI.txt) :"
Write-Host "   Destination DICOM : AET $(Lire-Config 'c.aet')   IP $ipPc   port $(Lire-Config 'c.port_dicom')"
Write-Host "   Imprimante DICOM  : AET $(Lire-Config 'c.aet')   IP $ipPc   port $(Lire-Config 'c.port_impression')"
