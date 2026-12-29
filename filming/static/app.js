"use strict";

const $ = (id) => document.getElementById(id);
let examens = [];
let choisi = null;
let vue = localStorage.getItem("filming.vue") || "jour";
let filtreJour = "tout";
let jourChoisi = null;  // null = aujourd'hui, meme si la page reste ouverte la nuit
let patientChoisi = null;

function texte(v) {
  return surete(v);
}

function dateDicom(d, h) {
  if (!d || d.length !== 8) return "";
  let s = `${d.slice(6, 8)}/${d.slice(4, 6)}/${d.slice(0, 4)}`;
  if (h && h.length >= 4) s += ` ${h.slice(0, 2)}:${h.slice(2, 4)}`;
  return s;
}

function heureIso(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const h = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return "Aujourd'hui " + h;
  if (d.toDateString() === new Date(Date.now() - 86400000).toDateString()) return "Hier " + h;
  return d.toLocaleDateString("fr-FR") + " " + h;
}

function age(n) {
  if (!n || n.length !== 8) return "";
  const j = new Date(), a = j.getFullYear() - +n.slice(0, 4) - ((j.getMonth() + 1) * 100 + j.getDate() < +n.slice(4) ? 1 : 0);
  return a >= 0 && a < 130 ? pl(a, "an") : "";
}

const pastilleEtat = (classe, icone, mot) => `<span class="etat ${classe}">${ic(icone)}${mot}</span>`;

function badge(e) {
  if (e.reception === "en_cours") return pastilleEtat("en_cours", "attente", "Arrive…");
  if (e.completude === "incomplet") return pastilleEtat("incomplet", "alerte", "Incomplet");
  if (e.completude === "a_verifier") return pastilleEtat("a_verifier", "alerte", "À vérifier");
  if (e.certain || e.confirme_par) return pastilleEtat("complet", "coche", "Complet");
  return pastilleEtat("presume", "faire", "À comparer");
}

function seriesUtiles(e) {
  return (e.series || []).filter((s) => s.etat !== "scout");
}

const lienCR = (uid) => `/static/compte_rendu.html?uid=${encodeURIComponent(uid)}`;
const boutonImprimer = (uid, mot, classe) => `<button class="${classe || ""}" data-imprimer-livret="${texte(uid)}">${ic("imprimer")}${mot || "Imprimer le livret"}</button>`;

function ligne(e) {
  const series = seriesUtiles(e).map((s) => texte(s.description || "Série")).join(", ");
  const alerte = e.alertes.filter((a) => a.startsWith("ID")).map((a) => `<span class="alerte-id">${ic("alerte")}${texte(a)}</span>`).join("");
  return `<tr tabindex="0" data-uid="${texte(e.study_uid)}" class="${e.study_uid === choisi ? "choisi" : ""}">
    <td><span class="nom">${texte(e.patient_nom) || "Sans nom"}</span><div class="secondaire">${[e.patient_id ? "ID " + texte(e.patient_id) : "", texte(e.sexe || ""), texte(e.age || "")].filter(Boolean).join(" · ")}</div>${alerte}</td>
    <td>${texte(e.type_examen || e.description) || "<span class='secondaire'>Sans description</span>"}<div class="secondaire">${series}</div></td>
    <td class="masquable">${heureIso(e.premiere_image)}</td>
    <td class="num">${e.nb_images}</td>
    <td class="num">${filmsDe(e.study_uid).length || "—"}</td>
    <td>${badge(e)}</td>
  </tr>`;
}

function detail(e) {
  const series = (e.series || []).map((s) => {
    const etat = s.etat === "scout" ? `<span class="secondaire">repérage</span>`
      : s.etat === "incomplet" ? pastilleEtat("incomplet", "alerte", "Incomplète")
      : s.certain ? pastilleEtat("complet", "coche", "Complète") : pastilleEtat("presume", "coche", "Sans trou");
    const nb = s.attendu ? `${s.nb_images} / ${s.attendu}` : `${s.nb_images}`;
    const motifs = s.motifs.length ? `<ul>${s.motifs.map((m) => `<li>${texte(m)}</li>`).join("")}</ul>` : "";
    return `<div class="serie"><div class="tete"><span>${texte(s.numero ?? "")} · ${texte(s.description || "Série")}
      <span class="secondaire">${s.epaisseur ? s.epaisseur + " mm" : ""} ${texte(s.filtre || "")}</span></span>
      <span>${nb} ${etat}</span></div>${motifs}</div>`;
  }).join("");

  let consigne = "";
  if (e.reception === "en_cours") {
    consigne = `<div class="consigne">Les images arrivent : ${e.nb_images} reçues.</div>`;
  } else if (e.completude === "incomplet") {
    consigne = `<div class="consigne rouge">Examen incomplet. Renvoyez-le depuis le scanner : les images déjà reçues ne seront pas dupliquées.</div>`;
  } else if (!e.certain && !e.confirme_par) {
    consigne = `<div class="consigne">Le scanner n'indique pas le nombre d'images attendu. Comparez avec le nombre affiché sur la console, puis confirmez.
      <button class="principal" data-confirmer="${texte(e.study_uid)}">Même nombre qu'au scanner : confirmer</button></div>`;
  } else if (e.confirme_par) {
    consigne = `<p class="secondaire">Nombre d'images confirmé par ${texte(e.confirme_par)}.</p>`;
  }

  const planches = e.reception === "terminee" ? actionsExamen(e) : "";

  const alertes = e.alertes.length ? `<div class="consigne rouge">${e.alertes.map((a) => `<span>${ic("alerte")} ${texte(a)}</span>`).join("")}
    <strong>Vérifiez l'identité du patient avant toute impression.</strong></div>` : "";

  const fs = filmsDe(e.study_uid);
  return `<div><h2>${texte(e.patient_nom) || "Sans nom"}</h2>
      <div class="secondaire">${texte(e.type_examen || e.description || "Sans description")}</div></div>
    ${alertes}
    ${planches}
    ${consigne}
    <dl>
      <dt>ID patient</dt><dd>${texte(e.patient_id) || "—"}</dd>
      <dt>NIP / NIV</dt><dd>${texte(e.nip || "—")} / ${texte(e.niv || "—")}</dd>
      <dt>Naissance</dt><dd>${dateDicom(e.naissance) || "—"}${age(e.naissance) ? ` (${age(e.naissance)})` : ""}</dd>
      <dt>Sexe</dt><dd>${{ M: "Homme", F: "Femme" }[e.sexe] || texte(e.sexe || "—")}</dd>
      <dt>Examen du</dt><dd>${dateDicom(e.date_examen, e.heure_examen) || "—"}</dd>
      <dt>Images</dt><dd>${e.nb_images}${e.nb_ajouts ? ` + ${e.nb_ajouts} de Myrian` : ""}</dd>
      <dt>BMVie</dt><dd>${lienBmvie(e)}</dd>
    </dl>
    <div><h3>Films du scanner (${fs.length})</h3>
    ${fs.length ? `<div class="films-examen">${fs.map((f) => vignette(f)).join("")}</div>` : `<p class="secondaire">Aucun film pour l'instant.</p>`}</div>
    <div><h3>Séries</h3>${series}</div>`;
}

// Une seule action principale : ouvrir le compte rendu et le livret.
function actionsExamen(e, details) {
  const pret = filmsDe(e.study_uid).length || e.nb_ajouts;
  return `<div class="actions-examen"><a class="bouton principal" href="${lienCR(e.study_uid)}">Compte rendu et livret</a>
    ${pret ? boutonImprimer(e.study_uid) : ""}
    <a class="bouton discret" href="/static/planches.html?uid=${encodeURIComponent(e.study_uid)}">Préparer les planches</a>
    ${details ? `<button class="discret" data-ouvrir-examen="${texte(e.study_uid)}">Détail de l'examen</button>` : ""}</div>`;
}

function lienBmvie(e) {
  // Relie a sa demande BMVie ? Toujours corrigeable a la main.
  return e.ris_id
    ? `${texte(e.type_examen || "Relié")} <span class="secondaire">(${texte(e.ris_motif || "relié")})</span> <button class="lien" data-relier-examen="${texte(e.study_uid)}">Changer</button>`
    : `${pastilleEtat("a_verifier", "alerte", "Non relié")} <button class="petit" data-relier-examen="${texte(e.study_uid)}">Relier à une demande BMVie</button>`;
}

function boutonFilms(l, libelle, classe) {
  return l.length ? `<button class="${classe || "petit"}" data-rattacher-films="${l.map((f) => texte(f.id)).join(",")}">${libelle}</button>` : "";
}

function sansAccents(t) {
  return String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function examensVisibles() {
  const q = sansAccents($("recherche").value.trim());
  const periode = $("periode").value;
  const limite = periode === "jour" ? new Date(new Date().toDateString())
    : periode === "semaine" ? new Date(Date.now() - 7 * 86400000) : null;
  let l = examens.filter((e) => {
    if (limite && new Date(e.premiere_image) < limite) return false;
    if (!q) return true;
    return sansAccents(`${e.patient_nom} ${e.patient_id} ${e.nip || ""} ${e.niv || ""}`).includes(q);
  });
  if ($("tri").value === "nom") {
    l = l.slice().sort((a, b) => sansAccents(a.patient_nom).localeCompare(sansAccents(b.patient_nom))
      || String(b.premiere_image).localeCompare(String(a.premiere_image)));
  } else {
    l = l.slice().sort((a, b) => String(b.premiere_image).localeCompare(String(a.premiere_image)));
  }
  return l;
}

function filmsDe(uid) { return films.filter((f) => f.study_uid === uid); }

function vignette(f) {
  const u = encodeURIComponent(f.id);
  return `<div class="film"><a href="/api/films/${u}.png" target="_blank" title="Ouvrir le film en grand">
      <img src="/api/films/${u}/vignette.png" alt="Film reçu ${heureIso(f.recu_le)}" loading="lazy"></a>
      <span>${heureIso(f.recu_le)}</span>
      <span class="secondaire">${!f.study_uid ? "Rangé grâce au nom" : f.classement === "auto" ? "Rangé tout seul" : "Rangé par " + texte(f.rattache_par || "")}</span>
      ${boutonFilms([f], "Changer de dossier", "lien")}</div>`;
}

const VIDE_DETAIL = (mot) => `<p class="vide">Cliquez sur ${mot} pour voir son dossier ici.</p>`;

function afficher() {
  const visibles = examensVisibles();
  $("compte").textContent = pl(visibles.length, "examen") + (visibles.length !== examens.length ? ` sur ${examens.length}` : "");
  poser($("examens"), visibles.length ? visibles.map(ligne).join("")
    : `<tr><td colspan="6" class="vide">${examens.length ? "Aucun examen ne correspond à la recherche." : "Aucun examen reçu pour l'instant."}</td></tr>`);
  const e = examens.find((x) => x.study_uid === choisi);
  poser($("detail"), e ? detail(e) : VIDE_DETAIL("un examen"));
}

function clePatient(nom, naissance, id) {
  // Un patient = meme nom (ordre des mots indifferent) + meme date de naissance ; sinon l'ID.
  const n = sansAccents(nom).replace(/[^a-z]+/g, " ").trim().split(/\s+/).sort().join(" ");
  return naissance ? `${n}|${naissance}` : `${n}|id:${id || "?"}`;
}

function dossiers() {
  const d = new Map();
  const ajouter = (cle, nom, naissance, id) => {
    if (!d.has(cle)) d.set(cle, { cle, nom, naissance, ids: new Set(), examens: [], films: [], demandes: [], dernier: "" });
    const p = d.get(cle);
    if (id) p.ids.add(id);
    return p;
  };
  // Les demandes BMVie creent le dossier des l'enregistrement du patient.
  for (const q of demandes) {
    const p = ajouter(clePatient(q.nom, q.naissance, null), q.nom, q.naissance, null);
    p.demandes.push(q);
    if (String(q.date) > p.dernier) p.dernier = String(q.date).slice(0, 19);
  }
  const patientDeExamen = new Map();
  for (const e of examens) {
    const q = demandes.find((x) => x.id === e.ris_id);
    const p = q ? ajouter(clePatient(q.nom, q.naissance, null), q.nom, q.naissance, e.patient_id)
      : ajouter(clePatient(e.patient_nom, e.naissance, e.patient_id), e.patient_nom, e.naissance, e.patient_id);
    patientDeExamen.set(e.study_uid, p);
    p.examens.push(e);
    if (String(e.premiere_image) > p.dernier) p.dernier = String(e.premiere_image);
  }
  for (const f of films) {
    let p = f.study_uid ? patientDeExamen.get(f.study_uid) : null;
    if (!p && f.ris_id) {
      const q = demandes.find((x) => x.id === f.ris_id);
      if (q) p = ajouter(clePatient(q.nom, q.naissance, null), q.nom, q.naissance, null);
    }
    if (!p && !f.study_uid && f.nom_lu) p = ajouter(clePatient(f.nom_lu, f.naissance_lu, null), f.nom_lu, f.naissance_lu, null);
    if (!p) continue;
    p.films.push(f);
    if (String(f.recu_le) > p.dernier) p.dernier = String(f.recu_le);
  }
  return [...d.values()];
}

function patientsVisibles() {
  const q = sansAccents($("recherche").value.trim());
  const periode = $("periode").value;
  const limite = periode === "jour" ? new Date(new Date().toDateString())
    : periode === "semaine" ? new Date(Date.now() - 7 * 86400000) : null;
  let l = dossiers().filter((p) => (!limite || new Date(p.dernier) >= limite)
    && (!q || sansAccents(`${p.nom} ${[...p.ids].join(" ")}`).includes(q)));
  l.sort($("tri").value === "nom"
    ? (a, b) => sansAccents(a.nom).localeCompare(sansAccents(b.nom))
    : (a, b) => b.dernier.localeCompare(a.dernier));
  return l;
}

function afficherPatients() {
  const l = patientsVisibles();
  $("compte").textContent = pl(l.length, "patient");
  poser($("patients"), l.length ? l.map((p) => {
    const quoi = p.demandes.map((q) => q.libelle).join(", ") || p.examens.map((e) => e.type_examen || e.description).filter(Boolean).join(", ");
    const nf = p.films.length;
    return `<button type="button" class="patient ${p.cle === patientChoisi ? "choisi" : ""}" data-patient="${texte(p.cle)}" aria-pressed="${p.cle === patientChoisi}">
      <span><span class="nom">${texte(p.nom || "Sans nom")}</span></span>
      <span class="droite secondaire">${heureIso(p.dernier)}</span>
      <span>${texte(quoi || "Examen sans description")} <span class="secondaire">${p.naissance ? "· " + age(p.naissance) + ", né(e) le " + dateDicom(p.naissance) : p.ids.size ? "· ID " + texte([...p.ids].join(", ")) : ""}</span></span>
      <span class="droite">${nf ? etape("ok", pl(nf, "film")) : p.examens.length ? etape("ok", "Images reçues") : etape("attente", "En attente")}</span>
    </button>`;
  }).join("") : `<p class="vide">Aucun patient${examens.length || films.length ? " ne correspond à la recherche" : " pour l'instant"}.</p>`);
}

function dossierPatient(p) {
  const ex = p.examens.slice().sort((a, b) => String(b.premiere_image).localeCompare(String(a.premiere_image)));
  const libres = p.films.filter((f) => !f.study_uid);
  const infos = [p.naissance ? `Né(e) le ${dateDicom(p.naissance)}${age(p.naissance) ? ` (${age(p.naissance)})` : ""}` : "Date de naissance inconnue", p.ids.size ? "ID " + texte([...p.ids].join(", ")) : ""];
  return `<div><h2>${texte(p.nom || "Sans nom")}</h2><div class="secondaire">${infos.filter(Boolean).join(" · ")}</div></div>
    ${p.demandes.filter((q) => !p.examens.some((e) => e.ris_id === q.id)).map((q) => {
      const fs = p.films.filter((f) => f.ris_id === q.id && !f.study_uid);
      return `<div class="dossier-examen"><div class="tete"><div><h3>${texte(q.libelle)}</h3>
          <div class="secondaire">Enregistré ${heureIso(q.date)} · N° BMVie ${texte(q.patient_bmvie)}</div></div>
          ${fs.length ? pastilleEtat("complet", "coche", pl(fs.length, "film reçu", "films reçus")) : pastilleEtat("attente", "attente", "Films attendus")}</div>
        ${fs.length ? `<div class="actions-examen"><a class="bouton principal" href="${lienCR("ris:" + q.id)}">Compte rendu et livret</a> ${boutonImprimer("ris:" + q.id)}</div>`
          : `<p class="secondaire">Rien à faire : les films se rangeront ici dès que le scanner les enverra.</p>`}</div>`;
    }).join("")}
    ${ex.map((e) => {
      const fs = filmsDe(e.study_uid);
      return `<div class="dossier-examen">
        <div class="tete"><div><h3>${texte(e.type_examen || e.description || seriesUtiles(e).map((s) => s.description).join(", ") || "Examen")}</h3>
          <div class="secondaire">${dateDicom(e.date_examen, e.heure_examen) || heureIso(e.premiere_image)} · ${pl(e.nb_images, "image")}${e.nb_ajouts ? ` · ${e.nb_ajouts} de Myrian` : ""}${e.niv ? " · NIV " + texte(e.niv) : ""}</div></div>${badge(e)}</div>
        ${e.reception === "terminee" ? actionsExamen(e, true) : ""}
        <div class="secondaire">BMVie : ${lienBmvie(e)}</div>
        ${fs.length ? `<div class="films-examen">${fs.map((f) => vignette(f)).join("")}</div>` : `<div class="secondaire">Aucun film du scanner pour l'instant.</div>`}
      </div>`;
    }).join("")}
    ${libres.length ? `<div class="dossier-examen"><div class="tete"><h3>Films (${libres.length})</h3>${boutonFilms(libres, "Ranger dans un autre dossier", "petit")}</div>
      <div class="films-examen">${libres.map((f) => vignette(f)).join("")}</div></div>` : ""}`;
}

const heureCourte = (h) => (/^\d{4}$/.test(h || "") ? h.slice(0, 2) + ":" + h.slice(2) : h || "—");
let lignesJour = null, anciensJour = [], konica = null;

const isoJour = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const jourAffiche = () => jourChoisi || isoJour(new Date());
const jourEnMots = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("fr-FR",
  { weekday: "long", day: "numeric", month: "long", ...(iso.slice(0, 4) !== String(new Date().getFullYear()) ? { year: "numeric" } : {}) });

function changerJour(pas) {
  const d = new Date(jourAffiche() + "T12:00:00");
  d.setDate(d.getDate() + pas);
  const iso = isoJour(d), auj = isoJour(new Date());
  if (iso > auj) return;
  allerAuJour(iso === auj ? null : iso);
}
function allerAuJour(iso) { jourChoisi = iso; lignesJour = null; anciensJour = []; filtreJour = "tout"; afficherTableau(); }

function duree(iso) {
  const m = Math.floor((Date.now() - new Date(iso)) / 60000);
  return !iso || isNaN(m) || m < 1 ? "" : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : "";
}

// Chaque scanner montre son parcours : films, compte rendu, livret.
function parcoursJour(x) {
  const attente = !jourChoisi && x.depuis ? duree(x.depuis) : "";
  const depuis = attente ? `<div class="secondaire depuis">depuis ${attente}</div>` : "";
  const cr = x.attend === "films" && !x.compte_rendu ? "" : !x.compte_rendu ? etape("attente", "Attendu") + depuis
    : !x.signature ? etape("alerte", "Sans signature", "Aucun médecin signataire dans le compte rendu")
    : etape("ok", x.compte_rendu === "validé" ? "Validé" : "Écrit");
  const livret = x.niveau === "a_faire" ? etape("a-faire", "À imprimer")
    : x.imprime_le ? etape("ok", "Imprimé", heureIso(x.imprime_le)) + `<div class="secondaire depuis">${heureIso(x.imprime_le)}${x.nb_impressions > 1 ? ` · ${x.nb_impressions} fois` : ""}</div>`
    : "";
  return [x.films ? etape("ok", pl(x.films, "film")) : x.attend === "films" ? etape("attente", jourChoisi ? "Jamais reçus" : "Attendus") + depuis : etape("ok", "Images Myrian"), cr, livret];
}

// Ranges par ce qu'il y a a faire : ce qui attend le manipulateur est toujours en haut.
const GROUPES = [
  ["a_faire", "À imprimer", ""],
  ["ancien", "À imprimer, jours précédents", "Prêts, mais jamais imprimés"],
  ["compte_rendu", "Compte rendu attendu", "Il arrive tout seul depuis BMVie"],
  ["films", "Films attendus", "Ils arrivent quand le scanner les envoie"],
  ["fait", "Livrets imprimés", ""],
];

function ligneJour(x, nonRelies) {
  const [f, c, v] = parcoursJour(x);
  const autreJour = x.date && x.date !== jourAffiche() ? ` · <strong>${jourEnMots(x.date)}</strong>` : "";
  return `<tr data-ouvrir="${texte(x.uid)}">
      <td class="heure masquable">${texte(heureCourte(x.heure))}</td>
      <td><a class="nom" href="${lienCR(x.uid)}">${texte(x.nom || "Sans nom")}</a><div class="secondaire">${texte(x.examen || "Examen sans description")}${autreJour}</div>${nonRelies.has(x.uid) ? `<button type="button" class="lien" data-relier-examen="${texte(x.uid)}">${ic("alerte")}Pas relié à BMVie : relier</button>` : ""}</td>
      <td>${f}</td><td>${c}</td><td>${v}</td>
      <td class="tb-actions"><div>${x.attend !== "films" ? boutonImprimer(x.uid, x.imprime_le ? "Réimprimer" : "Imprimer", x.niveau === "a_faire" ? "principal petit" : "petit") : ""}
        <a class="bouton petit" href="${lienCR(x.uid)}">Ouvrir</a></div></td>
    </tr>`;
}

function dessinerTableau() {
  if (vue !== "jour") return;
  $("jour-titre").textContent = jourEnMots(jourAffiche()).replace(/^./, (c) => c.toUpperCase());
  $("jour-apres").disabled = $("jour-retour").hidden = !jourChoisi;
  $("compte").textContent = "";
  const l = lignesJour && [...lignesJour, ...anciensJour];
  const nb = (n) => (l ? l.filter((x) => x.niveau === n).length : 0);
  poser($("filtres"), [["tout", "Tous", l ? l.length : 0], ["a_faire", "À imprimer", nb("a_faire")], ["attente", "En attente", nb("attente")], ["fait", "Imprimés", nb("fait")]].map(([v, t, n]) =>
    `<button type="button" data-filtre="${v}" class="${v === "a_faire" && n ? "urgent" : ""}" aria-pressed="${filtreJour === v}">${t} <b>${n}</b></button>`).join(""));
  if (!l) { poser($("tableau"), `<div class="patients"><p class="vide">Chargement…</p></div>`); return; }
  const q = sansAccents($("recherche").value.trim());
  const vus = l.filter((x) => (filtreJour === "tout" || x.niveau === filtreJour) && (!q || sansAccents(`${x.nom} ${x.examen} ${x.numero || ""}`).includes(q)));
  if (!vus.length) {
    const partout = q ? `<button type="button" data-partout>${ic("chercher")}Chercher dans tous les dossiers</button>` : "";
    const mot = q ? "Aucun scanner de ce jour ne correspond." : !l.length ? (jourChoisi ? "Aucun scanner ce jour-là." : "Aucun scanner enregistré aujourd'hui. Les patients apparaissent ici dès leur enregistrement dans BMVie.")
      : { a_faire: "Aucun livret à imprimer.", attente: "Rien en attente.", fait: "Aucun livret imprimé." }[filtreJour];
    poser($("tableau"), `<div class="patients"><div class="vide"><p>${mot}</p>${partout}</div></div>`);
    return;
  }
  const nonRelies = new Set(examensARelier().map((e) => e.study_uid));
  const groupe = (x) => (anciensJour.includes(x) ? "ancien" : x.attend || x.niveau);
  let soucis = konica && konica.configuree && konica.soucis ? `<span class="etape a-faire">${ic("alerte")}Konica : ${texte(konica.soucis)}</span>` : "";
  poser($("tableau"), `<table class="tb"><thead><tr><th class="masquable">Heure</th><th>Patient</th><th>Films</th><th>Compte rendu</th><th>Livret</th><th><span class="cache">Actions</span></th></tr></thead>
    ${GROUPES.map(([cle, titre, aide]) => {
      const g = vus.filter((x) => groupe(x) === cle);
      if (!g.length) return "";
      const alerte = cle === "a_faire" || cle === "ancien" ? soucis : "";
      if (alerte) soucis = "";  // une seule fois, au premier groupe a imprimer
      const t = cle === "films" && jourChoisi ? "Films jamais reçus" : titre, a = jourChoisi ? "" : aide;
      return `<tbody class="g-${cle}"><tr class="groupe"><th colspan="6" scope="rowgroup"><div><span>${t}</span> <b>${g.length}</b> <span class="secondaire">${a}</span>${alerte}</div></th></tr>
        ${g.map((x) => ligneJour(x, nonRelies)).join("")}</tbody>`;
    }).join("")}</table>`);
}

async function afficherTableau() {
  dessinerTableau();
  const demande = jourChoisi;
  const r = await fetch("/api/tableau" + (demande ? "?jour=" + demande : "")).then((x) => (x.ok ? x.json() : null)).catch(() => null);
  if (!r || demande !== jourChoisi) return;  // on a change de jour entre-temps
  lignesJour = r.lignes;
  anciensJour = r.anciens || [];
  if (!demande) {  // le nombre de livrets prets se voit aussi quand la fenetre est derriere (jamais de nom ici)
    const n = [...lignesJour, ...anciensJour].filter((x) => x.niveau === "a_faire").length;
    document.title = (n ? `(${n}) ` : "") + "Filming CT - CDM Vitalife";
  }
  dessinerTableau();
}

// Appareils : discret quand tout va bien, en couleur avec le probleme ecrit sinon.
function service(id, etat, mot, titre) {
  const el = $(id);
  el.hidden = !mot;
  el.className = "service " + etat;
  el.title = titre || "";
  poser(el, mot ? ic(etat === "ok" ? "coche" : "alerte") + texte(mot) : "");
}

async function chargerKonica() {
  const r = await fetch("/api/imprimante").then((x) => (x.ok ? x.json() : null)).catch(() => null);
  if (!r) return;
  konica = r;
  service("konica", !r.joignable ? "ko" : r.soucis ? "souci" : "ok", !r.configuree ? "" : r.soucis ? "Konica : " + r.soucis : "Konica",
    r.soucis ? "Regardez l'écran de l'imprimante" : "La Konica est prête");
  dessinerTableau();
}

function afficherVue() {
  for (const v of ["jour", "patients", "examens", "classer"]) {
    $("vue-" + v).classList.toggle("actif", vue === v);
    $("vue-" + v).setAttribute("aria-selected", vue === v);
  }
  $("tableau").hidden = vue !== "jour";
  $("patients").hidden = vue !== "patients";
  $("table-examens").hidden = vue !== "examens";
  $("a-classer").hidden = vue !== "classer";
  $("outils-liste").hidden = vue === "classer";
  $("periode").hidden = $("tri").hidden = vue === "jour";  // sans effet sur les scanners du jour
  $("jour-nav").hidden = $("filtres").hidden = vue !== "jour";
  const avecDetail = vue === "patients" || vue === "examens";
  $("detail").hidden = !avecDetail;
  $("accueil").classList.toggle("avec-detail", avecDetail);
  afficherRappel();
  if (vue === "jour") {
    afficherTableau();
  } else if (vue === "patients") {
    afficherPatients();
    const p = dossiers().find((x) => x.cle === patientChoisi);
    poser($("detail"), p ? dossierPatient(p) : VIDE_DETAIL("un patient"));
  } else if (vue === "examens") {
    afficher();
  }
}

// Le dossier choisi repart du haut ; sur un ecran etroit il est sous la liste : on y descend.
function montrerDetail() {
  $("detail").scrollTop = 0;
  if (matchMedia("(max-width: 1050px)").matches) $("detail").scrollIntoView();
}

function changerVue(v) { vue = v; localStorage.setItem("filming.vue", v); afficherVue(); }

// Films et examens que l'application n'a pas su ranger : annonces partout, pas seulement en bas de page.
function afficherRappel() {
  const nf = filmsSansDossier().length, ne = examensARelier().length;
  $("nb-classer").textContent = nf + ne || "";
  $("rappel-classer").hidden = !(nf + ne) || vue === "classer";
  $("rappel-texte").textContent = [nf ? pl(nf, "film") : "", ne ? pl(ne, "examen") : ""].filter(Boolean).join(" et ") + (nf + ne > 1 ? " ne sont dans aucun dossier." : " n'est dans aucun dossier.");
}

for (const v of ["jour", "patients", "examens", "classer"]) $("vue-" + v).onclick = () => changerVue(v);
$("vue-jour").addEventListener("click", () => { if (jourChoisi) allerAuJour(null); });
$("aller-classer").onclick = () => changerVue("classer");
document.querySelector(".onglets").addEventListener("keydown", (ev) => {
  const l = [...document.querySelectorAll(".onglets button")], i = l.indexOf(document.activeElement);
  const j = ev.key === "ArrowRight" ? i + 1 : ev.key === "ArrowLeft" ? i - 1 : -1;
  if (i >= 0 && l[j]) l[j].focus();
});
document.addEventListener("livret-imprime", () => { if (vue === "jour") afficherTableau(); });
$("filtres").addEventListener("click", (ev) => {
  const f = ev.target.closest("[data-filtre]");
  if (f) { filtreJour = f.dataset.filtre; dessinerTableau(); }
});
$("jour-avant").onclick = () => changerJour(-1);
$("jour-apres").onclick = () => changerJour(1);
$("jour-retour").onclick = () => allerAuJour(null);
$("tableau").addEventListener("click", (ev) => {
  if (ev.target.closest("[data-partout]")) { $("periode").value = "tout"; changerVue("patients"); return; }
  const l = ev.target.closest("tr[data-ouvrir]");
  if (l && !ev.target.closest("a, button") && !String(getSelection())) location.href = lienCR(l.dataset.ouvrir);
});
$("patients").addEventListener("click", (ev) => {
  const d = ev.target.closest("[data-patient]");
  if (d) { patientChoisi = d.dataset.patient; afficherVue(); montrerDetail(); }
});
$("detail").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-ouvrir-examen]");
  if (b) { choisi = b.dataset.ouvrirExamen; changerVue("examens"); return; }
  const c = ev.target.closest("[data-confirmer]");
  if (c) confirmer(c.dataset.confirmer);
});

async function confirmer(uid) {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/confirmer`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}),
  });
  if (r.ok) await charger();
}

let films = [];
let demandes = [];
let signatureFilms = "";
let signatureRelier = "";
let examensSupprimes = [];
let signatureSupprimes = "";
// Ni examen, ni demande BMVie, ni supprime : a classer.
const filmsSansDossier = () => films.filter((f) => !f.study_uid && !f.ris_id && !f.corbeille);

function proposition(f) {
  // Proposition calculee par le serveur (nom + date de naissance lus sur le film) : examen recu, ou demande BMVie.
  if (f.propose_uid?.startsWith("ris:")) {
    const d = demandes.find((x) => "ris:" + x.id === f.propose_uid);
    return d ? { study_uid: f.propose_uid, patient_nom: d.nom, patient_id: d.patient_bmvie, examen: d.libelle } : null;
  }
  return f.propose_uid ? examens.find((e) => e.study_uid === f.propose_uid) || null : null;
}

function luSurFilm(f) {
  if (!f.lu_le) return `<div class="secondaire">Lecture du nom en cours…</div>`;
  if (!f.nom_lu) return `<div class="secondaire">Nom illisible sur le film</div>`;
  return `<div>Lu : <strong>${texte(f.nom_lu)}</strong>${f.naissance_lu ? " · né(e) le " + dateDicom(f.naissance_lu) : ""}</div>`;
}

function afficherFilms() {
  const zone = $("films");
  const libres = filmsSansDossier();
  const sig = JSON.stringify([libres.map((f) => [f.id, f.lu_le, f.propose_uid, f.propose_motif]),
    examens.map((e) => [e.study_uid, e.patient_nom]), demandes.length]);
  if (sig === signatureFilms) return;  // evite de refermer un menu ouvert
  signatureFilms = sig;
  if (!libres.length) { zone.innerHTML = `<p class="vide">Aucun film à classer.</p>`; return; }
  // Regroupement par jour puis par patient (nom lu sur le film).
  const parJour = {};
  for (const f of libres) {
    const cle = new Date(f.recu_le).toLocaleDateString("fr-FR") + " · "
      + (f.nom_lu ? f.nom_lu + (f.naissance_lu ? " (né(e) le " + dateDicom(f.naissance_lu) + ")" : "") : "Nom non lu");
    (parJour[cle] ||= []).push(f);
  }
  zone.innerHTML = Object.entries(parJour).map(([jour, l]) => `<div class="lot"><div class="tete"><h3>${texte(jour)}</h3><span class="secondaire">${pl(l.length, "film")}</span>
      <span class="espace"></span>${boutonFilms(l, l.length > 1 ? `Ranger les ${l.length} films` : "Ranger ce film", "principal")}${boutonSupprimer("films", l.map((f) => f.id), l.length > 1 ? "Tout supprimer" : "Supprimer")}</div>
    <div class="films">${l.map((f) => {
      const p = proposition(f), u = encodeURIComponent(f.id);
      return `<div class="film">
        <a href="/api/films/${u}.png" target="_blank" title="Ouvrir le film en grand">
          <img src="/api/films/${u}/vignette.png" alt="Film reçu ${heureIso(f.recu_le)}" loading="lazy"></a>
        <span>${heureIso(f.recu_le)}</span>
        ${luSurFilm(f)}
        ${p ? `<div class="proposition"><span>Peut-être <strong>${texte(p.patient_nom || "Sans nom")}</strong>, ID ${texte(p.patient_id)}${p.examen ? " · " + texte(p.examen) : ""}</span>
            <span class="secondaire">${texte(f.propose_motif || "")}</span>
            <button class="petit" data-film="${texte(f.id)}" data-examen="${texte(p.study_uid)}">${ic("coche")}C'est ce patient</button></div>`
          : f.propose_motif ? `<div class="secondaire">${texte(f.propose_motif)}.</div>` : ""}
        ${l.length > 1 ? boutonFilms([f], "Ranger celui-ci seul", "lien") + boutonSupprimer("films", [f.id], "Supprimer celui-ci", "lien") : ""}
      </div>`;
    }).join("")}</div></div>`).join("");
}

async function rattacher(film, uid) {
  const nom = localStorage.getItem("filming.utilisateur") || "manipulateur";
  try {
    const r = await fetch(`/api/films/${encodeURIComponent(film)}/rattacher`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ study_uid: uid || null, utilisateur: nom }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Erreur ${r.status}`);
    toastLivret("Film rattaché.");
  } catch (e) {
    toastLivret("Rattachement impossible : " + e.message, true);
  }
  signatureFilms = "";
  await charger();
}

function examensARelier() {
  // 30 derniers jours, sauf ceux detaches expres.
  const limite = Date.now() - 30 * 86400000;
  return examens.filter((e) => !e.ris_id && e.reception === "terminee" && e.ris_motif !== "détaché à la main"
    && new Date(e.premiere_image) >= limite);
}

function afficherARelier() {
  const l = examensARelier();
  $("examens-a-relier").hidden = !l.length;
  const sig = JSON.stringify(l.map((e) => [e.study_uid, e.nb_images, e.nb_ajouts]));
  if (sig === signatureRelier) return;  // pas de bouton redessine sous la souris
  signatureRelier = sig;
  $("liste-a-relier").innerHTML = l.map((e) => `<div class="ra-ligne"><div><strong>${texte(e.patient_nom || "Sans nom")}</strong>
      <div class="secondaire">${texte(e.description || "Examen")} · reçu ${heureIso(e.premiere_image)} · ${e.nb_images} images${e.nb_ajouts ? ` · ${e.nb_ajouts} Myrian` : ""}</div></div>
      <button class="principal" data-relier-examen="${texte(e.study_uid)}">Trouver sa demande BMVie</button>${boutonSupprimer("examens", [e.study_uid], "Supprimer")}</div>`).join("");
}

function boutonSupprimer(type, ids, libelle, classe) {
  return `<button type="button" class="${classe || "discret"}" data-supprimer="${type}" data-ids="${texte(ids.join(","))}">${classe ? "" : ic("corbeille")}${libelle}</button>`;
}

function afficherSupprimes() {
  const fs = films.filter((f) => f.corbeille && !f.study_uid && !f.ris_id);
  const l = [
    ...fs.map((f) => ({ type: "films", id: f.id, nom: f.nom_lu || "Nom non lu", quoi: "Film", recu: f.recu_le, le: f.corbeille })),
    ...examensSupprimes.map((e) => ({ type: "examens", id: e.study_uid, nom: e.patient_nom || "Sans nom", quoi: `Examen, ${e.nb_images} images`, recu: e.premiere_image, le: e.corbeille })),
  ].sort((a, b) => b.le.localeCompare(a.le));
  const sig = JSON.stringify(l.map((x) => [x.id, x.le]));
  if (sig === signatureSupprimes) return;
  signatureSupprimes = sig;
  $("supprimes").hidden = !l.length;
  $("nb-supprimes").textContent = l.length;
  $("liste-supprimes").innerHTML = l.map((x) => `<div class="ra-ligne"><div><strong>${texte(x.nom)}</strong>
      <div class="secondaire">${x.quoi} · reçu ${heureIso(x.recu)}</div></div>
      <button type="button" data-remettre="${x.type}" data-ids="${texte(x.id)}">Remettre</button></div>`).join("");
}

// Reversible : pas de question avant, mais « Supprimés » en bas de l'onglet permet de remettre.
$("a-classer").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-supprimer], [data-remettre]");
  if (!b) return;
  const restaurer = Boolean(b.dataset.remettre), type = b.dataset.supprimer || b.dataset.remettre, ids = b.dataset.ids.split(",");
  b.disabled = true;
  try {
    const r = await fetch("/api/a-classer/supprimer", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [type]: ids, restaurer, utilisateur: localStorage.getItem("filming.utilisateur") || "manipulateur" }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Erreur ${r.status}`);
    const n = type === "films" ? pl(ids.length, "film") : "Examen";
    toastLivret(restaurer ? `${n} de nouveau dans « À classer ».`
      : `${n} supprimé${ids.length > 1 ? "s" : ""}. Une erreur ? Ouvrez « Supprimés », en bas.`);
  } catch (e) {
    toastLivret(restaurer ? "Impossible de remettre : " + e.message : "Suppression impossible : " + e.message, true);
    b.disabled = false;
  }
  await charger();
});

$("films").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-film]");
  if (b) rattacher(b.dataset.film, b.dataset.examen);
});
for (const id of ["recherche", "periode", "tri"]) {
  $(id).addEventListener("input", () => { signatureFilms = ""; afficherVue(); afficherFilms(); });
}

async function charger() {
  try {
    const [et, liste] = await Promise.all([
      fetch("/api/etat").then((r) => r.json()),
      fetch("/api/examens").then((r) => r.json()),
    ]);
    examens = liste.filter((e) => !e.corbeille);
    examensSupprimes = liste.filter((e) => e.corbeille && !e.ris_id);
    films = await fetch("/api/films").then((r) => r.json());
    demandes = await fetch("/api/demandes").then((r) => r.json());
    $("centre").textContent = et.centre;
    $("version").textContent = `Version ${et.version.version}${et.version.empreinte ? " · " + et.version.empreinte : " · poste de développement"}`;
    const recoit = et.orthanc_disponible && !et.disque.reception_bloquee;
    service("reception", recoit ? "ok" : "ko", recoit ? "Réception" : et.orthanc_disponible ? "Disque plein" : "Réception arrêtée",
      `${recoit ? "Prêt à recevoir. " : ""}Destination à régler sur le scanner et sur Myrian : ${et.aet}, port ${et.port_dicom}`);
    const ris = et.ris && et.ris.erreur !== "désactivé" ? et.ris : null;
    service("bmvie", ris && ris.ok ? "ok" : "souci", !ris ? "" : ris.ok ? "BMVie" : "BMVie ne répond pas",
      !ris ? "" : ris.ok ? `Patients et comptes rendus lus ${heureIso(ris.le).toLowerCase()}` : "Les nouveaux patients et comptes rendus n'arrivent plus. Nouvel essai automatique.");

    const d = et.disque;
    $("disque").textContent = `${Math.round(d.libre_go)} Go libres`;

    const msgs = [];
    let couleur = "orange";
    if (!et.orthanc_disponible) { msgs.push("Le service de réception (Orthanc VITAFILM) ne répond pas : le scanner ne peut pas envoyer."); couleur = "rouge"; }
    if (d.niveau === "refus") { msgs.push(`Disque presque plein (${d.libre_go} Go) : les nouvelles images sont refusées.`); couleur = "rouge"; }
    else if (d.niveau === "alerte") msgs.push(`Espace disque faible : ${d.libre_go} Go libres (alerte sous ${d.alerte_go} Go).`);
    $("config").textContent = et.a_relever.length ? "Réglages à compléter : " + et.a_relever.join(", ") : "";
    const b = $("bandeau");
    b.hidden = !msgs.length;
    b.className = "bandeau " + couleur;
    b.innerHTML = msgs.map((m) => `<p>${ic("alerte")} ${texte(m)}</p>`).join("");
    afficherVue();
    afficherFilms();
    afficherARelier();
    afficherSupprimes();
  } catch (err) {
    service("reception", "ko", "Application injoignable");
  }
}

$("examens").addEventListener("click", (ev) => {
  const tr = ev.target.closest("tr[data-uid]");
  if (tr) { choisi = tr.dataset.uid; afficher(); montrerDetail(); }
});
$("examens").addEventListener("keydown", (ev) => {
  const tr = ev.target.closest("tr[data-uid]");
  if (!tr) return;
  if (ev.key === "Enter") { choisi = tr.dataset.uid; afficher(); }
  if (ev.key === "ArrowDown" && tr.nextElementSibling) { ev.preventDefault(); tr.nextElementSibling.focus(); }
  if (ev.key === "ArrowUp" && tr.previousElementSibling) { ev.preventDefault(); tr.previousElementSibling.focus(); }
});

afficherVue();
charger();
chargerKonica();
setInterval(charger, 3000);
setInterval(chargerKonica, 60000);
