"use strict";

const $ = (id) => document.getElementById(id);
const enc = encodeURIComponent;
const UID = new URLSearchParams(location.search).get("uid");
const PRESETS = [
  ["Parenchyme", 80, 40], ["Os", 2000, 500], ["Médiastin", 350, 40],
  ["Poumon", 1500, -600], ["Tissus mous", 400, 40], ["Rachis", 350, 50],
];
const GRILLES = [[3, 4], [4, 5], [4, 6], [5, 6]];
const MODES = [["nombre", "Nombre d'images"], ["une_sur", "Une coupe sur N"], ["plage", "Plage seule"], ["toutes", "Toutes"]];

let E = null;          // examen
let P = null;          // planches (annotées par le serveur)
let MODELES = [];
let sel = new Set();   // cases sélectionnées "bloc:indice"
let focusCle = null;
const imagesSerie = {};
let file = Promise.resolve();

// ---------------------------------------------------------------- utilitaires
function esc(v) {
  return surete(v);
}
function dateDicom(d) { return d && d.length === 8 ? `${d.slice(6, 8)}/${d.slice(4, 6)}/${d.slice(0, 4)}` : ""; }
function cle(b, i) { return `${b}:${i}`; }
function lireCle(k) { const [b, i] = k.split(":").map(Number); return { b, i }; }
function erreur(msg) { const e = $("erreur"); e.hidden = !msg; e.innerHTML = msg ? `${ic("alerte")}<span>${esc(msg)}</span>` : ""; }

async function api(url, opt = {}) {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opt });
  if (!r.ok) {
    let d = r.statusText;
    try { d = (await r.json()).detail; } catch (_) { /* rien */ }
    throw new Error(typeof d === "string" ? d : "Requête refusée");
  }
  return r.json();
}

/** Les modifications partent une par une, dans l'ordre (pas de conflit de version). */
function enfiler(fn) {
  file = file.then(fn).catch((e) => erreur(e.message));
  return file;
}

function brut(p) {
  const { nb_pages, ...reste } = p;
  return { ...reste, blocs: p.blocs.map((b) => ({ ...b, cases: b.cases.map(({ _a, ...k }) => k) })) };
}

function enregistrer(modif) {
  return enfiler(async () => {
    const p = brut(P);
    modif(p);
    try {
      P = await api(`/api/examens/${enc(UID)}/planches`, { method: "PUT", body: JSON.stringify(p) });
      erreur();
    } catch (e) {
      erreur(e.message);
      if (e.message.includes("rechargez")) P = await api(`/api/examens/${enc(UID)}/planches`);
    }
    nettoyerSelection();
    rendre();
  });
}

function selectionBloc(b, s) {
  return enfiler(async () => {
    P = await api(`/api/examens/${enc(UID)}/planches/blocs/${b}/selection`,
      { method: "POST", body: JSON.stringify({ ...s, version: P.version }) });
    erreur();
    sel = new Set();
    rendre();
  });
}

async function listeImages(seriesUid) {
  if (!imagesSerie[seriesUid]) imagesSerie[seriesUid] = await api(`/api/series/${enc(seriesUid)}/images`);
  return imagesSerie[seriesUid];
}

function nettoyerSelection() {
  sel = new Set([...sel].filter((k) => { const { b, i } = lireCle(k); return P.blocs[b] && P.blocs[b].cases[i]; }));
  if (focusCle && !sel.has(focusCle)) focusCle = [...sel][0] || null;
}

// ---------------------------------------------------------------- pages
function pages() {
  const [c, l] = P.grille;
  const n = c * l;
  const out = [];
  P.blocs.forEach((b, bi) => {
    for (let d = 0; d < b.cases.length; d += n) out.push({ bi, d, titre: b.titre, cases: b.cases.slice(d, d + n) });
  });
  return out;
}

function entetePage(pg, n, total) {
  const nip = E.nip || E.patient_id || "-";
  const morceaux = [`Patient : ${esc(nip)} - ${esc(E.patient_nom || "Sans nom")}`];
  if (E.age) morceaux.push(esc(E.age)); else if (E.naissance) morceaux.push(`né(e) le ${dateDicom(E.naissance)}`);
  if (E.sexe) morceaux.push(E.sexe === "M" ? "Homme" : E.sexe === "F" ? "Femme" : esc(E.sexe));
  let l2 = `Examen du ${dateDicom(E.date_examen) || "-"}`;
  if (E.description) l2 += ` - ${esc(E.description)}`;
  if (E.niv) l2 += ` &nbsp; N° ${esc(E.niv)}`;
  return `<div class="entete"><div class="l0"><span class="centre">CDM Vitalife</span>
    <span>Planche ${n}/${total} - ${esc(pg.titre)}</span></div>
    <div class="l1">${morceaux.join(" &nbsp; ")}</div><div>${l2}</div></div>`;
}

function htmlCase(b, i, k) {
  const a = k._a || {};
  const r = a.reperes;
  const t1 = `Coupe ${a.coupe ?? "-"}${a.position_mm != null ? `<br>Pos ${a.position_mm.toFixed(1)} mm` : ""}`;
  const cl = cle(b, i);
  return `<div class="case${sel.has(cl) ? " sel" : ""}" tabindex="0" draggable="true" data-k="${cl}"
      aria-label="Coupe ${esc(a.coupe ?? "")}">
    <div class="boite" data-rapport="${a.rapport || 1}">
      <img alt="" data-src="1">
      <span class="t tl">${t1}</span>
      ${a.epaisseur_mm ? `<span class="t tr">Ép ${a.epaisseur_mm} mm</span>` : ""}
      <span class="t bl">F ${k.fenetre[0]} / ${k.fenetre[1]}</span>
      ${r ? `<span class="rep g">${r.gauche}</span><span class="rep d">${r.droite}</span>
             <span class="rep h">${r.haut}</span><span class="rep b">${r.bas}</span>` : ""}
      ${a.echelle_connue ? `<span class="barre" data-frac="${a.barre_fraction}"><span>${a.barre_cm} cm</span></span>` : ""}
    </div></div>`;
}

function rendrePages() {
  const main = $("pages");
  if (!P.blocs.length) { main.innerHTML = `<p class="vide">Aucune série sur les planches. Cliquez « Ajouter une série ».</p>`; return; }
  const [c, l] = P.grille;
  const liste = pages();
  main.innerHTML = liste.map((pg, pi) => {
    const cells = [];
    for (let j = 0; j < c * l; j++) {
      const k = pg.cases[j];
      cells.push(k ? htmlCase(pg.bi, pg.d + j, k) : `<div class="case vide"></div>`);
    }
    return `<section class="page">${entetePage(pg, pi + 1, liste.length)}
      <div class="grille" style="grid-template-columns:repeat(${c},minmax(0,1fr));grid-template-rows:repeat(${l},minmax(0,1fr))">
      ${cells.join("")}</div><div class="pied">${pi + 1}/${liste.length}</div></section>`;
  }).join("");
  dimensionner();
}

/** Taille d'affichage de chaque image : proportions physiques, jamais déformée. */
function dimensionner() {
  const dpr = window.devicePixelRatio || 1;
  document.querySelectorAll(".case[data-k]").forEach((el) => {
    const { b, i } = lireCle(el.dataset.k);
    const k = P.blocs[b].cases[i];
    const boite = el.querySelector(".boite");
    const rapport = parseFloat(boite.dataset.rapport) || 1;
    const cw = el.clientWidth, ch = el.clientHeight;
    if (!cw || !ch) return;
    let iw, ih;
    if (cw / ch > rapport) { ih = ch; iw = ch * rapport; } else { iw = cw; ih = cw / rapport; }
    boite.style.width = `${iw}px`;
    boite.style.height = `${ih}px`;
    const barre = boite.querySelector(".barre");
    if (barre) barre.style.width = `${parseFloat(barre.dataset.frac) * iw}px`;
    const L = Math.max(32, Math.ceil((iw * dpr) / 32) * 32);
    const H = Math.max(32, Math.ceil((ih * dpr) / 32) * 32);
    const src = `/api/rendu/${enc(k.instance)}.png?w=${k.fenetre[0]}&c=${k.fenetre[1]}&zoom=${k.zoom}`
      + `&px=${k.pan[0]}&py=${k.pan[1]}&r=${k.retourne ? 1 : 0}&l=${L}&h=${H}`;
    const img = boite.querySelector("img");
    if (img.getAttribute("src") !== src) img.src = src;
  });
}

// ---------------------------------------------------------------- panneau
function optionsPreset(courant) {
  const trouve = PRESETS.find(([, w, l]) => courant && w === courant[0] && l === courant[1]);
  return `<option value="">${trouve ? "" : "Personnalisée"}</option>` + PRESETS.map(([n, w, l]) =>
    `<option value="${w},${l}" ${trouve && trouve[0] === n ? "selected" : ""}>${n} ${w}/${l}</option>`).join("");
}

function rendrePanneau() {
  const [c, l] = P.grille;
  $("grilles").innerHTML = GRILLES.map(([gc, gl]) =>
    `<button class="${gc === c && gl === l ? "actif" : ""}" data-g="${gc},${gl}">${gc}×${gl}</button>`).join("");
  $("g-col").value = c; $("g-lig").value = l;

  const series = (E.series || []).filter((s) => s.etat !== "scout");
  $("blocs").innerHTML = P.blocs.map((b, bi) => {
    const s = b.selection || {};
    const ns = (E.series || []).find((x) => x.series_uid === b.series_uid);
    return `<div class="bloc" data-b="${bi}">
      <div class="tete"><input type="text" data-titre value="${esc(b.titre)}" aria-label="Titre de la série">
        <button class="petit danger" data-suppr-bloc title="Enlever cette série des planches">Enlever</button></div>
      <label class="large">Série <select data-serie>${series.map((x) =>
        `<option value="${esc(x.series_uid)}" ${x.series_uid === b.series_uid ? "selected" : ""}>${esc(x.description || "Série")} (${x.nb_images})</option>`).join("")}</select></label>
      <label class="large">Fenêtre <select data-preset-bloc>${optionsPreset(b.fenetre)}</select></label>
      <div class="rangee"><label>W <input type="number" data-bw value="${b.fenetre[0]}"></label> <label>L <input type="number" data-bl value="${b.fenetre[1]}"></label>
        <button class="petit" data-appl-fen>Appliquer</button></div>
      <div class="rangee"><select data-mode aria-label="Choix des coupes">${MODES.map(([v, t]) => `<option value="${v}" ${s.mode === v ? "selected" : ""}>${t}</option>`).join("")}</select>
        <input type="number" min="1" data-valeur value="${s.valeur ?? ""}" title="Nombre d'images ou N" aria-label="Nombre"></div>
      <div class="rangee"><label>Coupes <input type="number" min="1" data-debut value="${s.debut ?? ""}" placeholder="1"></label>
        <label>à <input type="number" min="1" data-fin value="${s.fin ?? ""}" placeholder="${ns ? ns.nb_images : ""}"></label>
        <button class="petit" data-appl-sel>Appliquer</button></div>
      <div class="secondaire">${pl(b.cases.length, "image")} sur ${ns ? ns.nb_images : "?"} coupes</div>
    </div>`;
  }).join("");
  majOutils();
}

function majOutils() {
  $("nb-sel").textContent = sel.size > 1 ? `${sel.size} choisies` : "";
  $("aide-sel").hidden = sel.size > 0;
  $("outils-image").hidden = !sel.size;
  const k = premiereCase();
  if (k) {
    $("f-w").value = k.fenetre[0]; $("f-l").value = k.fenetre[1];
    $("preset").innerHTML = optionsPreset(k.fenetre);
  } else {
    $("preset").innerHTML = optionsPreset(null);
  }
  document.querySelectorAll("[data-outil], #f-appliquer").forEach((b) => { b.disabled = !sel.size; });
}

function premiereCase() {
  const k = focusCle || [...sel][0];
  if (!k) return null;
  const { b, i } = lireCle(k);
  return P.blocs[b] && P.blocs[b].cases[i];
}

function rendreEntete() {
  $("patient").textContent = E.patient_nom || "Sans nom";
  $("examen-info").textContent = [E.patient_id ? `ID ${E.patient_id}` : "", dateDicom(E.date_examen), E.description].filter(Boolean).join(" · ");
  const st = $("statut");
  if (P && P.validation) {
    st.innerHTML = `${ic("coche")}Validé par ${esc(P.validation.par)}`;
    st.title = `Le ${new Date(P.validation.le).toLocaleString("fr-FR")}`;
    st.className = "pastille valide";
  } else if (P) {
    st.innerHTML = `${ic("faire")}Pas encore validé · ${pl(P.nb_pages, "page")}`;
    st.title = "";
    st.className = "pastille brouillon";
  }
  st.hidden = !P;
  const al = [...(E.alertes || [])];
  if (E.completude === "incomplet") al.unshift("Examen incomplet : renvoyez-le depuis le scanner avant de valider.");
  const ba = $("bandeau-alertes");
  ba.hidden = !al.length;
  ba.innerHTML = al.map((a) => `<p>${ic("alerte")} ${esc(a)}</p>`).join("");

  const bm = $("bandeau-modele");
  if (P && !P.modele_confirme) {
    bm.hidden = false;
    const mots = (P.mots_detectes || []).length ? ` (d'après : ${P.mots_detectes.map(esc).join(", ")})` : " (rien de reconnu)";
    bm.innerHTML = `<span>Type d'examen proposé : <strong>${esc(P.modele_nom)}</strong><span class="secondaire">${mots}</span></span>
      <select id="choix-modele" aria-label="Type d'examen" title="Changer de type refait les planches">${MODELES.map((m) =>
        `<option value="${m.id}" ${m.id === P.modele_id ? "selected" : ""}>${esc(m.nom)}</option>`).join("")}</select>
      <button id="confirmer-modele" class="petit">C'est le bon type</button>
      <span class="secondaire">Changer de type refait les planches.</span>`;
    $("choix-modele").onchange = (ev) => changerModele(ev.target.value);
    $("confirmer-modele").onclick = () => enregistrer((p) => { p.modele_confirme = true; });
  } else {
    bm.hidden = true;
  }
  $("btn-valider").disabled = !P || !!P.validation;
}

function rendre() {
  rendreEntete();
  if (!P) return;
  rendrePanneau();
  rendrePages();
  if (focusCle) {
    const el = document.querySelector(`.case[data-k="${focusCle}"]`);
    if (el && document.activeElement && document.activeElement.closest && document.activeElement.closest("#pages")) el.focus({ preventScroll: true });
  }
}

// ---------------------------------------------------------------- actions
function cibles() {
  const portee = document.querySelector("input[name=portee]:checked").value;
  if (portee === "image") return [...sel];
  const out = new Set();
  if (portee === "bloc") {
    const blocs = new Set([...sel].map((k) => lireCle(k).b));
    blocs.forEach((b) => P.blocs[b].cases.forEach((_, i) => out.add(cle(b, i))));
  } else {
    const n = P.grille[0] * P.grille[1];
    sel.forEach((k) => {
      const { b, i } = lireCle(k);
      const debut = Math.floor(i / n) * n;
      for (let j = debut; j < Math.min(debut + n, P.blocs[b].cases.length); j++) out.add(cle(b, j));
    });
  }
  return [...out];
}

function surCases(fn, aussiBloc) {
  const ks = cibles();
  if (!ks.length) return;
  enregistrer((p) => {
    ks.forEach((k) => { const { b, i } = lireCle(k); fn(p.blocs[b].cases[i]); });
    if (aussiBloc && document.querySelector("input[name=portee]:checked").value === "bloc") {
      new Set(ks.map((k) => lireCle(k).b)).forEach((b) => aussiBloc(p.blocs[b]));
    }
  });
}

function appliquerFenetre() {
  const w = parseFloat($("f-w").value), l = parseFloat($("f-l").value);
  if (!(w > 0) || Number.isNaN(l)) { erreur("Fenêtre invalide : W doit être positif."); return; }
  surCases((k) => { k.fenetre = [w, l]; }, (b) => { b.fenetre = [w, l]; });
}

const PAS_PAN = 0.05;
function outil(nom) {
  if (!sel.size) return;
  switch (nom) {
    case "zoom+": return surCases((k) => { k.zoom = Math.min(8, +(k.zoom * 1.25).toFixed(3)); });
    case "zoom-": return surCases((k) => { k.zoom = Math.max(1, +(k.zoom / 1.25).toFixed(3)); if (k.zoom === 1) k.pan = [0, 0]; });
    case "gauche": return surCases((k) => { k.pan[0] = Math.max(-0.5, k.pan[0] - PAS_PAN / k.zoom); });
    case "droite": return surCases((k) => { k.pan[0] = Math.min(0.5, k.pan[0] + PAS_PAN / k.zoom); });
    case "haut": return surCases((k) => { k.pan[1] = Math.max(-0.5, k.pan[1] - PAS_PAN / k.zoom); });
    case "bas": return surCases((k) => { k.pan[1] = Math.min(0.5, k.pan[1] + PAS_PAN / k.zoom); });
    case "retourner": return surCases((k) => { k.retourne = !k.retourne; });
    case "reinit": return surCases((k) => { k.zoom = 1; k.pan = [0, 0]; });
    case "supprimer": return retirer();
    case "prec": return remplacer(-1);
    case "suiv": return remplacer(1);
    case "inserer": return inserer();
  }
}

function retirer() {
  const ks = [...sel].map(lireCle).sort((a, b) => b.b - a.b || b.i - a.i);
  const prochain = ks.length ? ks[ks.length - 1] : null;
  sel = new Set();
  enregistrer((p) => { ks.forEach(({ b, i }) => p.blocs[b].cases.splice(i, 1)); }).then(() => {
    if (prochain && P.blocs[prochain.b] && P.blocs[prochain.b].cases.length) {
      const i = Math.min(prochain.i, P.blocs[prochain.b].cases.length - 1);
      focusCle = cle(prochain.b, i); sel = new Set([focusCle]); rendre();
    }
  });
}

async function remplacer(delta) {
  const ks = [...sel];
  const listes = {};
  for (const k of ks) {
    const { b } = lireCle(k);
    listes[b] = await listeImages(P.blocs[b].series_uid);
  }
  enregistrer((p) => {
    ks.forEach((k) => {
      const { b, i } = lireCle(k);
      const liste = listes[b];
      const case_ = p.blocs[b].cases[i];
      const j = liste.findIndex((x) => x.instance === case_.instance);
      const n = Math.min(liste.length - 1, Math.max(0, j + delta));
      case_.instance = liste[n].instance;
    });
  });
}

async function inserer() {
  const k = focusCle || [...sel][0];
  if (!k) return;
  const { b, i } = lireCle(k);
  const liste = await listeImages(P.blocs[b].series_uid);
  enregistrer((p) => {
    const ref = p.blocs[b].cases[i];
    const j = liste.findIndex((x) => x.instance === ref.instance);
    const n = Math.min(liste.length - 1, j + 1);
    p.blocs[b].cases.splice(i + 1, 0, { ...ref, pan: [...ref.pan], fenetre: [...ref.fenetre], instance: liste[n].instance });
  }).then(() => { focusCle = cle(b, i + 1); sel = new Set([focusCle]); rendre(); });
}

function changerModele(id) {
  enfiler(async () => {
    P = await api(`/api/examens/${enc(UID)}/planches/proposer`, { method: "POST", body: JSON.stringify({ modele_id: id }) });
    sel = new Set(); focusCle = null; erreur(); rendre();
  });
}

function changerSerie(bi, seriesUid) {
  const s = (E.series || []).find((x) => x.series_uid === seriesUid);
  enregistrer((p) => {
    p.blocs[bi].series_uid = seriesUid;
    p.blocs[bi].series_desc = s ? s.description : "";
    p.blocs[bi].cases = [];
  }).then(() => selectionBloc(bi, { mode: "nombre", valeur: 24 }));
}

function ajouterBloc() {
  const s = (E.series || []).find((x) => x.etat !== "scout");
  if (!s) return;
  enregistrer((p) => {
    p.blocs.push({ titre: s.description || "Série", series_uid: s.series_uid, series_desc: s.description || "",
      fenetre: [400, 40], selection: { mode: "nombre", valeur: 12 }, cases: [] });
  }).then(() => selectionBloc(P.blocs.length - 1, { mode: "nombre", valeur: 12 }));
}

function valider() {
  const nom = ($("valideur") && $("valideur").value.trim()) || localStorage.getItem("filming.nom") || "";
  enfiler(async () => {
    P = await api(`/api/examens/${enc(UID)}/planches/valider`,
      { method: "POST", body: JSON.stringify({ utilisateur: nom || "manipulateur", version: P.version }) });
    erreur(); rendre();
  });
}

// ---------------------------------------------------------------- événements
$("grilles").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-g]");
  if (b) { const [c, l] = b.dataset.g.split(",").map(Number); enregistrer((p) => { p.grille = [c, l]; }); }
});
$("g-appliquer").onclick = () => {
  const c = parseInt($("g-col").value, 10), l = parseInt($("g-lig").value, 10);
  if (c >= 1 && c <= 8 && l >= 1 && l <= 10) enregistrer((p) => { p.grille = [c, l]; });
  else erreur("Grille : 1 à 8 colonnes, 1 à 10 lignes.");
};
$("preset").onchange = (ev) => {
  if (!ev.target.value) return;
  const [w, l] = ev.target.value.split(",").map(Number);
  $("f-w").value = w; $("f-l").value = l; appliquerFenetre();
};
$("f-appliquer").onclick = appliquerFenetre;
document.querySelectorAll("[data-outil]").forEach((b) => { b.onclick = () => outil(b.dataset.outil); });
$("ajout-bloc").onclick = ajouterBloc;
$("btn-pdf").onclick = () => window.open(`/api/examens/${enc(UID)}/planches.pdf?t=${Date.now()}`, "_blank");
$("btn-valider").onclick = valider;

$("blocs").addEventListener("click", (ev) => {
  const bloc = ev.target.closest(".bloc");
  if (!bloc) return;
  const bi = Number(bloc.dataset.b);
  if (ev.target.matches("[data-suppr-bloc]")) {
    sel = new Set(); enregistrer((p) => { p.blocs.splice(bi, 1); });
  } else if (ev.target.matches("[data-appl-fen]")) {
    const w = parseFloat(bloc.querySelector("[data-bw]").value), l = parseFloat(bloc.querySelector("[data-bl]").value);
    if (w > 0 && !Number.isNaN(l)) enregistrer((p) => { p.blocs[bi].fenetre = [w, l]; p.blocs[bi].cases.forEach((k) => { k.fenetre = [w, l]; }); });
  } else if (ev.target.matches("[data-appl-sel]")) {
    const n = (sel_) => { const v = parseInt(bloc.querySelector(sel_).value, 10); return Number.isNaN(v) ? null : v; };
    selectionBloc(bi, { mode: bloc.querySelector("[data-mode]").value, valeur: n("[data-valeur]"), debut: n("[data-debut]"), fin: n("[data-fin]") });
  }
});
$("blocs").addEventListener("change", (ev) => {
  const bloc = ev.target.closest(".bloc");
  if (!bloc) return;
  const bi = Number(bloc.dataset.b);
  if (ev.target.matches("[data-titre]")) enregistrer((p) => { p.blocs[bi].titre = ev.target.value.trim() || "Série"; });
  if (ev.target.matches("[data-serie]")) changerSerie(bi, ev.target.value);
  if (ev.target.matches("[data-preset-bloc]") && ev.target.value) {
    const [w, l] = ev.target.value.split(",").map(Number);
    enregistrer((p) => { p.blocs[bi].fenetre = [w, l]; p.blocs[bi].cases.forEach((k) => { k.fenetre = [w, l]; }); });
  }
});

const main = $("pages");
main.addEventListener("click", (ev) => {
  const el = ev.target.closest(".case[data-k]");
  if (!el) return;
  const k = el.dataset.k;
  if (ev.ctrlKey || ev.metaKey) { if (sel.has(k)) sel.delete(k); else sel.add(k); }
  else sel = new Set([k]);
  focusCle = k;
  document.querySelectorAll(".case[data-k]").forEach((c) => c.classList.toggle("sel", sel.has(c.dataset.k)));
  el.focus({ preventScroll: true });
  majOutils();
});

function toutesCles() {
  const out = [];
  P.blocs.forEach((b, bi) => b.cases.forEach((_, i) => out.push(cle(bi, i))));
  return out;
}

main.addEventListener("keydown", (ev) => {
  if (!P) return;
  const ks = toutesCles();
  const pos = focusCle ? ks.indexOf(focusCle) : -1;
  const c = P.grille[0];
  const aller = (n) => {
    if (n < 0 || n >= ks.length) return;
    focusCle = ks[n]; sel = new Set([focusCle]);
    document.querySelectorAll(".case[data-k]").forEach((x) => x.classList.toggle("sel", sel.has(x.dataset.k)));
    const el = document.querySelector(`.case[data-k="${focusCle}"]`);
    if (el) { el.focus(); el.scrollIntoView({ block: "nearest" }); }
    majOutils();
  };
  if (ev.altKey && ev.key.startsWith("Arrow")) {
    ev.preventDefault();
    outil({ ArrowLeft: "gauche", ArrowRight: "droite", ArrowUp: "haut", ArrowDown: "bas" }[ev.key]);
    return;
  }
  switch (ev.key) {
    case "ArrowRight": ev.preventDefault(); aller(pos + 1); break;
    case "ArrowLeft": ev.preventDefault(); aller(pos - 1); break;
    case "ArrowDown": ev.preventDefault(); aller(pos + c); break;
    case "ArrowUp": ev.preventDefault(); aller(pos - c); break;
    case "Delete": case "Backspace": ev.preventDefault(); outil("supprimer"); break;
    case "+": case "=": outil("zoom+"); break;
    case "-": outil("zoom-"); break;
    case "0": outil("reinit"); break;
    case "f": case "F": outil("retourner"); break;
    case "i": case "I": outil("inserer"); break;
    case "PageUp": ev.preventDefault(); outil("prec"); break;
    case "PageDown": ev.preventDefault(); outil("suiv"); break;
  }
});

document.addEventListener("keydown", (ev) => {
  if (ev.target.matches("input, select, textarea")) return;
  if (ev.key === "Escape") {
    if (!sel.size) { location.href = "/"; return; }
    sel = new Set(); focusCle = null;  // 1er Échap : lacher la selection ; 2e : retour aux dossiers
    document.querySelectorAll(".case.sel").forEach((x) => x.classList.remove("sel"));
    majOutils();
  }
  if ((ev.key === "p" || ev.key === "P") && !ev.ctrlKey) $("btn-pdf").click();
});

// Glisser-déposer : réordonner dans une même série
let glisse = null;
main.addEventListener("dragstart", (ev) => {
  const el = ev.target.closest(".case[data-k]");
  if (!el) return;
  glisse = el.dataset.k;
  ev.dataTransfer.effectAllowed = "move";
  ev.dataTransfer.setData("text/plain", glisse);
});
main.addEventListener("dragover", (ev) => {
  const el = ev.target.closest(".case[data-k]");
  if (!el || !glisse || lireCle(el.dataset.k).b !== lireCle(glisse).b) return;
  ev.preventDefault();
  document.querySelectorAll(".case.cible").forEach((x) => x.classList.remove("cible"));
  el.classList.add("cible");
});
main.addEventListener("dragleave", (ev) => {
  const el = ev.target.closest(".case[data-k]");
  if (el) el.classList.remove("cible");
});
main.addEventListener("drop", (ev) => {
  ev.preventDefault();
  const el = ev.target.closest(".case[data-k]");
  document.querySelectorAll(".case.cible").forEach((x) => x.classList.remove("cible"));
  if (!el || !glisse) return;
  const src = lireCle(glisse), dst = lireCle(el.dataset.k);
  glisse = null;
  if (src.b !== dst.b || src.i === dst.i) return;
  enregistrer((p) => {
    const cases = p.blocs[src.b].cases;
    const [k] = cases.splice(src.i, 1);
    cases.splice(dst.i, 0, k);
  }).then(() => { focusCle = cle(dst.b, dst.i); sel = new Set([focusCle]); rendre(); });
});

let attente = null;
window.addEventListener("resize", () => { clearTimeout(attente); attente = setTimeout(dimensionner, 150); });

// ---------------------------------------------------------------- démarrage
async function charger() {
  if (!UID) { erreur("Examen non précisé."); return; }
  E = await api(`/api/examens/${enc(UID)}`);
  MODELES = await api("/api/modeles");
  try {
    P = await api(`/api/examens/${enc(UID)}/planches`);
  } catch (_) {
    if (E.reception !== "terminee") { rendreEntete(); erreur("Réception encore en cours : attendez la fin de l'envoi."); return; }
    P = await api(`/api/examens/${enc(UID)}/planches/proposer`, { method: "POST", body: JSON.stringify({}) });
  }
  // nom du valideur (en attendant les comptes utilisateurs, phase 3)
  const actions = document.querySelector(".actions");
  if (!$("valideur")) {
    const inp = document.createElement("input");
    inp.id = "valideur"; inp.type = "text"; inp.placeholder = "Votre nom"; inp.size = 10;
    inp.setAttribute("aria-label", "Nom de la personne qui valide");
    inp.value = localStorage.getItem("filming.nom") || "";
    inp.onchange = () => localStorage.setItem("filming.nom", inp.value.trim());
    actions.insertBefore(inp, $("btn-valider"));
  }
  rendre();
}

charger().catch((e) => erreur(e.message));
