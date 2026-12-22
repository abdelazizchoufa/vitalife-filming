// Impression directe du livret depuis n'importe quel ecran (dossier patient ou compte rendu).
"use strict";

function planEnTexte(p) {
  const blanches = p.blanches ? `${p.blanches} page(s) blanche(s) avant le dos` : "aucune page blanche";
  const ajouts = p.ajouts ? ` et ${p.ajouts} image(s) Myrian` : "";
  const oublies = (p.films_total || 0) - p.films + (p.ajouts_total || 0) - (p.ajouts || 0);
  const reste = oublies > 0 ? ` — ${oublies} non imprimé(s)` : "";
  return `${p.pages} pages : couverture, compte rendu, ${p.pages_images} page(s) d'images (${p.films} film(s)${ajouts}), ${blanches}, dos — ${p.feuilles} feuille(s) A3 recto-verso${reste}`;
}

function toastLivret(texte, erreur) {
  let t = document.getElementById("toast-livret");
  if (!t) {
    t = document.createElement("div");
    t.id = "toast-livret";
    t.style.cssText = "position:fixed;right:1rem;bottom:1rem;max-width:30rem;padding:.7rem 1rem;border-radius:8px;"
      + "box-shadow:0 4px 16px #0003;z-index:99;font-size:.95rem";
    document.body.append(t);
  }
  t.style.background = erreur ? "#fdecea" : "#e8f5e9";
  t.style.color = erreur ? "#b71c1c" : "#1b5e20";
  t.textContent = texte;
  t.hidden = false;
  clearTimeout(t._m);
  t._m = setTimeout(() => { t.hidden = true; }, 9000);
}

async function imprimerLivret(uid, bouton) {
  const u = encodeURIComponent(uid);
  const r = await fetch(`/api/examens/${u}/livret/plan`);
  const p = await r.json();
  if (!r.ok) { toastLivret(p.detail || "Livret impossible.", true); return; }
  const alertes = [];
  if (!p.compte_rendu) alertes.push("⚠ Le compte rendu est vide.");
  if (p.alerte_identite) alertes.push("⚠ IDENTITÉ À VÉRIFIER : " + p.alerte_identite + ".");
  if (!p.signature) alertes.push("⚠ Pas de médecin signataire.");
  if (!p.valide) alertes.push("Compte rendu non validé.");
  if (!confirm(`Imprimer le livret sur la Konica ?\n\n${planEnTexte(p)}\n${alertes.length ? "\n" + alertes.join("\n") : ""}`)) return;
  const libelle = bouton ? bouton.textContent : "";
  if (bouton) { bouton.disabled = true; bouton.textContent = "Impression…"; }
  try {
    const utilisateur = localStorage.getItem("filming.utilisateur") || "";
    const ri = await fetch(`/api/examens/${u}/livret/imprimer`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ utilisateur }) });
    const j = await ri.json();
    if (!ri.ok) { toastLivret(j.detail || "Impression impossible.", true); return; }
    toastLivret(`Livret envoyé à la Konica : ${j.feuilles} feuille(s) A3 recto-verso.`);
    document.dispatchEvent(new CustomEvent("livret-imprime", { detail: { uid } }));
  } catch (e) {
    toastLivret("Impression impossible : l'application ne répond pas.", true);
  } finally {
    if (bouton) { bouton.disabled = false; bouton.textContent = libelle; }
  }
}

// Bouton generique : <button data-imprimer-livret="UID">
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-imprimer-livret]");
  if (b) { ev.preventDefault(); imprimerLivret(b.dataset.imprimerLivret, b); }
});
