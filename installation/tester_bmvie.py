"""Teste la connexion BMVie avec le fichier d'identifiants de la configuration (lecture seule)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from filming import config  # noqa: E402
from filming.ris import Ris  # noqa: E402

try:
    c = config.charger()
    r = Ris(c.bmvie_identifiants, c.bmvie_mots)
    r._connecter()
    print(f"OK : connexion BMVie reussie ({r.http.base_url}).")
except Exception as exc:
    code = getattr(getattr(exc, "response", None), "status_code", None)
    if code in (400, 401, 403):
        print(f"BMVie refuse l'utilisateur ou le mot de passe (code {code}).")
    elif code == 404:
        print("Adresse BMVie incorrecte (code 404) : mettre http://192.168.1.222 sans /api.")
    else:
        print(f"BMVie injoignable ({type(exc).__name__}) : verifier le reseau et l'adresse.")
