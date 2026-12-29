// Rattacher a la main : des films a un dossier, ou un examen recu a sa demande BMVie.
"use strict";

const RATT = { films: [], examen: null, nom: "", naissance: "", confirmer: null, extra: [], ouvert: false };

function memesLettres(nom) {
  return sansAccents(nom).replace(/[^a-z]+/g, " ").trim().split(/\s+/).sort().join(" ");
}

function ressemblance(a, b) {
  // 0 a 1 : part de paires de lettres communes (l'ordre nom/prenom ne compte pas).
  const paires = (t) => { const s = memesLettres(t); const r = []; for (let i = 0; i < s.length - 1; i++) r.push(s.slice(i, i + 2)); return r; };
  const x = paires(a), y = paires(b);
  if (!x.length || !y.length) return 0;
  const reste = y.slice();
  let n = 0;
  for (const p of x) { const i = reste.indexOf(p); if (i >= 0) { n++; reste.splice(i, 1); } }
  return (2 * n) / (x.length + y.length);
}

function creerFenetreRattacher() {
  if ($("rattacher")) return;
  const d = document.createElement("dialog");
  d.id = "rattacher";
  d.className = "rattacher";
  d.innerHTML = `<div class="ra-tete"><h2 id="ra-titre"></h2><button type="button" class="discret" id="ra-fermer" aria-label="Fermer">${ic("fermer")}Fermer</button></div>
    <p id="ra-sujet" class="secondaire"></p>
    <div class="ra-outils">
      <input id="ra-recherche" type="search" autofocus spellcheck="false" placeholder="Rechercher un nom ou un numéro" aria-label="Rechercher un dossier">
      <label>Patient d'un autre jour <input id="ra-jour" type="date"></label>
      <button type="button" id="ra-bmvie">Chercher dans BMVie</button>
    </div>
    <p id="ra-message" class="ra-message" role="status" hidden></p>
    <div id="ra-liste" class="ra-liste"></div>
    <div class="ra-pied"><button type="button" class="lien" id="ra-detacher">Retirer de son dossier actuel</button></div>`;
  document.body.append(d);
  $("ra-fermer").onclick = () => d.close();
  $("ra-recherche").addEventListener("input", listerDossiers);
  $("ra-bmvie").onclick = chercherJourBmvie;
  $("ra-detacher").onclick = () => envoyerRattachement(null);
  $("ra-liste").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-vers]");
    if (!b) return;
    if (b.dataset.different && RATT.confirmer !== b.dataset.vers) {
      RATT.confirmer = b.dataset.vers;  // nom different : il faut cliquer une deuxieme fois
      listerDossiers();
      return;
    }
    envoyerRattachement(b.dataset.vers);
  });
}

function messageRattacher(t, erreur) {
  const m = $("ra-message");
  m.hidden = !t;
  m.textContent = t || "";
  m.classList.toggle("erreur", !!erreur);
}

function dossiersPossibles() {
  const l = [];
  const toutes = new Map([...demandes, ...RATT.extra].map((q) => [q.id, q]));
  if (!RATT.examen) {
    for (const e of examens) {
      l.push({ vers: e.study_uid, nom: e.patient_nom, naissance: e.naissance, date: e.premiere_image,
        libelle: e.type_examen || e.description || "Examen", recu: true,
        contenu: `${e.nb_images} images${e.nb_ajouts ? ` · ${e.nb_ajouts} Myrian` : ""}` });
      if (e.ris_id) toutes.delete(e.ris_id);  // deja represente par son examen
    }
  }
  for (const q of toutes.values()) {
    const e = examens.find((x) => x.ris_id === q.id);
    l.push({ vers: RATT.examen ? q.id : "ris:" + q.id, nom: q.nom, naissance: q.naissance, date: q.date, libelle: q.libelle,
      numero: q.numero, recu: false, contenu: e ? (e.study_uid === RATT.examen ? "Déjà relié à cet examen" : "Un autre examen y est déjà relié") : "" });
  }
  const q = sansAccents($("ra-recherche").value.trim());
  for (const x of l) x.note = ressemblance(RATT.nom, x.nom) + (RATT.naissance && RATT.naissance === x.naissance ? 0.5 : 0);
  return l.filter((x) => !q || sansAccents(`${x.nom} ${x.libelle} ${x.numero || ""} ${dateDicom(x.naissance)}`).includes(q))
    .sort((a, b) => (Math.round(b.note * 5) - Math.round(a.note * 5)) || String(b.date).localeCompare(String(a.date)));
}

function listerDossiers() {
  const l = dossiersPossibles();
  $("ra-liste").innerHTML = l.length ? l.slice(0, 60).map((x) => {
    const different = RATT.nom && ressemblance(RATT.nom, x.nom) < 0.75;
    const attente = RATT.confirmer === x.vers;
    return `<div class="ra-ligne ${x.note >= 0.9 ? "ra-proche" : ""}">
      <div><strong>${texte(x.nom || "Sans nom")}</strong> ${x.naissance ? `<span class="secondaire">né(e) le ${dateDicom(x.naissance)}</span>` : ""}
        <div class="secondaire">${texte(x.libelle || "")} · ${heureIso(x.date)}${x.numero ? " · N° " + texte(x.numero) : ""}${x.contenu ? " · " + texte(x.contenu) : ""}</div></div>
      <span class="etat ${x.recu ? "complet" : "info"}">${x.recu ? ic("coche") + "Examen reçu" : "Demande BMVie"}</span>
      <button type="button" class="${attente ? "ra-attention" : x.note >= 0.9 ? "principal" : ""}" data-vers="${texte(x.vers)}" ${different ? 'data-different="1"' : ""}>${attente ? "Nom différent : cliquer encore pour confirmer" : "Choisir"}</button>
    </div>`;
  }).join("") : `<p class="vide">Aucun dossier. Choisissez le jour de l'examen puis « Chercher dans BMVie ».</p>`;
}

async function appelerRattacher(url, corps) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : `Erreur ${r.status}`);
  return j;
}

async function chercherJourBmvie() {
  const jour = $("ra-jour").value;
  if (!jour) { messageRattacher("Choisissez d'abord un jour.", true); return; }
  messageRattacher("Recherche dans BMVie…");
  try {
    const l = await appelerRattacher("/api/demandes/chercher", { jour });
    RATT.extra = RATT.extra.concat(l);
    messageRattacher(l.length ? `${pl(l.length, "scanner trouvé", "scanners trouvés")} ce jour-là, ${l.length > 1 ? "ajoutés" : "ajouté"} à la liste.` : "Aucun scanner enregistré dans BMVie ce jour-là.");
    listerDossiers();
  } catch (e) { messageRattacher(e.message, true); }
}

async function envoyerRattachement(vers) {
  const utilisateur = localStorage.getItem("filming.utilisateur") || "manipulateur";
  messageRattacher("Enregistrement…");
  try {
    if (RATT.examen) {
      const r = await appelerRattacher(`/api/examens/${encodeURIComponent(RATT.examen)}/demande`, { ris_id: vers, utilisateur });
      $("rattacher").close();
      toastLivret((vers ? "Examen relié à son dossier BMVie." : "Examen détaché.")
        + (r.films_rattaches ? ` ${pl(r.films_rattaches, "film rangé", "films rangés")} avec lui.` : "")
        + (r.compte_rendu_garde ? " Attention : le compte rendu déjà écrit a été gardé, vérifiez-le." : ""), r.compte_rendu_garde);
    } else {
      const r = await appelerRattacher("/api/films/rattacher", { films: RATT.films, vers, utilisateur });
      $("rattacher").close();
      toastLivret(vers ? `${pl(r.films, "film rangé", "films rangés")}.` : `${pl(r.films, "film retiré", "films retirés")} : voir l'onglet « À classer ».`);
    }
    signatureFilms = "";
    await charger();
  } catch (e) { messageRattacher(e.message || "L'application ne répond pas.", true); }
}

function ouvrirRattacher({ films: ids = [], examen = null }) {
  creerFenetreRattacher();
  const e = examen ? examens.find((x) => x.study_uid === examen) : null;
  const fs = ids.map((i) => films.find((f) => f.id === i)).filter(Boolean);
  const f = fs.find((x) => x.nom_lu) || {};
  Object.assign(RATT, { films: ids, examen, confirmer: null, extra: [],
    nom: e ? e.patient_nom || "" : f.nom_lu || "", naissance: e ? e.naissance || "" : f.naissance_lu || "" });
  $("ra-titre").textContent = e ? "Quelle est la demande BMVie de cet examen ?" : `Dans quel dossier ranger ${ids.length > 1 ? `ces ${ids.length} films` : "ce film"} ?`;
  $("ra-sujet").textContent = (e ? "Nom sur l'examen : " : "Nom lu sur le film : ") + (RATT.nom || "aucun")
    + (RATT.naissance ? ` · né(e) le ${dateDicom(RATT.naissance)}` : " · date de naissance absente");
  $("ra-recherche").value = "";
  $("ra-jour").value = "";
  $("ra-detacher").hidden = e ? !e.ris_id : !fs.some((x) => x.study_uid || x.ris_id);
  messageRattacher("");
  listerDossiers();
  $("rattacher").showModal();
}

// Boutons : data-relier-examen="UID" ou data-rattacher-films="id1,id2"
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-relier-examen],[data-rattacher-films]");
  if (!b) return;
  ev.preventDefault();
  if (b.dataset.relierExamen) ouvrirRattacher({ examen: b.dataset.relierExamen });
  else ouvrirRattacher({ films: b.dataset.rattacherFilms.split(",") });
});
