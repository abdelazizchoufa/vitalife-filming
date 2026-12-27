"""Change une valeur de config/filming.toml sans toucher aux commentaires.
python regler_config.py section cle valeur   (valeur ecrite entre guillemets)"""
import re
import sys
from pathlib import Path

fichier = Path(__file__).resolve().parent.parent / "config" / "filming.toml"
section, cle, valeur = sys.argv[1:4]
lignes = fichier.read_text(encoding="utf-8-sig").splitlines()
dans, fait = False, False
for i, l in enumerate(lignes):
    m = re.match(r"^\s*\[(.+?)\]", l)
    if m:
        if dans and not fait:
            lignes.insert(i, f'{cle} = "{valeur}"'); fait = True
            break
        dans = m.group(1).strip() == section
        continue
    if dans and re.match(rf"^\s*{re.escape(cle)}\s*=", l):
        com = re.search(r"\s+#.*$", l.split("=", 1)[1])
        lignes[i] = f'{cle} = "{valeur}"' + (com.group(0) if com else ""); fait = True
        break
if not fait:
    if not dans:
        lignes += ["", f"[{section}]"]
    lignes.append(f'{cle} = "{valeur}"')
fichier.write_text("\n".join(lignes) + "\n", encoding="utf-8")
print(f"{section}.{cle} = {valeur}")
