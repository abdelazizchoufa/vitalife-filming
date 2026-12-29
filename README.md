# Filming CT - CDM Vitalife

Application locale : reçoit les examens du scanner, prépare les planches et le livret A3.
**Phases 1 (réception) et 2 (planches et PDF) terminées.** Suivantes : livret A3, MPR, production.

## Mettre à jour le PC manip (déjà installé)

1. Sur le PC manip : bouton vert **Code** > **Download ZIP**, puis clic droit > **Extraire tout**.
2. Double-cliquer sur **METTRE_A_JOUR.cmd** et accepter la demande de Windows.
3. Ensuite, le raccourci **Mettre à jour Filming** du bureau suffit.

La nouvelle version est d'abord essayée sur une copie ; les données et réglages sont gardés ; si elle ne
démarre pas, l'ancienne est remise. **Vérifier Filming** (ou `VERIFIER.cmd`) contrôle tout le poste.
Première installation : paquet complet sur clé USB (`INSTALLER.cmd`), ce dépôt ne contient ni Python ni Orthanc.
À chaque publication : changer `VERSION` dans `filming/__init__.py`.

## Schéma

Scanner CT → PC manip (Orthanc VITAFILM + application web) → Konica « LIVRET A3 »
PC radiologue → navigateur vers le PC manip (phase 3).

## Lancer (développement)

```powershell
.\scripts\lancer_orthanc.ps1    # réception DICOM, AET VITAFILM, port 11112
.\scripts\lancer_app.ps1        # interface : http://127.0.0.1:8090
.\scripts\arreter_orthanc.ps1   # arrête uniquement l'instance VITAFILM
```

Envoyer un examen synthétique (comme le scanner) :

```powershell
$env:PYTHONHOME=$null; .venv\Scripts\python.exe -m outils.envoi lombaire
.venv\Scripts\python.exe -m outils.envoi abdomen --couper 20
.venv\Scripts\python.exe -m outils.envoi cerebral --id 01 --nom "TEST^ALPHA"
```

Tests : `.venv\Scripts\python.exe -m pytest -q` (lance sa propre instance Orthanc de test sur 11113/8044).

## Points importants

- **Instance séparée.** Le PC a déjà un Orthanc « VITALIFE » (service, port 4242). Il n'est pas modifié :
  VITAFILM a sa configuration (`runtime/orthanc/orthanc.json`, générée depuis `config/filming.toml`),
  son dossier (`data/orthanc`) et ses ports (11112 DICOM, 8043 web local uniquement).
- **PYTHONHOME** pointe vers le Python de ZKBioTime pour tout le système. Les scripts le neutralisent
  pour eux seuls ; ne pas le modifier globalement.
- **Un examen = un StudyInstanceUID.** L'identité (nom, ID) est lue dans les images de l'examen,
  jamais dans le « patient » Orthanc, qui regroupe par PatientID.
- **Complétude.** Une série est « incomplète » si : nombre annoncé par le scanner (0020,1002) non atteint,
  numéros de coupe manquants, trou dans les positions, ou nettement moins de coupes que sa
  reconstruction jumelle (STND/BONE). Sans aucun de ces indices, l'état est « complet ? à comparer » :
  le manipulateur compare avec la console et confirme.
- **Renvoi** : une image déjà reçue (même SOPInstanceUID) est ignorée, sans doublon.
- **Disque** : alerte sous 20 Go ; sous 5 Go, refus des nouvelles images avec le code DICOM
  0xA700 (le scanner sait que l'image n'est pas stockée). Orthanc écrit sur le disque avant de répondre.
- **Pare-feu** : `scripts\pare_feu.ps1` (administrateur, phase 5) ouvre 11112 pour l'IP du scanner seulement.

## Planches (phase 2)

- Depuis la liste, ouvrir un examen puis « Préparer les planches ».
- Le type d'examen est **proposé** d'après les descriptions et le filtre de reconstruction
  (jamais BodyPartExamined), puis **confirmé** par le manipulateur.
- Modèles modifiables dans `config/modeles.toml` (fenêtres, nombre d'images, grilles) :
  **à faire valider par le radiologue**.
- Grilles 3×4, 4×5, 4×6, 5×6 ou personnalisée ; chaque série commence sur une nouvelle page.
- Sélection : nombre d'images réparties, une sur N, plage, toutes ; puis retrait, insertion,
  remplacement par la coupe voisine, glisser-déposer.
- Fenêtre, zoom, déplacement, retournement par image, par page ou par série.
- Repères D/G, A/P, H/B calculés depuis ImageOrientationPatient (recalculés au retournement),
  échelle en cm depuis PixelSpacing, proportions physiques respectées.
- PDF : « APERÇU - NON VALIDÉ » en filigrane tant que les planches ne sont pas validées ;
  toute modification annule la validation. Le serveur refuse une planche contenant une
  image d'un autre examen.

## Correction du compte rendu par IA

Bouton **Corriger avec l'IA** sur l'écran du compte rendu : Claude (API Anthropic) propose des corrections
d'orthographe, de grammaire et de ponctuation ; le médecin voit les changements surlignés et coche ce qu'il accepte.

- Le même bouton signale les **phrases qui ne vont pas ensemble** (`filming/coherence.py`) : côté, étage ou mesure différents
  entre résultats et conclusion, conclusion non décrite, reste d'un autre compte rendu… L'IA cite la phrase, elle ne
  propose jamais de version : le médecin décide. Une phrase citée qui n'existe pas dans le texte est jetée.
  Organe homme / femme et nom du scanner (`[scanner] nom`) sont vérifiés sur le PC, sans IA.
- Seul le texte médical est envoyé (titre de l'examen, indication, technique, résultats, conclusion). Le nom du patient et des médecins,
  les numéros, les dates et les téléphones écrits dans ce texte sont remplacés par des repères avant l'envoi
  (`filming/anonyme.py`). Limite : un nom mal orthographié et sans « M. / Mme » n'est pas reconnu. Il faut Internet.
- Une proposition qui changerait un chiffre, un côté, une négation, un terme en son contraire, ou qui remplacerait
  un mot par un autre est écartée automatiquement.
- Modèle : `[ia] modele` dans `config/filming.toml` (Haiku 5.5 par défaut).
- Activer : créer une clé API sur console.anthropic.com (paiement à l'usage), puis l'ajouter à
  `config/secret.toml` du PC manip (jamais dans le dépôt) :

  ```toml
  [anthropic]
  cle_api = "sk-ant-..."
  ```

  Redémarrer Filming. Sans clé, le bouton n'apparaît pas et tout le reste fonctionne.
- Le module `anthropic` est installé par **Mettre à jour Filming** (Internet nécessaire).

## À relever (config/filming.toml)

`scanner.aet`, `scanner.ip`, `pc_manip.ip`, `pc_manip.disque_libre_go`.
Une fois l'AET du scanner renseigné, seul le scanner peut envoyer des images.
