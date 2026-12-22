"use strict";

const $ = (id) => document.getElementById(id);
const uid = new URLSearchParams(location.search).get("uid");
const champs = ["titre", "indication", "technique", "resultats", "conclusion", "medecin"];
let cr = null;
let modifie = false;
let minuterie = null;

function message(texte, rouge) {
  const b = $("bandeau");
  b.hidden = !texte;
  b.className = "bandeau " + (rouge ? "rouge" : "orange");
  b.textContent = texte || "";
}

function afficherSource() {
  const s = $("source");
  if (cr && cr.source === "bmvie") {
    s.textContent = `Compte rendu récupéré de BMVie le ${new Date(cr.importe_le).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}`;
    s.className = "ok";
  } else if (cr && cr.version) {
    s.textContent = "Compte rendu saisi dans l'application.";
    s.className = "";
  } else {
    s.textContent = "Pas encore de compte rendu dans BMVie : il apparaîtra ici automatiquement dès qu'il sera tapé.";
    s.className = "secondaire";
  }
}

async function importerBmvie() {
  if (modifie && !(await enregistrer())) return;
  if (cr && cr.version && !confirm("Remplacer le texte actuel par le compte rendu de BMVie ?")) return;
  $("importer").disabled = true;
  try {
    const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu/bmvie`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: cr ? cr.version : null, utilisateur: $("utilisateur").value.trim() }) });
    const j = await r.json();
    if (!r.ok) { message(j.detail || "Récupération impossible.", true); return; }
    cr = j;
    for (const k of champs) $(k).value = cr[k] || "";
    modifie = false;
    afficherStatut(); afficherSource(); rafraichirApercu();
    for (const k of champs) verifier(k);
    message("Compte rendu récupéré de BMVie.");
  } finally { $("importer").disabled = false; }
}
$("importer").addEventListener("click", importerBmvie);

// Si le compte rendu arrive de BMVie pendant que la page est ouverte (et qu'on n'a rien tapé)
setInterval(async () => {
  if (modifie || (cr && cr.version && cr.source !== "bmvie")) return;
  const c = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu`).then((r) => r.json()).catch(() => null);
  if (c && c.version && (!cr || c.version !== cr.version) && !modifie) {
    cr = c;
    for (const k of champs) $(k).value = cr[k] || "";
    afficherStatut(); afficherSource(); rafraichirApercu();
    for (const k of champs) verifier(k);
  }
}, 30000);

function afficherStatut() {
  const s = $("statut");
  if (cr && cr.statut === "valide") {
    s.textContent = `Validé par ${cr.valide_par}`;
    s.className = "pastille valide";
  } else {
    s.textContent = "Brouillon - non validé";
    s.className = "pastille brouillon";
  }
}

function rafraichirApercu() {
  const base = `/api/examens/${encodeURIComponent(uid)}/livret.pdf`;
  const t = Date.now();
  $("cadre").src = `${base}?mode=lecture&t=${t}#view=FitH`;
  $("lien-a4").href = `${base}?mode=lecture&t=${t}`;
  $("lien-a3").href = `${base}?mode=impression&t=${t}`;
}

async function charger() {
  if (!uid) { message("Aucun examen indiqué.", true); return; }
  const [e, c, films] = await Promise.all([
    fetch(`/api/examens/${encodeURIComponent(uid)}`).then((r) => r.ok ? r.json() : null),
    fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu`).then((r) => r.json()),
    fetch("/api/films").then((r) => r.json()),
  ]);
  if (!e) { message("Examen introuvable.", true); return; }
  $("patient").textContent = (e.patient_nom || "Sans nom").replace(/\^/g, " ");
  $("examen").textContent = e.type_examen || e.description || "";
  if ((e.ris_motif || "").includes("vérifier")) {
    message(`Identité à vérifier avant impression : ${e.ris_motif}. Comparez la date de naissance du scanner et celle de BMVie.`, true);
  }
  cr = c;
  for (const k of champs) $(k).value = cr[k] || "";
  $("utilisateur").value = localStorage.getItem("filming.utilisateur") || "";
  const n = films.filter((f) => uid.startsWith("ris:") ? (f.ris_id === uid.slice(4) && !f.study_uid) : f.study_uid === uid).length;
  $("nb-films").textContent = `${n} film(s) du scanner`;
  if (!n) message("Aucun film du scanner n'est rattaché à cet examen : le livret ne peut pas être produit.", true);
  afficherStatut();
  afficherSource();
  rafraichirApercu();
  afficherPlan();
  chargerFilms();
  chargerAjouts();
  afficherHistorique();
  for (const k of champs) verifier(k);
}

async function enregistrer() {
  clearTimeout(minuterie);
  if (!modifie) return true;
  const corps = Object.fromEntries(champs.map((k) => [k, $(k).value]));
  corps.version = cr.version;
  corps.utilisateur = $("utilisateur").value.trim();
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps),
  });
  if (!r.ok) { message((await r.json()).detail || "Enregistrement impossible.", true); return false; }
  cr = await r.json();
  modifie = false;
  $("enregistre").textContent = "Enregistré à " + new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  message("");
  afficherStatut();
  rafraichirApercu();
  return true;
}

for (const k of champs) {
  $(k).addEventListener("input", () => {
    modifie = true;
    $("enregistre").textContent = "Modifications non enregistrées…";
    clearTimeout(minuterie);
    minuterie = setTimeout(enregistrer, 2500);  // enregistrement automatique
  });
}
$("btn-enregistrer").onclick = enregistrer;
$("utilisateur").addEventListener("change", () => localStorage.setItem("filming.utilisateur", $("utilisateur").value.trim()));

$("btn-valider").onclick = async () => {
  const nom = $("utilisateur").value.trim();
  if (!nom) { message("Indiquez votre nom pour valider.", true); $("utilisateur").focus(); return; }
  localStorage.setItem("filming.utilisateur", nom);
  if (!(await enregistrer())) return;
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu/valider`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ utilisateur: nom, version: cr.version }),
  });
  if (!r.ok) { message((await r.json()).detail || "Validation impossible.", true); return; }
  cr = await r.json();
  message("");
  afficherStatut();
  rafraichirApercu();
};

// --- Correcteur francais medical -------------------------------------------------
const ignores = new Set(JSON.parse(sessionStorage.getItem("filming.ignores") || "[]"));
const fautes = {};
const minuteriesCorr = {};

function echapper(t) {
  return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function preparerCorrection(id) {
  const champ = $(id);
  const zone = document.createElement("div");
  zone.className = "zone-corr";
  const calque = document.createElement("div");
  calque.className = "calque" + (champ.tagName === "INPUT" ? " une-ligne" : "");
  calque.setAttribute("aria-hidden", "true");
  champ.parentNode.insertBefore(zone, champ);
  zone.append(calque, champ);
  const liste = document.createElement("div");
  liste.className = "fautes";
  liste.id = "fautes-" + id;
  zone.after(liste);
  champ.spellcheck = false;  // le correcteur medical remplace celui du navigateur
  champ.addEventListener("scroll", () => { calque.scrollTop = champ.scrollTop; calque.scrollLeft = champ.scrollLeft; });
  // la faute sous le curseur s'affiche seule, sur une ligne
  for (const ev of ["click", "keyup"]) champ.addEventListener(ev, () => dessiner(id, fautes[id] || []));
  champ.addEventListener("input", () => {
    dessiner(id, []);
    clearTimeout(minuteriesCorr[id]);
    minuteriesCorr[id] = setTimeout(() => verifier(id), 900);
  });
}

function dessiner(id, liste) {
  const champ = $(id);
  const texte = champ.value;
  const calque = champ.previousElementSibling;
  let html = "", pos = 0;
  for (const f of liste) {
    if (f.debut < pos) continue;
    html += echapper(texte.slice(pos, f.debut)) + `<mark class="${f.type}">${echapper(texte.slice(f.debut, f.fin))}</mark>`;
    pos = f.fin;
  }
  calque.innerHTML = html + echapper(texte.slice(pos)) + "\n";
  calque.scrollTop = champ.scrollTop;
  const z = $("fautes-" + id);
  const tout = z.dataset.tout === "1";
  const cur = champ === document.activeElement ? champ.selectionStart : -1;
  const resume = liste.length
    ? `<button type="button" class="resume" data-tout="${id}">${liste.length} à corriger ${tout ? "▴" : "▾"}</button>` : "";
  z.innerHTML = resume + liste.map((f, i) => `<div class="faute ${f.type} ${tout || (cur >= f.debut && cur <= f.fin) ? "" : "cachee"}">
      <span class="mot">${echapper(f.mot)}</span>
      ${f.suggestions.length ? "→ " + f.suggestions.map((s, j) => `<button class="sugg" data-champ="${id}" data-i="${i}" data-s="${j}">${echapper(s)}</button>`).join("") : `<span class="secondaire">aucune suggestion</span>`}
      <button class="discret" data-champ="${id}" data-i="${i}" data-action="ignorer">Ignorer</button>
      ${f.type === "orthographe" ? `<button class="discret" data-champ="${id}" data-i="${i}" data-action="ajouter" title="Le mot est correct : l'ajouter au dictionnaire médical">Ajouter au dictionnaire</button>` : ""}
      ${f.type === "grammaire" ? `<span class="msg">${echapper(f.message)}</span>` : ""}
    </div>`).join("");
}

async function verifier(id) {
  const texte = $(id).value;
  if (!texte.trim()) { fautes[id] = []; dessiner(id, []); return; }
  try {
    const r = await fetch("/api/corriger", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texte }) });
    if (!r.ok || $(id).value !== texte) return;  // le texte a change entre-temps
    fautes[id] = (await r.json()).filter((f) => !ignores.has(f.mot.toLowerCase()));
    dessiner(id, fautes[id]);
  } catch (e) { /* correcteur indisponible : la saisie reste possible */ }
}

document.addEventListener("click", (ev) => {
  const r = ev.target.closest("button[data-tout]");
  if (!r) return;
  const z = $("fautes-" + r.dataset.tout);
  z.dataset.tout = z.dataset.tout === "1" ? "" : "1";
  dessiner(r.dataset.tout, fautes[r.dataset.tout] || []);
});

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("button[data-champ]");
  if (!b) return;
  const id = b.dataset.champ, f = (fautes[id] || [])[+b.dataset.i];
  if (!f) return;
  const champ = $(id);
  if (b.dataset.action === "ignorer") {
    ignores.add(f.mot.toLowerCase());
    sessionStorage.setItem("filming.ignores", JSON.stringify([...ignores]));
  } else if (b.dataset.action === "ajouter") {
    const r = await fetch("/api/lexique", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mot: f.mot, categorie: "inv", utilisateur: $("utilisateur").value.trim() }) });
    if (!r.ok) { message((await r.json()).detail || "Ajout impossible.", true); return; }
  } else if (champ.value.slice(f.debut, f.fin) === f.mot) {
    const sugg = f.suggestions[+b.dataset.s];
    champ.value = champ.value.slice(0, f.debut) + sugg + champ.value.slice(f.fin);
    champ.dispatchEvent(new Event("input"));
    return;
  }
  for (const k of champs) verifier(k);
});

for (const k of champs) preparerCorrection(k);

// --- Editeur : barre d'outils (gras, italique, souligne, puces, majuscules, phrases types) ---
let phrases = [];
function inserer(champ, texte) {
  champ.focus();
  if (!document.execCommand("insertText", false, texte)) {  // garde Ctrl+Z
    const a = champ.selectionStart, b = champ.selectionEnd;
    champ.setRangeText(texte, a, b, "end");
    champ.dispatchEvent(new Event("input"));
  }
}
function entourer(champ, marque) {
  const a = champ.selectionStart, b = champ.selectionEnd, sel = champ.value.slice(a, b);
  if (sel.startsWith(marque) && sel.endsWith(marque) && sel.length >= 2 * marque.length) {
    inserer(champ, sel.slice(marque.length, -marque.length));
  } else {
    inserer(champ, marque + (sel || "texte") + marque);
    if (!sel) champ.setSelectionRange(a + marque.length, a + marque.length + 5);
  }
}
function puces(champ) {
  const v = champ.value;
  let a = v.lastIndexOf("\n", champ.selectionStart - 1) + 1;
  let b = v.indexOf("\n", champ.selectionEnd); if (b < 0) b = v.length;
  const lignes = v.slice(a, b).split("\n");
  const toutes = lignes.every((l) => l.startsWith("- "));
  champ.setSelectionRange(a, b);
  inserer(champ, lignes.map((l) => toutes ? l.slice(2) : (l.trim() ? "- " + l : l)).join("\n"));
}
function majuscules(champ) {
  const a = champ.selectionStart, b = champ.selectionEnd;
  if (a === b) return;
  const sel = champ.value.slice(a, b);
  inserer(champ, sel === sel.toUpperCase() ? sel.toLowerCase() : sel.toUpperCase());
  champ.setSelectionRange(a, b);
}
function optionsPhrases() {
  return `<option value="">Phrases types…</option>` + phrases.map((p, i) => `<option value="${i}">${echapper(p.length > 70 ? p.slice(0, 70) + "…" : p)}</option>`).join("")
    + `<option value="+">＋ Enregistrer la sélection comme phrase type</option>`
    + (phrases.length ? `<option value="-">✕ Supprimer une phrase type…</option>` : "");
}
async function sauverPhrases() {
  const r = await fetch("/api/phrases", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(phrases) });
  if (r.ok) phrases = await r.json();
  document.querySelectorAll("select[data-phrases]").forEach((s) => { s.innerHTML = optionsPhrases(); });
}
for (const id of ["indication", "technique", "resultats", "conclusion"]) {
  const champ = $(id);
  const barre = document.createElement("div");
  barre.className = "outils-texte";
  barre.innerHTML = `<button type="button" class="g" data-f="gras" title="Gras (Ctrl+B)">G</button>
    <button type="button" class="i" data-f="italique" title="Italique (Ctrl+I)">I</button>
    <button type="button" class="s" data-f="souligne" title="Souligné (Ctrl+U)">S</button>
    <span class="sep"></span>
    <button type="button" data-f="puces" title="Liste à puces">• Liste</button>
    <button type="button" data-f="maj" title="MAJUSCULES / minuscules sur la sélection">Aa</button>
    <span class="sep"></span>
    <select data-phrases title="Insérer une phrase type">${optionsPhrases()}</select>`;
  champ.closest(".zone-corr").before(barre);
  barre.addEventListener("mousedown", (e) => { if (e.target.closest("button")) e.preventDefault(); });  // garde la sélection
  barre.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-f]");
    if (!b) return;
    ({ gras: () => entourer(champ, "**"), italique: () => entourer(champ, "//"), souligne: () => entourer(champ, "__"),
       puces: () => puces(champ), maj: () => majuscules(champ) })[b.dataset.f]();
  });
  barre.querySelector("select").addEventListener("change", async (e) => {
    const v = e.target.value; e.target.value = "";
    if (v === "+") {
      const sel = champ.value.slice(champ.selectionStart, champ.selectionEnd).trim();
      if (!sel) { message("Sélectionnez d'abord le texte à enregistrer comme phrase type.", true); return; }
      phrases.push(sel); await sauverPhrases(); message("Phrase type enregistrée.");
    } else if (v === "-") {
      const n = prompt("Numéro de la phrase à supprimer :\n" + phrases.map((p, i) => `${i + 1}. ${p.slice(0, 60)}`).join("\n"));
      const i = parseInt(n, 10) - 1;
      if (i >= 0 && i < phrases.length) { phrases.splice(i, 1); await sauverPhrases(); }
    } else if (v !== "") {
      inserer(champ, phrases[+v]);
    }
  });
  champ.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    const k = e.key.toLowerCase();
    if (k === "b") { e.preventDefault(); entourer(champ, "**"); }
    else if (k === "i") { e.preventDefault(); entourer(champ, "//"); }
    else if (k === "u") { e.preventDefault(); entourer(champ, "__"); }
  });
}
fetch("/api/phrases").then((r) => r.json()).then((l) => { phrases = l; document.querySelectorAll("select[data-phrases]").forEach((s) => { s.innerHTML = optionsPhrases(); }); });

$("imprimer").addEventListener("click", async () => {
  if (modifie && !(await enregistrer())) return;
  imprimerLivret(uid, $("imprimer"));
});

async function afficherPlan() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/livret/plan`).catch(() => null);
  if (r && r.ok) $("nb-films").textContent = planEnTexte(await r.json());
}

// --- Films du livret : choix, ordre, reglages globaux --------------------------------
let filmsLivret = [];

async function chargerFilms() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/livret/films`);
  if (!r.ok) return;
  filmsLivret = await r.json();
  dessinerFilms();
}

function dessinerFilms() {
  let n = 2;
  $("bande-films").innerHTML = filmsLivret.map((f, i) => {
    const page = f.exclu ? "retiré" : `page ${++n}`;
    const regle = f.reglages && Object.keys(f.reglages).length;
    return `<div class="vf ${f.exclu ? "exclu" : ""} ${regle ? "regle" : ""}">
      <img src="/api/films/${encodeURIComponent(f.id)}/vignette.png" alt="Film ${i + 1}" data-ajuster="${i}" title="Cliquer pour ajuster">
      <div class="cmd">
        <button type="button" data-film="${i}" data-dep="-1" ${i === 0 ? "disabled" : ""} title="Avancer">◀</button>
        <label title="Garder dans le livret"><input type="checkbox" data-film="${i}" data-garder ${f.exclu ? "" : "checked"}></label>
        <button type="button" data-film="${i}" data-dep="1" ${i === filmsLivret.length - 1 ? "disabled" : ""} title="Reculer">▶</button>
      </div>
      <span class="num">${page}</span>${regle ? `<span class="secondaire">ajusté</span>` : ""}
    </div>`;
  }).join("") || `<span class="secondaire">Aucun film reçu pour ce patient.</span>`;
}

async function enregistrerFilms() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/livret/films`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ films: filmsLivret, utilisateur: $("utilisateur").value.trim() }) });
  const j = await r.json();
  if (!r.ok) { message(j.detail || "Enregistrement impossible.", true); await chargerFilms(); return; }
  filmsLivret = j;
  dessinerFilms();
  rafraichirApercu();
  afficherPlan();
}

$("bande-films").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-dep]");
  if (b) {
    const i = +b.dataset.film, j = i + +b.dataset.dep;
    [filmsLivret[i], filmsLivret[j]] = [filmsLivret[j], filmsLivret[i]];
    enregistrerFilms();
    return;
  }
  const img = ev.target.closest("img[data-ajuster]");
  if (img) ouvrirEditeur(+img.dataset.ajuster);
});
$("bande-films").addEventListener("change", (ev) => {
  const c = ev.target.closest("input[data-garder]");
  if (!c) return;
  filmsLivret[+c.dataset.film].exclu = !c.checked;
  enregistrerFilms();
});

// --- Images Myrian : mise en page libre (decoupage, placement, centrage) -------------
const NOMS_FENETRES = { auto: "Auto (Myrian)", molles: "Parties molles", poumon: "Poumon", os: "Os", cerveau: "Cerveau", foie: "Foie" };
let ajouts = { images: [], mise: { placement: "avant", pages: [] }, fenetres: [], dispositions: {}, page: [1746, 2400] };
let choisie = null; // image cliquee dans la palette, en attente d'une case

async function chargerAjouts() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/ajouts`);
  if (!r.ok) return;
  ajouts = await r.json();
  dessinerAjouts();
}

const vignette = (id) => {
  const a = ajouts.images.find((x) => x.id === id);
  return a ? `/api/ajouts/${id}/vignette.png?fenetre=${a.fenetre}&r=${encodeURIComponent(JSON.stringify(a.reglages || {}))}` : "";
};

function dessinerAjouts() {
  $("zone-ajouts").hidden = !ajouts.images.length;
  $("ajouts-placement").value = ajouts.mise.placement;
  const usage = {};
  ajouts.mise.pages.forEach((pg) => pg.cases.forEach((c) => { if (c != null) usage[c] = (usage[c] || 0) + 1; }));
  $("bande-ajouts").innerHTML = ajouts.images.map((a) => `<div class="vf ${usage[a.id] ? "" : "exclu"} ${choisie === a.id ? "choisie" : ""}">
      <img src="${vignette(a.id)}" alt="Image Myrian" draggable="true" data-img="${a.id}" title="Glisser vers une case, ou cliquer puis cliquer une case">
      <select data-aj="${a.id}" data-fenetre title="Fenêtre (images en niveaux de gris seulement)">${ajouts.fenetres.map((f) =>
        `<option value="${f}" ${f === a.fenetre ? "selected" : ""}>${NOMS_FENETRES[f] || f}</option>`).join("")}</select>
      <button type="button" data-ajuster-aj="${a.id}" title="Luminosité, contraste, rotation, recadrage">Ajuster${a.reglages ? " ✓" : ""}</button>
      <span class="num">${usage[a.id] ? "placée" : "non imprimée"}</span>
    </div>`).join("");
  const [PL, PH] = ajouts.page, n = ajouts.mise.pages.length;
  $("pages-ajouts").innerHTML = ajouts.mise.pages.map((pg, i) => {
    const d = ajouts.dispositions[pg.disposition];
    const cases = d.cases.map(([x, y, w, h], k) => {
      const id = pg.cases[k];
      return `<div class="case ${id == null ? "vide" : ""}" data-page="${i}" data-case="${k}"
          style="left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%">
        ${id == null ? `<span>${k + 1}</span>` : `<img src="${vignette(id)}" alt="" draggable="true" data-de-page="${i}" data-de-case="${k}">
          <button type="button" class="vider" data-page="${i}" data-case="${k}" title="Retirer de la case">×</button>`}
      </div>`;
    }).join("");
    return `<div class="page-aj">
      <div class="entete-page">Page Myrian ${i + 1}
        <select data-dispo="${i}">${Object.entries(ajouts.dispositions).map(([k, v]) =>
          `<option value="${k}" ${k === pg.disposition ? "selected" : ""}>${v.libelle}</option>`).join("")}</select></div>
      <div class="feuille" style="aspect-ratio:${PL}/${PH}">${cases}</div>
      <div class="cmd">
        <button type="button" data-dep-page="${i}" data-sens="-1" ${i === 0 ? "disabled" : ""} title="Page avant">◀</button>
        <button type="button" data-suppr-page="${i}" title="Supprimer la page">Supprimer</button>
        <button type="button" data-dep-page="${i}" data-sens="1" ${i === n - 1 ? "disabled" : ""} title="Page après">▶</button>
      </div>
    </div>`;
  }).join("") || `<span class="secondaire">Aucune page : cliquez « + Ajouter une page ».</span>`;
}

async function enregistrerAjouts() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/ajouts`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ images: ajouts.images, utilisateur: $("utilisateur").value.trim(),
      mise: { placement: $("ajouts-placement").value, pages: ajouts.mise.pages } }) });
  const j = await r.json();
  if (!r.ok) { message(j.detail || "Enregistrement impossible.", true); await chargerAjouts(); return; }
  ajouts = j;
  dessinerAjouts();
  rafraichirApercu();
  afficherPlan();
}

function placer(id, page, k) {
  ajouts.mise.pages[page].cases[k] = id;
  choisie = null;
  enregistrerAjouts();
}

function changerDispo(i, d) {
  const pg = ajouts.mise.pages[i];
  const gardees = pg.cases.filter((c) => c != null);
  const n = ajouts.dispositions[d].cases.length;
  pg.disposition = d;
  pg.cases = Array.from({ length: n }, (_, k) => (k < gardees.length ? gardees[k] : null));
  if (gardees.length > n) message(`${gardees.length - n} image(s) retirée(s) de cette page (pas assez de cases).`, true);
  enregistrerAjouts();
}

// Glisser-deposer : depuis la palette, ou d'une case vers une autre (echange)
$("zone-ajouts").addEventListener("dragstart", (ev) => {
  const im = ev.target.closest("img[data-img], img[data-de-page]");
  if (!im) return;
  ev.dataTransfer.setData("text/plain", JSON.stringify(im.dataset.img ? { id: +im.dataset.img }
    : { page: +im.dataset.dePage, k: +im.dataset.deCase }));
});
$("pages-ajouts").addEventListener("dragover", (ev) => { if (ev.target.closest(".case")) { ev.preventDefault(); ev.target.closest(".case").classList.add("survol"); } });
$("pages-ajouts").addEventListener("dragleave", (ev) => { const c = ev.target.closest(".case"); if (c) c.classList.remove("survol"); });
$("pages-ajouts").addEventListener("drop", (ev) => {
  const c = ev.target.closest(".case");
  if (!c) return;
  ev.preventDefault();
  let src; try { src = JSON.parse(ev.dataTransfer.getData("text/plain")); } catch { return; }
  const i = +c.dataset.page, k = +c.dataset.case;
  if (src.id != null) return placer(src.id, i, k);
  const pages = ajouts.mise.pages;
  [pages[i].cases[k], pages[src.page].cases[src.k]] = [pages[src.page].cases[src.k], pages[i].cases[k]];
  enregistrerAjouts();
});

$("zone-ajouts").addEventListener("click", (ev) => {
  const aj = ev.target.closest("button[data-ajuster-aj]");
  if (aj) { ouvrirEditeurAjout(+aj.dataset.ajusterAj); return; }
  const im = ev.target.closest("img[data-img]");
  if (im) { choisie = choisie === +im.dataset.img ? null : +im.dataset.img; dessinerAjouts(); return; }
  const v = ev.target.closest("button.vider");
  if (v) { ajouts.mise.pages[+v.dataset.page].cases[+v.dataset.case] = null; enregistrerAjouts(); return; }
  const c = ev.target.closest(".case");
  if (c && choisie != null) { placer(choisie, +c.dataset.page, +c.dataset.case); return; }
  const dep = ev.target.closest("button[data-dep-page]");
  if (dep) {
    const i = +dep.dataset.depPage, j = i + +dep.dataset.sens, p = ajouts.mise.pages;
    [p[i], p[j]] = [p[j], p[i]];
    enregistrerAjouts(); return;
  }
  const sup = ev.target.closest("button[data-suppr-page]");
  if (sup) { ajouts.mise.pages.splice(+sup.dataset.supprPage, 1); enregistrerAjouts(); }
});
$("zone-ajouts").addEventListener("change", (ev) => {
  const f = ev.target.closest("select[data-fenetre]");
  if (f) { ajouts.images.find((a) => a.id === +f.dataset.aj).fenetre = f.value; enregistrerAjouts(); return; }
  const d = ev.target.closest("select[data-dispo]");
  if (d) changerDispo(+d.dataset.dispo, d.value);
});
$("ajouts-placement").addEventListener("change", enregistrerAjouts);
$("ajouts-page-plus").addEventListener("click", () => {
  ajouts.mise.pages.push({ disposition: "4", cases: [null, null, null, null] });
  enregistrerAjouts();
});

// Editeur : apercu calcule par le serveur avec les memes formules que le livret
let ed = null;
function rendu(sansCadre) {
  const r = encodeURIComponent(JSON.stringify(ed.reglages));
  $("ef-img").src = ed.ajout
    ? `/api/ajouts/${ed.ajout.id}/vignette.png?fenetre=${ed.ajout.fenetre}&taille=1100&r=${r}&sans_recadrage=${sansCadre ? 1 : 0}`
    : `/api/films/${encodeURIComponent(ed.film.id)}/rendu.png?r=${r}&sans_recadrage=${sansCadre ? 1 : 0}`;
}
function majCurseurs() {
  const g = ed.reglages;
  $("ef-lum").value = Math.round((g.luminosite || 1) * 100);
  $("ef-con").value = Math.round((g.contraste || 1) * 100);
  $("ef-lum-v").textContent = $("ef-lum").value + " %";
  $("ef-con-v").textContent = $("ef-con").value + " %";
}
function montrerCadre() {
  const rc = ed.reglages.recadrage, rect = $("ef-rect");
  if (!rc || !ed.traceVisible) { rect.hidden = true; return; }
  rect.hidden = false;
  Object.assign(rect.style, { left: rc[0] * 100 + "%", top: rc[1] * 100 + "%",
    width: (rc[2] - rc[0]) * 100 + "%", height: (rc[3] - rc[1]) * 100 + "%" });
}
function ouvrirEditeur(i) {
  ed = { i, film: filmsLivret[i], reglages: { ...(filmsLivret[i].reglages || {}) }, trace: false, traceVisible: false };
  ouvrirDialogue();
}
function ouvrirEditeurAjout(id) {
  const a = ajouts.images.find((x) => x.id === id);
  if (!a) return;
  ed = { ajout: a, reglages: { ...(a.reglages || {}) }, trace: false, traceVisible: false };
  ouvrirDialogue();
}
function ouvrirDialogue() {
  majCurseurs();
  $("ef-aide").hidden = true;
  rendu(false);
  montrerCadre();
  $("editeur-film").showModal();
}
let minuterieRendu = null;
function changer(cle, v) {
  ed.reglages[cle] = v;
  majCurseurs();
  clearTimeout(minuterieRendu);
  minuterieRendu = setTimeout(() => rendu(ed.traceVisible), 250);
}
$("ef-lum").addEventListener("input", (e) => changer("luminosite", e.target.value / 100));
$("ef-con").addEventListener("input", (e) => changer("contraste", e.target.value / 100));
function tourner(q) {
  ed.reglages.rotation = (((ed.reglages.rotation || 0) + q) % 360 + 360) % 360;
  delete ed.reglages.recadrage;  // le cadre est defini dans l'image tournee
  ed.traceVisible = false; montrerCadre();
  rendu(false);
}
$("ef-gauche").addEventListener("click", () => tourner(-90));
$("ef-droite").addEventListener("click", () => tourner(90));
$("ef-recadrer").addEventListener("click", () => {
  ed.trace = true; ed.traceVisible = true; $("ef-aide").hidden = false;
  rendu(true); montrerCadre();
});
$("ef-sans-cadre").addEventListener("click", () => {
  delete ed.reglages.recadrage; ed.trace = false; ed.traceVisible = false;
  $("ef-aide").hidden = true; montrerCadre(); rendu(false);
});
$("ef-reinit").addEventListener("click", () => {
  ed.reglages = {}; ed.traceVisible = false; majCurseurs(); montrerCadre(); rendu(false);
});
$("ef-cadre").addEventListener("pointerdown", (ev) => {
  if (!ed || !ed.trace) return;
  const b = $("ef-img").getBoundingClientRect();
  const pos = (e) => [Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (e.clientY - b.top) / b.height))];
  const d = pos(ev);
  const bouger = (e) => {
    const p = pos(e);
    ed.reglages.recadrage = [Math.min(d[0], p[0]), Math.min(d[1], p[1]), Math.max(d[0], p[0]), Math.max(d[1], p[1])];
    montrerCadre();
  };
  const fin = () => { window.removeEventListener("pointermove", bouger); window.removeEventListener("pointerup", fin); };
  window.addEventListener("pointermove", bouger);
  window.addEventListener("pointerup", fin);
  ev.preventDefault();
});
$("ef-ok").addEventListener("click", () => {
  const g = ed.reglages;
  for (const [k, neutre] of [["luminosite", 1], ["contraste", 1], ["rotation", 0]]) if (!g[k] || g[k] === neutre) delete g[k];
  const rc = g.recadrage;
  if (rc && (rc[2] - rc[0] < 0.03 || rc[3] - rc[1] < 0.03)) delete g.recadrage;
  const final = Object.keys(g).length ? g : null;
  $("editeur-film").close();
  if (ed.ajout) { ed.ajout.reglages = final; enregistrerAjouts(); return; }
  filmsLivret[ed.i].reglages = final;
  enregistrerFilms();
});

// --- Historique d'impression ---------------------------------------------------------
async function afficherHistorique() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/impressions`).catch(() => null);
  if (!r || !r.ok) return;
  const l = await r.json();
  $("historique").innerHTML = l.length
    ? "Déjà imprimé : " + l.slice(0, 3).map((x) => `${new Date(x.horodatage).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}${x.utilisateur ? " par " + echapper(x.utilisateur) : ""} (${echapper(x.detail || "")})`).join(" · ")
      + (l.length > 3 ? ` · et ${l.length - 3} autre(s)` : "") + ` <button type="button" data-imprimer-livret="${echapper(uid)}">Réimprimer</button>`
    : "Pas encore imprimé.";
}

document.addEventListener("livret-imprime", afficherHistorique);

window.addEventListener("beforeunload", (ev) => { if (modifie) { ev.preventDefault(); ev.returnValue = ""; } });
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "s") { ev.preventDefault(); enregistrer(); }
});

charger();
