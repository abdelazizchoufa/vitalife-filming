"use strict";

const $ = (id) => document.getElementById(id);
const uid = new URLSearchParams(location.search).get("uid");
const champs = ["titre", "indication", "technique", "resultats", "conclusion", "medecin"];
let cr = null;
let modifie = false;
let minuterie = null;

// Alertes durables (identite, aucun film) : elles restent affichees meme apres un enregistrement.
let alerteFixe = "";
function message(texte, rouge) {
  if (texte && !rouge) { toastLivret(texte); return; }  // simple information : message qui s'efface seul
  const b = $("bandeau"), t = texte || alerteFixe;
  b.hidden = !t;
  b.className = "bandeau rouge";
  b.innerHTML = t ? `${ic("alerte")}<span>${echapper(t)}</span>` : "";
}

// Parcours du dossier : la meme ligne d'etapes que sur l'accueil.
const suivi = { films: null, imprime: null };
function afficherParcours() {
  const ecrit = cr && ((cr.resultats || "").trim() || (cr.conclusion || "").trim());
  $("parcours").innerHTML = [
    suivi.films == null ? "" : suivi.films ? etape("ok", pl(suivi.films, "film")) : etape("attente", "Pas de film"),
    ecrit ? etape("ok", "Écrit") : etape("attente", "À écrire"),
    ecrit && !(cr.medecin || "").trim() ? etape("alerte", "Sans signature") : "",
    cr && cr.statut === "valide" ? etape("ok", "Validé") : etape(ecrit ? "a-faire" : "attente", "À valider"),
    suivi.imprime == null ? "" : suivi.imprime ? etape("ok", "Imprimé") : etape("attente", "Pas imprimé")].join("");
}

function afficherSource() {
  const s = $("source");
  if (cr && cr.source === "bmvie") {
    s.textContent = `Repris de BMVie le ${new Date(cr.importe_le).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}`;
    s.className = "ok";
  } else if (cr && cr.version) {
    s.textContent = "Écrit dans Filming.";
    s.className = "";
  } else {
    s.textContent = "Le compte rendu apparaîtra ici dès qu'il sera tapé dans BMVie.";
    s.className = "secondaire";
  }
}

async function importerBmvie() {
  if (modifie && !(await enregistrer())) return;
  if (cr && cr.version && !(await demander({ titre: "Remplacer le texte ?", oui: "Remplacer",
    html: "<div>Le texte écrit ici sera remplacé par le compte rendu de BMVie. BMVie ne change pas.</div>" }))) return;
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
  afficherParcours();
  const s = $("statut");
  if (cr && cr.statut === "valide") {
    s.innerHTML = `${ic("coche")}Validé par ${echapper(cr.valide_par || "")}`;
    s.className = "pastille valide";
  } else {
    s.innerHTML = `${ic("faire")}Pas encore validé`;
    s.className = "pastille brouillon";
  }
}

// L'apercu n'est recharge que s'il est visible ; apres une correction du texte, il s'ouvre a la page du compte rendu.
let apercuPerime = false, pageApercu = 1;
async function rafraichirApercu(page) {
  if (page) pageApercu = page;
  const base = `/api/examens/${encodeURIComponent(uid)}/livret.pdf`;
  const t = Date.now();
  $("lien-a4").href = `${base}?mode=lecture&t=${t}`;
  $("lien-a3").href = `${base}?mode=impression&t=${t}`;
  const possible = await afficherPlan();
  if ($("zone-apercu").hidden) { apercuPerime = true; return; }
  apercuPerime = false;
  if (possible) $("cadre").src = `${base}?mode=lecture&t=${t}#toolbar=0&navpanes=0&page=${pageApercu}&view=FitH`;
}

function montrerVolet(images) {
  $("zone-apercu").hidden = images;
  $("zone-compo").hidden = !images;
  for (const [id, actif] of [["volet-apercu", !images], ["volet-images", images]]) {
    $(id).classList.toggle("actif", actif);
    $(id).setAttribute("aria-selected", actif);
  }
  if (!images && apercuPerime) rafraichirApercu();
}
$("volet-apercu").addEventListener("click", () => montrerVolet(false));
$("volet-images").addEventListener("click", () => montrerVolet(true));
$("apercu-vide").addEventListener("click", (ev) => { if (ev.target.closest("button")) montrerVolet(true); });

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
    alerteFixe = `Identité à vérifier avant d'imprimer : ${e.ris_motif}. Comparez la date de naissance du scanner et celle de BMVie.`;
    message("");
  }
  cr = c;
  for (const k of champs) $(k).value = cr[k] || "";
  $("utilisateur").value = localStorage.getItem("filming.utilisateur") || "";
  const n = films.filter((f) => uid.startsWith("ris:") ? (f.ris_id === uid.slice(4) && !f.study_uid) : f.study_uid === uid).length;
  suivi.films = n;
  afficherStatut();
  afficherSource();
  rafraichirApercu();
  chargerCompo();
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
  rafraichirApercu(2);
  return true;
}

for (const k of champs) {
  $(k).addEventListener("input", () => {
    modifie = true;
    $("enregistre").textContent = "Modifié…";
    clearTimeout(minuterie);
    minuterie = setTimeout(enregistrer, 2500);  // enregistrement automatique
  });
}
$("btn-enregistrer").onclick = enregistrer;
$("utilisateur").addEventListener("change", () => localStorage.setItem("filming.utilisateur", $("utilisateur").value.trim()));

$("btn-valider").onclick = async () => {
  const nom = $("utilisateur").value.trim();
  if (!nom) { toastLivret("Écrivez votre nom avant de valider.", true); $("utilisateur").focus(); return; }
  localStorage.setItem("filming.utilisateur", nom);
  if (!(await enregistrer())) return;
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu/valider`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ utilisateur: nom, version: cr.version }),
  });
  if (!r.ok) { message((await r.json()).detail || "Validation impossible.", true); return; }
  cr = await r.json();
  message("");
  toastLivret("Compte rendu validé.");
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
    ? `<button type="button" class="resume" data-tout="${id}" aria-expanded="${tout}">${pl(liste.length, "mot")} à vérifier ${tout ? "▴" : "▾"}</button>` : "";
  z.innerHTML = resume + liste.map((f, i) => `<div class="faute ${f.type} ${tout || (cur >= f.debut && cur <= f.fin) ? "" : "cachee"}">
      <span class="mot">${echapper(f.mot)}</span>
      ${f.suggestions.map((s, j) => (j < 6 && proche(f.mot, s) ? `<button type="button" class="sugg" title="Remplacer par « ${echapper(s)} »" data-champ="${id}" data-i="${i}" data-s="${j}">${echapper(s)}</button>` : "")).filter(Boolean).slice(0, 3).join("") || `<span class="secondaire">Pas de proposition sûre</span>`}
      <span class="espace"></span>
      ${f.type === "orthographe" ? `<button type="button" class="discret" data-champ="${id}" data-i="${i}" data-action="ajouter" title="Le mot est juste : il ne sera plus jamais signalé">Mot correct</button>` : ""}
      <button type="button" class="discret" data-champ="${id}" data-i="${i}" data-action="ignorer" title="Ne plus le signaler pour le moment">Ignorer</button>
      ${f.type === "grammaire" ? `<span class="msg">${echapper(f.message)}</span>` : ""}
    </div>`).join("");
}

// Une proposition trop differente du mot tape (« médio-carpiens » -> « médiocraties ») n'est pas montree.
function proche(a, b) {
  const n = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const x = n(a), y = n(b);
  let l = Array.from({ length: y.length + 1 }, (_, j) => j);
  for (let i = 1; i <= x.length; i++) {
    const m = [i];
    for (let j = 1; j <= y.length; j++) m[j] = Math.min(m[j - 1] + 1, l[j] + 1, l[j - 1] + (x[i - 1] === y[j - 1] ? 0 : 1));
    l = m;
  }
  return l[y.length] <= Math.max(1, Math.floor(Math.max(x.length, y.length) * 0.34));
}

// Total des mots a verifier ; chaque clic amene au suivant.
let positionFaute = -1;
function toutesFautes() { return champs.flatMap((k) => (fautes[k] || []).map((f) => ({ k, f }))); }
function compterFautes() {
  const n = toutesFautes().length;
  $("fautes-total").hidden = !n;
  $("fautes-total").textContent = `${pl(n, "mot")} à vérifier ›`;
}
$("fautes-total").addEventListener("click", () => {
  const l = toutesFautes();
  if (!l.length) return;
  positionFaute = (positionFaute + 1) % l.length;
  const { k, f } = l[positionFaute];
  $(k).focus({ preventScroll: true });
  $(k).setSelectionRange(f.debut, f.fin);
  dessiner(k, fautes[k]);
  const vue = $("fautes-" + k).querySelector(".faute:not(.cachee)") || $(k);
  vue.scrollIntoView({ block: "center" });
});

async function verifier(id) {
  const texte = $(id).value;
  if (!texte.trim()) { fautes[id] = []; dessiner(id, []); compterFautes(); return; }
  try {
    const r = await fetch("/api/corriger", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texte }) });
    if (!r.ok || $(id).value !== texte) return;  // le texte a change entre-temps
    fautes[id] = (await r.json()).filter((f) => !ignores.has(f.mot.toLowerCase()));
    dessiner(id, fautes[id]);
    compterFautes();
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
    if (!r.ok) { toastLivret((await r.json()).detail || "Ajout impossible.", true); return; }
    toastLivret(`« ${f.mot} » est retenu comme mot correct.`);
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
    + `<option value="+">＋ Garder le texte sélectionné comme phrase type</option>`
    + (phrases.length ? `<option value="-">Gérer les phrases types…</option>` : "");
}
async function sauverPhrases() {
  const r = await fetch("/api/phrases", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(phrases) });
  if (r.ok) phrases = await r.json();
  document.querySelectorAll("select[data-phrases]").forEach((s) => { s.innerHTML = optionsPhrases(); });
}
async function gererPhrases() {
  const d = demander({ titre: "Phrases types", oui: "Fermer", non: "Annuler", html: `<div class="liste-phrases"></div>` });
  const zone = document.querySelector(".demande:last-of-type .liste-phrases");
  zone.closest("dialog").querySelector("[data-non]").hidden = true;
  const dessin = () => { zone.innerHTML = phrases.map((p, i) => `<div><span>${echapper(p)}</span><button type="button" class="petit danger" data-suppr-phrase="${i}">Supprimer</button></div>`).join("") || `<p class="vide">Aucune phrase type.</p>`; };
  dessin();
  zone.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-suppr-phrase]");
    if (!b) return;
    phrases.splice(+b.dataset.supprPhrase, 1);
    await sauverPhrases();
    dessin();
  });
  await d;
}
for (const id of ["indication", "technique", "resultats", "conclusion"]) {
  const champ = $(id);
  const barre = document.createElement("div");
  barre.className = "outils-texte";
  barre.innerHTML = `<button type="button" class="g" data-f="gras" title="Gras (Ctrl+B)">G</button>
    <button type="button" class="i" data-f="italique" title="Italique (Ctrl+I)">I</button>
    <button type="button" class="s" data-f="souligne" title="Souligné (Ctrl+U)">S</button>
    <button type="button" data-f="puces" title="Liste à puces" aria-label="Liste à puces">•–</button>
    <button type="button" data-f="maj" title="MAJUSCULES / minuscules sur la sélection">Aa</button>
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
      if (!sel) { toastLivret("Sélectionnez d'abord le texte à garder.", true); return; }
      phrases.push(sel); await sauverPhrases(); message("Phrase type enregistrée.");
    } else if (v === "-") {
      await gererPhrases();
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

let pagesCR = 1;  // un compte rendu long continue sur une 2e page : les images commencent alors page 4
async function afficherPlan() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/livret/plan`).catch(() => null);
  const ok = !!(r && r.ok);
  const plan = ok ? await r.json() : null;
  $("nb-films").textContent = ok ? planEnTexte(plan) : "";
  if (ok && plan.pages_cr !== pagesCR) { pagesCR = plan.pages_cr; if (compo.pages.length) dessinerCompo(); }
  $("imprimer").disabled = !ok;
  $("cadre").hidden = !ok;
  $("apercu-vide").hidden = ok;
  for (const l of ["lien-a4", "lien-a3"]) $(l).hidden = !ok;
  if (!ok) {
    const n = elements().length;
    $("apercu-vide").innerHTML = !r ? "L'application ne répond pas." : n
      ? `Aucune image n'est placée dans le livret.<br><button type="button" class="bouton principal">Placer les images</button>`
      : `Aucune image pour cet examen.<br><span class="secondaire">Le livret apparaîtra ici dès que le scanner enverra les films. S'ils sont déjà arrivés, regardez dans « À classer » sur l'accueil.</span>`;
  }
  return ok;
}

// --- Composition du livret : films du scanner et images Myrian, pages libres ----------
const NOMS_FENETRES = { auto: "Auto (Myrian)", molles: "Parties molles", poumon: "Poumon", os: "Os", cerveau: "Cerveau", foie: "Foie" };
let compo = { pages: [], presets: {}, page: [1746, 2400], fenetres: [], films: [], ajouts: [], corbeille: [] };
let caseActive = null;       // case cliquee, dont les outils sont affiches en haut
let choisie = null;          // image cliquee dans la palette, en attente d'une case
const annulations = [];      // etats precedents des pages (bouton Annuler)

const elements = () => [...compo.films, ...compo.ajouts];
const element = (ref) => elements().find((e) => e.ref === ref) || compo.corbeille.find((e) => e.ref === ref);
// Numero stable (ordre d'arrivee, corbeille comprise) : "Film 2" reste "Film 2" meme si le 1 est retire.
let numeros = {};
function numeroter() {
  numeros = {};
  const tous = [...compo.films, ...compo.ajouts, ...compo.corbeille];
  const films = tous.filter((e) => e.ref.startsWith("f:")).sort((a, b) => (a.recu_le + a.id).localeCompare(b.recu_le + b.id));
  const ajs = tous.filter((e) => e.ref.startsWith("a:")).sort((a, b) => a.id - b.id);
  films.forEach((e, i) => { numeros[e.ref] = `Film ${i + 1}`; });
  ajs.forEach((e, i) => { numeros[e.ref] = `Myrian ${i + 1}`; });
}
const nomElement = (e) => (e ? numeros[e.ref] || "" : "");
function srcVignette(e, reglages = e && e.reglages) {
  if (!e) return "";
  const r = encodeURIComponent(JSON.stringify(reglages || {}));
  return e.ref.startsWith("f:")
    ? (reglages ? `/api/films/${encodeURIComponent(e.id)}/rendu.png?taille=320&r=${r}` : `/api/films/${encodeURIComponent(e.id)}/vignette.png`)
    : `/api/ajouts/${e.id}/vignette.png?fenetre=${e.fenetre}&r=${r}`;
}
const copie = (x) => JSON.parse(JSON.stringify(x));

async function chargerCompo() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/composition`);
  if (!r.ok) return;
  compo = await r.json();
  numeroter();
  dessinerCompo();
  if (!$("apercu-vide").hidden) afficherPlan();
}

let minuterieApercu = null;
function apercuPlusTard() {
  clearTimeout(minuterieApercu);
  minuterieApercu = setTimeout(() => rafraichirApercu(1), 700);
}

async function enregistrerCompo(avant) {
  if (avant) { annulations.push(avant); if (annulations.length > 50) annulations.shift(); }
  $("compo-annuler").disabled = !annulations.length;
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/composition`, {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pages: compo.pages, utilisateur: $("utilisateur").value.trim() }) });
  const j = await r.json();
  if (!r.ok) { message(j.detail || "Enregistrement impossible.", true); await chargerCompo(); return; }
  compo = j;
  numeroter();
  dessinerCompo();
  apercuPlusTard();
}
// Toute modification passe par ici : on garde l'etat d'avant pour pouvoir annuler.
function modifier(fn) {
  const avant = copie(compo.pages);
  fn(compo.pages);
  choisie = null;
  enregistrerCompo(avant);
}

function lignesPreset(cle, refs) {
  const p = copie(compo.presets[cle].lignes);
  let i = 0;
  p.forEach((l) => l.cases.forEach((c) => { c.ref = i < refs.length ? refs[i] : null; i++; }));
  return { lignes: p };
}
const casesDe = (pg) => pg.lignes.flatMap((l) => l.cases);
function presetDe(pg) {
  const forme = JSON.stringify(pg.lignes.map((l) => [l.h.toFixed(3), l.cases.map((c) => c.w.toFixed(3))]));
  return Object.keys(compo.presets).find((k) => JSON.stringify(compo.presets[k].lignes.map((l) =>
    [l.h.toFixed(3), l.cases.map((c) => c.w.toFixed(3))])) === forme) || "";
}

function dessinerCompo() {
  // Numero imprime : la 1re page remplie suit la couverture et le compte rendu ; les pages vides ne sont pas imprimees.
  const numPage = [];
  let np = 2 + pagesCR;
  compo.pages.forEach((pg, i) => { numPage[i] = casesDe(pg).some((c) => c.ref) ? np++ : null; });
  const pagesDe = {};
  compo.pages.forEach((pg, i) => casesDe(pg).forEach((c) => { if (c.ref) (pagesDe[c.ref] = pagesDe[c.ref] || new Set()).add(numPage[i]); }));
  const pa = caseActive && compo.pages[caseActive.i];
  if (!pa || !pa.lignes[caseActive.l] || !pa.lignes[caseActive.l].cases[caseActive.c]) caseActive = null;
  $("zone-compo").classList.toggle("attend-case", !!choisie);
  $("aide-compo").classList.toggle("actif", !!choisie);
  $("aide-compo").innerHTML = choisie ? `<span>${nomElement(element(choisie))} : cliquez maintenant la case où mettre cette image (Échap pour annuler).</span>`
    : caseActive ? outilsCase(compo.pages[caseActive.i], caseActive, numPage[caseActive.i])
    : "<span>Glissez une image dans une page. Cliquez une case pour voir ses outils.</span>";
  $("regler-toutes").hidden = elements().length < 2;
  // Palette : tout ce que l'examen contient
  $("palette").innerHTML = elements().map((e) => {
    const ou = pagesDe[e.ref] ? "Page " + [...pagesDe[e.ref]].join(", ") : "Pas dans le livret";
    return `<div class="vf ${pagesDe[e.ref] ? "" : "exclu"} ${choisie === e.ref ? "choisie" : ""}">
      <img src="${srcVignette(e)}" alt="${nomElement(e)}" draggable="true" tabindex="0" role="button" data-ref="${e.ref}" title="Glisser vers une case, ou cliquer puis cliquer une case">
      <span class="num">${nomElement(e)}${e.reglages ? " · réglé" : ""}</span><span class="ou">${ou}</span>
      ${e.ref.startsWith("a:") ? `<select data-fenetre="${e.ref}" title="Fenêtre (images en niveaux de gris seulement)">${compo.fenetres.map((f) =>
        `<option value="${f}" ${f === e.fenetre ? "selected" : ""}>${NOMS_FENETRES[f] || f}</option>`).join("")}</select>` : ""}
      <div class="cmd"><button type="button" data-ajuster="${e.ref}" title="Luminosité, contraste, rotation, recadrage">Régler</button>
        <button type="button" data-corbeille="${e.ref}" title="Retirer de cet examen (on peut la remettre)" aria-label="Retirer ${nomElement(e)}">${ic("corbeille")}</button></div>
    </div>`;
  }).join("") || `<span class="secondaire">Aucun film ni image Myrian pour cet examen.</span>`;

  const [PL, PH] = compo.page, n = compo.pages.length;
  $("pages-compo").innerHTML = compo.pages.map((pg, i) => {
    let html = "", y = 0;
    pg.lignes.forEach((l, li) => {
      let x = 0;
      l.cases.forEach((c, ci) => {
        const e = c.ref ? element(c.ref) : null;
        html += `<div class="case ${c.ref ? "" : "vide"} ${c.mode === "remplir" ? "remplir" : ""} ${caseActive && caseActive.i === i && caseActive.l === li && caseActive.c === ci ? "active" : ""}" tabindex="0" data-page="${i}" data-l="${li}" data-c="${ci}"
            style="left:${x * 100}%;top:${y * 100}%;width:${c.w * 100}%;height:${l.h * 100}%">
          ${c.ref ? `<img src="${srcVignette(e)}" alt="${nomElement(e)}" draggable="true" data-de="${i},${li},${ci}" title="${nomElement(e)} : cliquez pour voir les outils">` : `<span>Case vide</span>`}
        </div>`;
        if (ci > 0) html += `<div class="sep sep-v" data-page="${i}" data-l="${li}" data-c="${ci}" style="left:${x * 100}%;top:${y * 100}%;height:${l.h * 100}%" title="Tirer pour changer la largeur"></div>`;
        x += c.w;
      });
      if (li > 0) html += `<div class="sep sep-h" data-page="${i}" data-l="${li}" style="top:${y * 100}%" title="Tirer pour changer la hauteur"></div>`;
      y += l.h;
    });
    const pr = presetDe(pg);
    return `<div class="page-aj ${numPage[i] ? "" : "page-vide"}">
      <div class="entete-page">${numPage[i] ? `Page ${numPage[i]}` : "Page vide, pas imprimée"}
        <select data-preset="${i}" aria-label="Découpage de la page"><option value="" ${pr ? "" : "selected"} disabled>Découpage personnalisé</option>${Object.entries(compo.presets).map(([k, v]) =>
          `<option value="${k}" ${k === pr ? "selected" : ""}>${v.libelle}</option>`).join("")}</select></div>
      <div class="feuille" style="aspect-ratio:${PL}/${PH}">${html}</div>
      <div class="cmd">
        <button type="button" data-dep-page="${i}" data-sens="-1" ${i === 0 ? "disabled" : ""} title="Mettre cette page avant la précédente" aria-label="Avancer la page">${ic("retour")}</button>
        <button type="button" data-dup-page="${i}" title="Dupliquer la page">Dupliquer</button>
        <button type="button" data-suppr-page="${i}" title="Supprimer la page (les images restent dans la colonne de gauche)">Supprimer</button>
        <button type="button" data-dep-page="${i}" data-sens="1" ${i === n - 1 ? "disabled" : ""} title="Mettre cette page après la suivante" aria-label="Reculer la page">${ic("suite")}</button>
      </div>
    </div>`;
  }).join("") || `<span class="secondaire">Aucune page d'images : cliquez « Ajouter une page ».</span>`;

  $("corbeille").hidden = !compo.corbeille.length;
  $("nb-corbeille").textContent = compo.corbeille.length;
  $("liste-corbeille").innerHTML = compo.corbeille.map((e) => `<div class="vf exclu">
      <img src="${srcVignette(e)}" alt="">
      <span class="num">${e.ref.startsWith("f:") ? "Film" : "Myrian"}</span>
      <span class="ou">retiré le ${new Date(e.corbeille).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}${e.corbeille_par ? " par " + echapper(e.corbeille_par) : ""}</span>
      <button type="button" data-restaurer="${e.ref}">Remettre</button></div>`).join("");
  $("compo-annuler").disabled = !annulations.length;
}

// --- Actions -----------------------------------------------------------------------
// Outils de la case cliquee, avec des mots plutot que des symboles.
function outilsCase(pg, p, num) {
  const l = pg.lignes[p.l], c = l.cases[p.c], e = c.ref ? element(c.ref) : null;
  const b = (act, icone, mot, aide) => `<button type="button" data-act="${act}" title="${aide}">${ic(icone)}${mot}</button>`;
  return `<div class="outils-case" data-page="${p.i}" data-l="${p.l}" data-c="${p.c}"><strong>${e ? nomElement(e) : "Case vide"}${num ? `, page ${num}` : ""}</strong>
    ${e ? `<button type="button" data-ajuster="${c.ref}" title="Luminosité, contraste, rotation, recadrage">${ic("reglage")}Régler</button>`
      + (c.mode === "remplir" ? b("mode", "remplir", "Image entière", "Montrer toute l'image") : b("mode", "remplir", "Remplir", "Agrandir l'image pour remplir la case (les bords sont coupés)"))
      + b("vider", "fermer", "Enlever", "Enlever l'image de cette case") : ""}
    ${l.cases.length < 6 ? b("col", "colonnes", "Couper en 2", "Ajouter une case à côté") : ""}${pg.lignes.length < 6 ? b("ligne", "lignes", "Ajouter une ligne", "Ajouter une case dessous") : ""}
    ${casesDe(pg).length > 1 ? b("suppr", "corbeille", "Supprimer la case", "Supprimer cette case de la page") : ""}</div>`;
}
function caseDe(el) {
  const c = el.closest(".case, .outils-case");
  return c ? { i: +c.dataset.page, l: +c.dataset.l, c: +c.dataset.c } : null;
}
function placer(ref, p) { modifier((pages) => { pages[p.i].lignes[p.l].cases[p.c].ref = ref; }); }

$("zone-compo").addEventListener("click", async (ev) => {
  const t = ev.target;
  const imP = t.closest("#palette img[data-ref]");
  if (imP) { choisie = choisie === imP.dataset.ref ? null : imP.dataset.ref; dessinerCompo(); return; }
  const aj = t.closest("button[data-ajuster]");
  if (aj) { ouvrirEditeur(aj.dataset.ajuster); return; }
  const co = t.closest("button[data-corbeille]");
  if (co) { await corbeille(co.dataset.corbeille, false); return; }
  const re = t.closest("button[data-restaurer]");
  if (re) { await corbeille(re.dataset.restaurer, true); return; }
  const act = t.closest(".outils-case button[data-act]");
  if (act) {
    const p = caseDe(act);
    modifier((pages) => {
      const pg = pages[p.i], l = pg.lignes[p.l], c = l.cases[p.c];
      if (act.dataset.act === "vider") c.ref = null;
      else if (act.dataset.act === "mode") c.mode = c.mode === "remplir" ? "entier" : "remplir";
      else if (act.dataset.act === "col" && l.cases.length < 6) { c.w /= 2; l.cases.splice(p.c + 1, 0, { w: c.w, ref: null, mode: "entier" }); }
      else if (act.dataset.act === "ligne" && pg.lignes.length < 6) { l.h /= 2; pg.lignes.splice(p.l + 1, 0, { h: l.h, cases: [{ w: 1, ref: null, mode: "entier" }] }); }
      else if (act.dataset.act === "suppr") {
        if (l.cases.length > 1) { const w = c.w; l.cases.splice(p.c, 1); l.cases[Math.max(0, p.c - 1)].w += w; }
        else { const h = l.h; pg.lignes.splice(p.l, 1); pg.lignes[Math.max(0, p.l - 1)].h += h; }
      }
    });
    return;
  }
  const cs = t.closest(".case");
  if (cs && choisie) { placer(choisie, caseDe(cs)); return; }
  if (cs) {
    const p = caseDe(cs), meme = caseActive && caseActive.i === p.i && caseActive.l === p.l && caseActive.c === p.c;
    caseActive = meme ? null : p;
    dessinerCompo();
    return;
  }
  const dep = t.closest("button[data-dep-page]");
  if (dep) {
    const i = +dep.dataset.depPage, j = i + +dep.dataset.sens;
    modifier((pages) => { [pages[i], pages[j]] = [pages[j], pages[i]]; });
    return;
  }
  const dup = t.closest("button[data-dup-page]");
  if (dup) { modifier((pages) => { pages.splice(+dup.dataset.dupPage + 1, 0, copie(pages[+dup.dataset.dupPage])); }); return; }
  const sup = t.closest("button[data-suppr-page]");
  if (sup) modifier((pages) => { pages.splice(+sup.dataset.supprPage, 1); });
});

// Au clavier : Entree = clic sur l'image ou la case ; Echap = abandonner le choix en cours.
$("zone-compo").addEventListener("keydown", (ev) => {
  if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches(".case, img[data-ref]")) {
    ev.preventDefault();
    const sel = ev.target.matches("img") ? `#palette img[data-ref="${ev.target.dataset.ref}"]`
      : `.case[data-page="${ev.target.dataset.page}"][data-l="${ev.target.dataset.l}"][data-c="${ev.target.dataset.c}"]`;
    ev.target.click();
    const n = document.querySelector(sel);
    if (n) n.focus({ preventScroll: true });
  }
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && (choisie || caseActive) && !document.querySelector("dialog[open]")) { choisie = caseActive = null; dessinerCompo(); }
});

$("zone-compo").addEventListener("change", async (ev) => {
  const f = ev.target.closest("select[data-fenetre]");
  if (f) {
    const e = element(f.dataset.fenetre);
    e.fenetre = f.value;
    await enregistrerReglages(e);
    return;
  }
  const pr = ev.target.closest("select[data-preset]");
  if (pr) {
    const i = +pr.dataset.preset;
    const refs = casesDe(compo.pages[i]).map((c) => c.ref).filter(Boolean);
    const place = compo.presets[pr.value].lignes.reduce((n, l) => n + l.cases.length, 0);
    if (refs.length > place) toastLivret(`Pas assez de cases : ${pl(refs.length - place, "image retirée", "images retirées")} de cette page. « Annuler » pour revenir.`, true);
    modifier((pages) => { pages[i] = lignesPreset(pr.value, refs); });
  }
});

$("compo-page-plus").addEventListener("click", () => modifier((pages) => { pages.push(lignesPreset("4", [])); }));
$("compo-annuler").addEventListener("click", () => {
  if (!annulations.length) return;
  if (annulations[annulations.length - 1].reglages) { envoyerReglages(annulations.pop().reglages, false); return; }
  const connus = new Set(elements().map((e) => e.ref));
  compo.pages = annulations.pop();
  compo.pages.forEach((pg) => casesDe(pg).forEach((c) => { if (c.ref && !connus.has(c.ref)) c.ref = null; }));
  enregistrerCompo(null);
});
$("compo-defaut").addEventListener("click", () => modifier((pages) => {
  const nv = compo.films.map((f) => lignesPreset("1", [f.ref]));
  const a = compo.ajouts.map((x) => x.ref);
  for (let k = 0; k < a.length; k += 4) {
    const lot = a.slice(k, k + 4);
    nv.push(lignesPreset({ 1: "1", 2: "2h", 3: "3a", 4: "4" }[lot.length], lot));
  }
  pages.splice(0, pages.length, ...nv);
}));
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z" && !ev.target.closest("textarea, input")) {
    ev.preventDefault();
    $("compo-annuler").click();
  }
});

async function corbeille(ref, restaurer) {
  const e = element(ref);
  if (!e) return;
  const url = ref.startsWith("f:") ? `/api/films/${encodeURIComponent(e.id)}/corbeille` : `/api/ajouts/${e.id}/corbeille`;
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ restaurer, utilisateur: $("utilisateur").value.trim() }) });
  if (!r.ok) { message("Opération impossible.", true); return; }
  message(restaurer ? "Image remise, à la fin du livret." : "Image retirée. Pour la remettre : « Retirées », sous les images.");
  await chargerCompo();
  apercuPlusTard();
}

// Reglages d'une ou plusieurs images : [{ref, reglages}], enregistres ensemble, annulables ensemble.
async function envoyerReglages(images, annulable = true) {
  const connues = images.filter((i) => element(i.ref));
  const avant = connues.map((i) => ({ ref: i.ref, reglages: element(i.ref).reglages || null }));
  const r = connues.length ? await fetch(`/api/examens/${encodeURIComponent(uid)}/reglages`, { method: "PUT",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ images: connues }) }).catch(() => null) : null;
  if (!r || !r.ok) { message("Réglages non enregistrés.", true); await chargerCompo(); $("compo-annuler").disabled = !annulations.length; return; }
  connues.forEach((i) => { element(i.ref).reglages = i.reglages; });
  if (annulable) { annulations.push({ reglages: avant }); if (annulations.length > 50) annulations.shift(); }
  $("compo-annuler").disabled = !annulations.length;
  if (connues.length > 1) toastLivret(annulable ? `${connues.length} images réglées. « Annuler » pour revenir.` : `${connues.length} images remises comme avant.`);
  dessinerCompo();
  apercuPlusTard();
}

async function enregistrerReglages(e) {
  const url = e.ref.startsWith("f:") ? `/api/films/${encodeURIComponent(e.id)}/reglages` : `/api/ajouts/${e.id}/reglages`;
  const r = await fetch(url, { method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reglages: e.reglages, fenetre: e.fenetre }) });
  if (!r.ok) { message("Réglages refusés.", true); await chargerCompo(); return; }
  dessinerCompo();
  apercuPlusTard();
}

// Glisser-deposer : palette -> case (placer), case -> case (echanger), case -> palette (retirer)
$("zone-compo").addEventListener("dragstart", (ev) => {
  const im = ev.target.closest("img[data-ref], img[data-de]");
  if (!im) return;
  ev.dataTransfer.setData("text/plain", im.dataset.ref ? "ref:" + im.dataset.ref : "de:" + im.dataset.de);
});
$("zone-compo").addEventListener("dragover", (ev) => {
  const c = ev.target.closest(".case, #palette");
  if (!c) return;
  ev.preventDefault();
  c.classList.add("survol");
});
$("zone-compo").addEventListener("dragleave", (ev) => { const c = ev.target.closest(".case, #palette"); if (c) c.classList.remove("survol"); });
$("zone-compo").addEventListener("drop", (ev) => {
  const cible = ev.target.closest(".case, #palette");
  if (!cible) return;
  ev.preventDefault();
  cible.classList.remove("survol");
  const d = ev.dataTransfer.getData("text/plain");
  const src = d.startsWith("de:") ? d.slice(3).split(",").map(Number) : null;
  if (cible.id === "palette") {
    if (src) modifier((pages) => { pages[src[0]].lignes[src[1]].cases[src[2]].ref = null; });
    return;
  }
  const p = caseDe(cible);
  if (d.startsWith("ref:")) return placer(d.slice(4), p);
  if (!src) return;
  modifier((pages) => {
    const a = pages[p.i].lignes[p.l].cases[p.c], b = pages[src[0]].lignes[src[1]].cases[src[2]];
    [a.ref, b.ref] = [b.ref, a.ref];
    [a.mode, b.mode] = [b.mode, a.mode];
  });
});

// Traits entre les cases : changer la taille en tirant
$("pages-compo").addEventListener("pointerdown", (ev) => {
  const sep = ev.target.closest(".sep");
  if (!sep) return;
  ev.preventDefault();
  const i = +sep.dataset.page, li = +sep.dataset.l, avant = copie(compo.pages);
  const pg = compo.pages[i];
  const feuille = sep.closest(".feuille").getBoundingClientRect();
  const horiz = sep.classList.contains("sep-h");
  const ci = +sep.dataset.c;
  const MIN = 0.08;
  const bouger = (e) => {
    if (horiz) {
      const a = pg.lignes[li - 1], b = pg.lignes[li];
      const debut = pg.lignes.slice(0, li - 1).reduce((s, l) => s + l.h, 0);
      const pos = Math.min(1, Math.max(0, (e.clientY - feuille.top) / feuille.height));
      const tot = a.h + b.h;
      a.h = Math.min(tot - MIN, Math.max(MIN, pos - debut));
      b.h = tot - a.h;
    } else {
      const l = pg.lignes[li], a = l.cases[ci - 1], b = l.cases[ci];
      const debut = l.cases.slice(0, ci - 1).reduce((s, c) => s + c.w, 0);
      const pos = Math.min(1, Math.max(0, (e.clientX - feuille.left) / feuille.width));
      const tot = a.w + b.w;
      a.w = Math.min(tot - MIN, Math.max(MIN, pos - debut));
      b.w = tot - a.w;
    }
    dessinerCompo();
  };
  const fin = () => {
    window.removeEventListener("pointermove", bouger);
    window.removeEventListener("pointerup", fin);
    enregistrerCompo(avant);
  };
  window.addEventListener("pointermove", bouger);
  window.addEventListener("pointerup", fin);
});

// --- Editeur de reglages (films et images Myrian) : apercu calcule par le serveur -----
let ed = null;
function rendu(sansCadre) {
  const r = encodeURIComponent(JSON.stringify(ed.reglages));
  const e = ed.el, sc = sansCadre ? 1 : 0;
  $("ef-img").src = e.ref.startsWith("f:")
    ? `/api/films/${encodeURIComponent(e.id)}/rendu.png?r=${r}&sans_recadrage=${sc}`
    : `/api/ajouts/${e.id}/vignette.png?fenetre=${e.fenetre}&taille=1100&r=${r}&sans_recadrage=${sc}`;
}
function majCurseurs() {
  const g = ed.reglages;
  $("ef-lum").value = Math.round((g.luminosite || 1) * 100);
  $("ef-con").value = Math.round((g.contraste || 1) * 100);
  $("ef-lum-v").textContent = $("ef-lum").value + " %";
  $("ef-con-v").textContent = $("ef-con").value + " %";
  for (const c of $("ef-liste").querySelectorAll("label")) {  // meme formule que l'image imprimee
    c.querySelector("img").style.filter = c.querySelector("input").checked
      ? `brightness(${g.luminosite || 1}) contrast(${g.contraste || 1})`
      : `brightness(${c.dataset.lum}) contrast(${c.dataset.con})`;
  }
  const n = cochees().length;
  $("ef-ok").textContent = n ? `Appliquer aux ${n + 1} images` : "Appliquer";
  $("ef-toutes").textContent = n && n === $("ef-liste").children.length ? "Aucune" : "Toutes";
}
const cochees = () => [...$("ef-liste").querySelectorAll("input:checked")].map((i) => i.value);
// Luminosite et contraste neutres : rien a enregistrer.
function sansNeutres(g) {
  for (const [k, neutre] of [["luminosite", 1], ["contraste", 1], ["rotation", 0]]) if (!g[k] || g[k] === neutre) delete g[k];
  return Object.keys(g).length ? g : null;
}
function montrerCadre() {
  const rc = ed.reglages.recadrage, rect = $("ef-rect");
  if (!rc || !ed.traceVisible) { rect.hidden = true; return; }
  rect.hidden = false;
  Object.assign(rect.style, { left: rc[0] * 100 + "%", top: rc[1] * 100 + "%",
    width: (rc[2] - rc[0]) * 100 + "%", height: (rc[3] - rc[1]) * 100 + "%" });
}
function ouvrirEditeur(ref, toutes = false) {
  const e = element(ref);
  if (!e) return;
  ed = { el: e, reglages: { ...(e.reglages || {}) }, trace: false, traceVisible: false };
  $("ef-nom").textContent = nomElement(e);
  const autres = elements().filter((x) => x.ref !== ref);
  $("ef-autres").hidden = !autres.length;
  $("ef-liste").innerHTML = autres.map((x) => {
    const { luminosite, contraste, ...reste } = x.reglages || {};
    return `<label class="ef-choix" data-lum="${luminosite || 1}" data-con="${contraste || 1}"><img src="${srcVignette(x, sansNeutres(reste))}" alt="">
      <input type="checkbox" value="${x.ref}" ${toutes ? "checked" : ""}>${nomElement(x)}</label>`;
  }).join("");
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
$("ef-liste").addEventListener("change", majCurseurs);
$("ef-toutes").addEventListener("click", () => {
  const cases = [...$("ef-liste").querySelectorAll("input")], mettre = cases.some((c) => !c.checked);
  cases.forEach((c) => { c.checked = mettre; });
  majCurseurs();
});
$("regler-toutes").addEventListener("click", () => { if (elements().length) ouvrirEditeur(elements()[0].ref, true); });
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
  const { luminosite, contraste } = g;
  const rc = g.recadrage;
  if (rc && (rc[2] - rc[0] < 0.03 || rc[3] - rc[1] < 0.03)) delete g.recadrage;
  // Les autres images gardent leur propre rotation et leur propre cadre.
  const images = [{ ref: ed.el.ref, reglages: sansNeutres(g) },
    ...cochees().map((ref) => ({ ref, reglages: sansNeutres({ ...(element(ref).reglages || {}), luminosite, contraste }) }))];
  $("editeur-film").close();
  envoyerReglages(images);
});

// --- Historique d'impression ---------------------------------------------------------
async function afficherHistorique() {
  const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/impressions`).catch(() => null);
  if (!r || !r.ok) return;
  const l = await r.json();
  suivi.imprime = l.length;
  afficherParcours();
  $("historique").textContent = l.length
    ? `Imprimé le ${new Date(l[0].horodatage).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}${l[0].utilisateur ? " par " + l[0].utilisateur : ""}${l.length > 1 ? ` (${l.length} fois en tout)` : ""}`
    : "Pas encore imprimé";
}

document.addEventListener("livret-imprime", afficherHistorique);

window.addEventListener("beforeunload", (ev) => { if (modifie) { ev.preventDefault(); ev.returnValue = ""; } });
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "s") { ev.preventDefault(); enregistrer(); }
});

charger();

// --- Correction par IA (orthographe et grammaire) --------------------------------
// L'IA propose, le medecin accepte : rien n'est change sans son accord.
const champsIA = { indication: "Indication", technique: "Technique", resultats: "Résultats", conclusion: "Conclusion" };
let propositionsIA = null;

fetch("/api/ia").then((r) => r.json()).then((j) => { $("btn-ia").hidden = !j.disponible; }).catch(() => {});

function differences(avant, apres) {
  // Comparaison mot a mot (plus longue sous-suite commune), pour surligner les changements.
  const a = avant.split(/(\s+)/), b = apres.split(/(\s+)/);
  if (a.length * b.length > 4e6) return `<del>${echapper(avant)}</del><ins>${echapper(apres)}</ins>`;
  const n = a.length, m = b.length;
  const t = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    t[i][j] = a[i] === b[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
  let i = 0, j = 0, html = "";
  while (i < n && j < m) {
    if (a[i] === b[j]) { html += echapper(a[i]); i++; j++; }
    else if (t[i + 1][j] >= t[i][j + 1]) { html += `<del>${echapper(a[i])}</del>`; i++; }
    else { html += `<ins>${echapper(b[j])}</ins>`; j++; }
  }
  while (i < n) html += `<del>${echapper(a[i++])}</del>`;
  while (j < m) html += `<ins>${echapper(b[j++])}</ins>`;
  return html;
}

// Phrases qui ne vont pas ensemble : signalees sur la page, jamais modifiees ni imprimees.
let remarquesIA = [];
function dessinerRemarques() {
  const z = $("ia-remarques");
  z.hidden = !remarquesIA.length;
  z.innerHTML = z.hidden ? "" : `<h3>${pl(remarquesIA.length, "phrase")} à relire par le médecin</h3><ul>` + remarquesIA.map((r, i) =>
    `<li><strong>${echapper(champsIA[r.champ] || "Titre")} : ${echapper(r.probleme)}</strong><q>${echapper(r.extrait)}</q>
     ${r.autre ? `<span class="secondaire">À comparer avec :</span><q>${echapper(r.autre)}</q>` : ""}
     <div class="rangee"><button type="button" class="petit" data-voir="${i}">Voir dans le texte</button>
     <button type="button" class="petit" data-vu="${i}">C'est vu</button></div></li>`).join("") + "</ul>";
}
$("ia-remarques").addEventListener("click", (ev) => {
  const b = ev.target.closest("button");
  if (!b) return;
  if (b.dataset.vu) { remarquesIA.splice(+b.dataset.vu, 1); dessinerRemarques(); return; }
  const r = remarquesIA[+b.dataset.voir], champ = $(r.champ), lignes = champ.value.split("\n");
  // Apres une correction, la phrase a pu changer un peu : on retombe sur son numero de ligne.
  let n = lignes.findIndex((l) => l.trim() === r.extrait);
  if (n < 0) n = Math.min(r.ligne, lignes.length - 1);
  const debut = lignes.slice(0, n).reduce((s, l) => s + l.length + 1, 0);
  champ.scrollIntoView({ block: "center" });
  champ.focus({ preventScroll: true });
  champ.setSelectionRange(debut, debut + lignes[n].length);
});

$("btn-ia").onclick = async () => {
  const b = $("btn-ia");
  const corps = Object.fromEntries(champs.map((k) => [k, $(k).value]));
  corps.utilisateur = $("utilisateur").value.trim();
  b.disabled = true; b.textContent = "L'IA relit…";
  try {
    const r = await fetch(`/api/examens/${encodeURIComponent(uid)}/compte-rendu/ia`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) });
    const j = await r.json();
    if (!r.ok) { message(j.detail || "Correction par IA impossible.", true); return; }
    propositionsIA = j;
    remarquesIA = j.remarques || [];
    dessinerRemarques();
    const aRelire = remarquesIA.length ? ` ${pl(remarquesIA.length, "phrase")} à relire : voyez l'encadré orange.`
      : j.coherence_panne ? ` La logique des phrases n'a pas été vérifiée (${j.coherence_panne}).` : "";
    const modifies = Object.keys(champsIA).filter((k) => j[k] && j[k].modifie);
    const ecartes = Object.keys(champsIA).filter((k) => j[k] && j[k].alerte);
    if (!modifies.length) {
      message((ecartes.length ? `Aucune correction sûre : proposition écartée (${ecartes.map((k) => j[k].alerte).join(", ")}).`
                              : "L'IA n'a trouvé aucune faute.") + aRelire);
      return;
    }
    $("ia-champs").innerHTML = Object.keys(champsIA).filter((k) => j[k] && (j[k].modifie || j[k].alerte)).map((k) => j[k].modifie
      ? `<fieldset><legend><label><input type="checkbox" data-ia="${k}" checked> ${champsIA[k]}</label></legend>
         <div class="ia-diff">${differences(j[k].avant, j[k].apres)}</div>
         ${(j[k].gardees || []).map((g) => `<p class="ia-gardee">${ic("alerte")}<span>Phrase gardée telle quelle : « ${echapper(g.texte)} » (${echapper(g.raison)}). Relisez-la vous-même.</span></p>`).join("")}</fieldset>`
      : `<fieldset><legend>${champsIA[k]}</legend><p class="secondaire">Proposition écartée : ${echapper(j[k].alerte)}. Texte gardé tel quel.</p></fieldset>`).join("");
    $("ia-a-relire").hidden = !aRelire;
    $("ia-a-relire").innerHTML = aRelire ? `${ic("alerte")}<span>${echapper(aRelire.trim())}</span>` : "";
    $("dialogue-ia").showModal();
  } catch (e) {
    message("L'IA ne répond pas (connexion Internet ?).", true);
  } finally { b.disabled = false; b.textContent = "Corriger avec l'IA"; }
};

$("ia-accepter").onclick = async () => {
  const choisis = [...document.querySelectorAll("input[data-ia]:checked")].map((c) => c.dataset.ia);
  if (choisis.length && cr && cr.statut === "valide" && !(await demander({ titre: "Compte rendu déjà validé", oui: "Modifier quand même",
    html: "<div>Le modifier annulera la validation : il faudra le valider à nouveau.</div>" }))) return;
  for (const k of choisis) {
    if ($(k).value !== propositionsIA[k].avant) continue;  // texte retape entre-temps : on n'ecrase pas
    $(k).value = propositionsIA[k].apres;
    modifie = true;
    verifier(k);
  }
  $("dialogue-ia").close();
  if (modifie) { $("enregistre").textContent = "Corrections appliquées…"; enregistrer(); }
};
