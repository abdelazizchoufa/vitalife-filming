// Impression directe du livret depuis n'importe quel ecran (dossier patient ou compte rendu).
// Rien ne part sans le clic sur « Imprimer » dans la fenetre qui rappelle le patient.
"use strict";

function planEnTexte(p) {
  const oublies = (p.films_total || 0) - p.films + (p.ajouts_total || 0) - (p.ajouts || 0);
  return `${pl(p.pages, "page")} : ${pl(p.films, "film")}${p.ajouts ? ` et ${pl(p.ajouts, "image")} Myrian` : ""}`
    + (p.pages_cr > 1 ? ` · compte rendu sur ${p.pages_cr} pages` : "")
    + ` · ${pl(p.feuilles, "feuille")} A3${oublies > 0 ? ` · ${pl(oublies, "image")} hors du livret` : ""}`;
}

function contenuImpression(e, p, deja) {
  const dates = e.naissance && e.naissance.length === 8 ? `Né(e) le ${e.naissance.slice(6)}/${e.naissance.slice(4, 6)}/${e.naissance.slice(0, 4)}` : "";
  const al = [];
  if (p.alerte_identite) al.push([1, `Identité à vérifier : ${p.alerte_identite}.`]);
  if (!p.compte_rendu) al.push([1, "Le compte rendu est vide."]);
  if (!p.signature) al.push([0, "Aucun médecin signataire."]);
  if (!p.valide) al.push([0, "Compte rendu pas encore validé."]);
  if (deja.length) al.push([0, `Déjà imprimé ${deja.length > 1 ? deja.length + " fois, la dernière " : ""}le ${new Date(deja[0].horodatage).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}.`]);
  const finition = p.plie ? (p.feuilles > 1 ? ", pliées et agrafées" : ", pliée") : ", recto-verso";
  return { grave: al.some((a) => a[0]), html: `<div><div class="pour">${surete((e.patient_nom || "Sans nom").replace(/\^/g, " "))}</div>
      <div class="secondaire">${[surete(e.type_examen || e.description || ""), dates].filter(Boolean).join(" · ")}</div></div>
    <div>${pl(p.pages, "page")}, avec ${pl(p.films, "film")}${p.ajouts ? ` et ${pl(p.ajouts, "image")} Myrian` : ""}${p.pages_cr > 1 ? `, compte rendu sur ${p.pages_cr} pages` : ""}.<br>
      <strong>${pl(p.feuilles, "feuille")} A3${finition}</strong> sur la Konica.</div>
    ${al.length ? `<ul>${al.map(([g, t]) => `<li class="${g ? "grave" : ""}">${ic("alerte")}<span>${surete(t)}</span></li>`).join("")}</ul>` : ""}` };
}

async function imprimerLivret(uid, bouton) {
  const u = encodeURIComponent(uid);
  let e, p, deja;
  try {
    const [re, rp, rd] = await Promise.all([fetch(`/api/examens/${u}`), fetch(`/api/examens/${u}/livret/plan`), fetch(`/api/examens/${u}/impressions`)]);
    p = await rp.json();
    if (!rp.ok || !re.ok) { toastLivret((!rp.ok && p.detail) || "Livret impossible.", true); return; }
    e = await re.json();
    deja = rd.ok ? await rd.json() : [];
  } catch (err) { toastLivret("L'application ne répond pas.", true); return; }
  const c = contenuImpression(e, p, deja);
  if (!(await demander({ titre: "Imprimer ce livret ?", html: c.html, oui: ic("imprimer") + "Imprimer", prudent: c.grave || deja.length > 0 }))) return;
  const libelle = bouton ? bouton.innerHTML : "";
  if (bouton) { bouton.disabled = true; bouton.textContent = "Impression…"; }
  try {
    const utilisateur = localStorage.getItem("filming.utilisateur") || "";
    const ri = await fetch(`/api/examens/${u}/livret/imprimer`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ utilisateur }) });
    const j = await ri.json();
    if (!ri.ok) { toastLivret(j.detail || "Impression impossible.", true); return; }
    toastLivret(`Livret envoyé à la Konica : ${pl(j.feuilles, "feuille")} A3`
      + (j.plie ? (j.feuilles > 1 ? ", plié et agrafé." : ", plié (une seule feuille : pas d'agrafe).") : " recto-verso.")
      + (j.avertissement ? ` ${j.avertissement}` : ""), !!j.avertissement);
    document.dispatchEvent(new CustomEvent("livret-imprime", { detail: { uid } }));
  } catch (err) {
    toastLivret("Impression impossible : l'application ne répond pas.", true);
  } finally {
    if (bouton) { bouton.disabled = false; bouton.innerHTML = libelle; }
  }
}

// Bouton generique : <button data-imprimer-livret="UID">
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-imprimer-livret]");
  if (b) { ev.preventDefault(); imprimerLivret(b.dataset.imprimerLivret, b); }
});
