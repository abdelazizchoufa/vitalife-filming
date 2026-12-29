// Partage par toutes les pages : taille du texte, mode sombre, icones, fenetres de confirmation, messages.
"use strict";

const ICONES = {
  coche: '<circle cx="10" cy="10" r="7.5"/><path d="m6.6 10.3 2.3 2.3 4.6-5"/>',
  attente: '<circle cx="10" cy="10" r="7.5" stroke-dasharray="2.6 3.2"/>',
  faire: '<circle cx="10" cy="10" r="7.5"/><path d="M7 10h6m-2.4-2.6L13 10l-2.4 2.6"/>',
  alerte: '<path d="M10 3 18 16.5H2z"/><path d="M10 8v4"/><path d="M10 14.2v.1"/>',
  imprimer: '<path d="M5.5 7.5v-5h9v5"/><rect x="2.5" y="7.5" width="15" height="6.5" rx="1.5"/><path d="M5.5 11.5h9v6h-9z"/>',
  chercher: '<circle cx="8.7" cy="8.7" r="5.7"/><path d="m13 13 4.5 4.5"/>',
  retour: '<path d="M12.5 4 6.5 10l6 6"/>', suite: '<path d="m7.5 4 6 6-6 6"/>',
  fermer: '<path d="m4.5 4.5 11 11m0-11-11 11"/>', plus: '<path d="M10 3.5v13M3.5 10h13"/>',
  annuler: '<path d="M7 4 3.5 7.5 7 11"/><path d="M3.5 7.5H12a4.5 4.5 0 0 1 0 9H8"/>',
  corbeille: '<path d="M3.5 5.5h13M8 5.5v-3h4v3M5 5.5l.8 12h8.4l.8-12M8.4 9v5M11.6 9v5"/>',
  reglage: '<path d="M3 6h7m4 0h3M3 14h3m4 0h7"/><circle cx="12" cy="6" r="2"/><circle cx="8" cy="14" r="2"/>',
  gauche: '<path d="M4 8.5A6.5 6.5 0 1 1 3.8 12"/><path d="M3.5 4v4.5H8"/>', droite: '<path d="M16 8.5A6.5 6.5 0 1 0 16.2 12"/><path d="M16.5 4v4.5H12"/>',
  lune: '<path d="M16.5 12A7 7 0 0 1 8 3.5 7 7 0 1 0 16.5 12z"/>', soleil: '<circle cx="10" cy="10" r="3.5"/><path d="M10 2v1.5m0 13V18M2 10h1.5m13 0H18M4.300 4.300l1.100 1.100m9.200 9.200 1.100 1.100m0-11.400-1.100 1.100m-9.200 9.200-1.100 1.100"/>',
  moins: '<path d="M3.5 10h13"/>', miroir: '<path d="M10 3v14" stroke-dasharray="2 2.4"/><path d="M7.5 5.5v9H2.5zM12.5 5.5v9h5z"/>',
  "f-gauche": '<path d="M16 10H4m5-5-5 5 5 5"/>', "f-droite": '<path d="M4 10h12m-5-5 5 5-5 5"/>',
  "f-haut": '<path d="M10 16V4M5 9l5-5 5 5"/>', "f-bas": '<path d="M10 4v12m-5-5 5 5 5-5"/>',
  colonnes: '<rect x="2.5" y="4" width="15" height="12" rx="1.5"/><path d="M10 4v12"/>', lignes: '<rect x="2.5" y="4" width="15" height="12" rx="1.5"/><path d="M2.5 10h15"/>',
  remplir: '<path d="M12 3h5v5M17 3l-5.5 5.5M8 17H3v-5M3 17l5.5-5.5"/>', ouvrir: '<path d="M11.5 3H17v5.5M17 3l-7.5 7.5M8.5 4.5H4a1 1 0 0 0-1 1V16a1 1 0 0 0 1 1h10.5a1 1 0 0 0 1-1v-4.5"/>',
};
function ic(nom) { return `<svg class="ic" viewBox="0 0 20 20" aria-hidden="true">${ICONES[nom] || ""}</svg>`; }
function pl(n, mot, mots) { return `${n} ${n > 1 ? mots || mot + "s" : mot}`; }
function surete(v) { return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

// Une etape du parcours : ok | a-faire | attente | alerte
const IC_ETAPE = { ok: "coche", "a-faire": "faire", attente: "attente", alerte: "alerte" };
function etape(etat, mot, titre) { return `<span class="etape ${etat}"${titre ? ` title="${surete(titre)}"` : ""}>${ic(IC_ETAPE[etat])}${surete(mot)}</span>`; }

// Ne redessine que si quelque chose a change : pas de bouton qui bouge sous la souris, le focus reste en place.
function poser(el, html) {
  if (el._html === html) return false;
  const f = el.contains(document.activeElement) ? document.activeElement : null;
  const a = f && [...f.attributes].find((x) => x.name.startsWith("data-") && x.value), l = f && f.closest("[data-ouvrir]");
  const cle = a ? `[${a.name}="${CSS.escape(a.value)}"]` : l && l !== f ? `[data-ouvrir="${CSS.escape(l.dataset.ouvrir)}"] ${f.classList.contains("nom") ? "a.nom" : "a.bouton"}` : "";
  const y = el.scrollTop;
  el._html = html;
  el.innerHTML = html;
  el.scrollTop = y;
  if (cle) { const n = el.querySelector(cle); if (n) n.focus({ preventScroll: true }); }
  return true;
}

// --- Taille du texte et mode sombre (gardes sur ce PC) ---
const racine = document.documentElement;
function appliquerAffichage() {
  racine.dataset.taille = localStorage.getItem("filming.taille") || "1";
  racine.dataset.theme = localStorage.getItem("filming.theme") || "clair";
}
appliquerAffichage();
function boutonsAffichage() {
  const zone = document.querySelector(".affichage");
  if (!zone) return;
  const t = +racine.dataset.taille, sombre = racine.dataset.theme === "sombre";
  zone.innerHTML = `<button type="button" data-taille="-1" title="Texte plus petit" aria-label="Texte plus petit" ${t <= 1 ? "disabled" : ""}>A−</button>
    <button type="button" data-taille="1" title="Texte plus grand" aria-label="Texte plus grand" ${t >= 3 ? "disabled" : ""}>A+</button>
    <button type="button" data-theme title="${sombre ? "Mode clair" : "Mode sombre, pour la salle"}" aria-label="${sombre ? "Mode clair" : "Mode sombre"}">${ic(sombre ? "soleil" : "lune")}</button>`;
}

// --- Fenetre de confirmation : demander({titre, html, oui, non}) -> true / false ---
function demander({ titre, html = "", oui = "Continuer", non = "Annuler", prudent = false }) {
  return new Promise((fin) => {
    const d = document.createElement("dialog");
    d.className = "demande";
    d.innerHTML = `<h2>${surete(titre)}</h2><div class="corps">${html}</div>
      <div class="bas-fenetre"><button type="button" data-non>${surete(non)}</button><button type="button" class="principal" data-oui>${oui}</button></div>`;
    let rep = false;
    d.addEventListener("click", (ev) => {
      if (ev.target.closest("[data-oui]")) { rep = true; d.close(); }
      else if (ev.target.closest("[data-non]")) d.close();
    });
    d.addEventListener("close", () => { d.remove(); fin(rep); });
    document.body.append(d);
    d.showModal();
    d.querySelector(prudent ? "[data-non]" : "[data-oui]").focus();  // en cas d'alerte, « Entree » n'imprime pas
  });
}

function toastLivret(texte, erreur) {
  let t = document.getElementById("toast-livret");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast-livret";
    t.setAttribute("role", "status");
  }
  (document.querySelector("dialog[open]") || document.body).append(t);  // visible aussi au-dessus d'une fenetre
  t.className = erreur ? "erreur" : "";
  t.innerHTML = ic(erreur ? "alerte" : "coche") + `<span>${surete(texte)}</span>`;
  t.hidden = false;
  clearTimeout(t._m);
  t._m = setTimeout(() => { t.hidden = true; }, erreur ? 12000 : 7000);
}

document.addEventListener("DOMContentLoaded", () => {
  boutonsAffichage();
  document.querySelectorAll("[data-ic]").forEach((e) => { e.outerHTML = ic(e.dataset.ic); });
  document.querySelector(".affichage")?.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.taille) localStorage.setItem("filming.taille", String(Math.min(3, Math.max(1, +racine.dataset.taille + +b.dataset.taille))));
    else localStorage.setItem("filming.theme", racine.dataset.theme === "sombre" ? "clair" : "sombre");
    appliquerAffichage(); boutonsAffichage();
  });
});
