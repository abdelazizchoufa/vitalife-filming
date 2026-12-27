"use strict";

const $ = (id) => document.getElementById(id);
let examens = [];
let choisi = null;
let vue = localStorage.getItem("filming.vue") || "patients";
let patientChoisi = null;

function texte(v) {
  const s = document.createElement("span");
  s.textContent = v == null ? "" : String(v);
  return s.innerHTML;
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
  return d.toLocaleDateString("fr-FR") + " " + d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
}

function badge(e) {
  if (e.reception === "en_cours") return `<span class="etat en_cours">En cours…</span>`;
  if (e.completude === "incomplet") return `<span class="etat incomplet">Incomplet</span>`;
  if (e.completude === "a_verifier") return `<span class="etat a_verifier">À vérifier</span>`;
  if (e.certain || e.confirme_par) return `<span class="etat complet">Complet</span>`;
  return `<span class="etat presume">Complet ? à comparer</span>`;
}

function seriesUtiles(e) {
  return (e.series || []).filter((s) => s.etat !== "scout");
}

function ligne(e) {
  const series = seriesUtiles(e).map((s) => texte(s.description || "Série")).join(", ");
  const alerte = e.alertes.filter((a) => a.startsWith("ID")).map((a) => `<span class="alerte-id">⚠ ${texte(a)}</span>`).join("");
  return `<tr tabindex="0" data-uid="${texte(e.study_uid)}" class="${e.study_uid === choisi ? "choisi" : ""}">
    <td>${heureIso(e.premiere_image)}</td>
    <td>${texte(e.patient_nom) || "<em>sans nom</em>"}<div class="secondaire">${texte(e.sexe || "")} ${texte(e.age || "")}</div></td>
    <td>${texte(e.patient_id)}${alerte}</td>
    <td>${e.type_examen ? `<strong>${texte(e.type_examen)}</strong>` : texte(e.description) || "<em class='secondaire'>sans description</em>"}<div class="secondaire">${series}</div></td>
    <td class="num">${e.nb_images}</td>
    <td class="num">${filmsDe(e.study_uid).length || ""}</td>
    <td>${badge(e)}</td>
  </tr>`;
}

function detail(e) {
  const series = (e.series || []).map((s) => {
    const etat = s.etat === "scout" ? `<span class="secondaire">scout</span>`
      : s.etat === "incomplet" ? `<span class="etat incomplet">Incomplète</span>`
      : s.certain ? `<span class="etat complet">Complète</span>` : `<span class="etat presume">Sans trou détecté</span>`;
    const nb = s.attendu ? `${s.nb_images} / ${s.attendu}` : `${s.nb_images}`;
    const motifs = s.motifs.length ? `<ul>${s.motifs.map((m) => `<li>${texte(m)}</li>`).join("")}</ul>` : "";
    return `<div class="serie"><div class="tete"><span>${texte(s.numero ?? "")} · ${texte(s.description || "Série")}
      <span class="secondaire">${s.epaisseur ? s.epaisseur + " mm" : ""} ${texte(s.filtre || "")}</span></span>
      <span>${nb} ${etat}</span></div>${motifs}</div>`;
  }).join("");

  let consigne = "";
  if (e.reception === "en_cours") {
    consigne = `<div class="consigne">Réception en cours : ${e.nb_images} images reçues.</div>`;
  } else if (e.completude === "incomplet") {
    consigne = `<div class="consigne rouge">Examen incomplet. Renvoyez-le depuis le scanner : les images déjà reçues ne seront pas dupliquées.</div>`;
  } else if (!e.certain && !e.confirme_par) {
    consigne = `<div class="consigne">Le scanner n'indique pas le nombre d'images attendu. Comparez avec le nombre affiché sur la console, puis confirmez.
      <p><button id="confirmer">Confirmer : nombre identique au scanner</button></p></div>`;
  } else if (e.confirme_par) {
    consigne = `<p class="secondaire">Nombre d'images confirmé par ${texte(e.confirme_par)}.</p>`;
  }

  const planches = e.reception === "terminee"
    ? `<p><a class="bouton" href="/static/compte_rendu.html?uid=${encodeURIComponent(e.study_uid)}">Compte rendu et livret</a> ${filmsDe(e.study_uid).length || e.nb_ajouts ? `<button class="principal" data-imprimer-livret="${texte(e.study_uid)}">Imprimer le livret</button>` : ""}
       <a class="bouton" href="/static/planches.html?uid=${encodeURIComponent(e.study_uid)}">Préparer les planches</a></p>` : "";

  const alertes = e.alertes.length ? `<div class="consigne rouge">${e.alertes.map((a) => `⚠ ${texte(a)}`).join("<br>")}
    <br>Vérifiez l'identité du patient avant toute impression.</div>` : "";

  return `<h2>${texte(e.patient_nom) || "Sans nom"}</h2>
    <div class="secondaire">${texte(e.description || "Sans description")}</div>
    ${alertes}
    <dl>
      <dt>ID patient</dt><dd>${texte(e.patient_id) || "—"}</dd>
      <dt>NIP / NIV</dt><dd>${texte(e.nip || "—")} / ${texte(e.niv || "—")}</dd>
      <dt>Naissance</dt><dd>${dateDicom(e.naissance) || "—"}</dd>
      <dt>Âge · sexe</dt><dd>${texte(e.age || "—")} · ${texte(e.sexe || "—")}</dd>
      <dt>Examen du</dt><dd>${dateDicom(e.date_examen, e.heure_examen) || "—"}</dd>
      <dt>Images</dt><dd>${e.nb_images}${e.nb_ajouts ? ` + ${e.nb_ajouts} de Myrian` : ""}</dd>
      <dt>BMVie</dt><dd>${lienBmvie(e)}</dd>
    </dl>
    ${consigne}
    ${planches}
    <h3>Films du scanner (${filmsDe(e.study_uid).length})</h3>
    ${filmsDe(e.study_uid).length ? `<div class="films-examen">${filmsDe(e.study_uid).map((f) => vignette(f, true)).join("")}</div>`
      : `<p class="secondaire">Aucun film rattaché.</p>`}
    ${series}`;
}

function lienBmvie(e) {
  // Relie a sa demande BMVie ? Toujours corrigeable a la main.
  return e.ris_id
    ? `${texte(e.type_examen || "Relié")} <span class="secondaire">(${texte(e.ris_motif || "relié")})</span> <button class="lien" data-relier-examen="${texte(e.study_uid)}">Changer</button>`
    : `<span class="etat a_verifier">Non relié</span> <button data-relier-examen="${texte(e.study_uid)}">Relier à une demande BMVie</button>`;
}

function boutonFilms(l, libelle, classe) {
  return l.length ? `<button class="${classe || ""}" data-rattacher-films="${l.map((f) => texte(f.id)).join(",")}">${libelle}</button>` : "";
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

function vignette(f, petit) {
  return `<div class="film"><a href="/api/films/${encodeURIComponent(f.id)}.png" target="_blank" title="Ouvrir le film en grand">
      <img src="/api/films/${encodeURIComponent(f.id)}.png" alt="Film du ${heureIso(f.recu_le)}" loading="lazy"></a>
      <div>${heureIso(f.recu_le)}</div>
      <div class="secondaire">${!f.study_uid ? "Rangé par le nom (BMVie)" : f.classement === "auto" ? "Classé automatiquement" : "Classé par " + texte(f.rattache_par || "")}</div>
      ${boutonFilms([f], "Changer de dossier", "lien")}</div>`;
}

function afficher() {
  const corps = $("examens");
  const visibles = examensVisibles();
  $("compte").textContent = `${visibles.length} examen(s)` + (visibles.length !== examens.length ? ` sur ${examens.length}` : "");
  corps.innerHTML = visibles.length ? visibles.map(ligne).join("")
    : `<tr><td colspan="7" class="vide">${examens.length ? "Aucun examen ne correspond à la recherche." : "Aucun examen reçu pour l'instant."}</td></tr>`;
  const e = examens.find((x) => x.study_uid === choisi);
  const panneau = $("detail");
  if (e) {
    panneau.hidden = false;
    panneau.innerHTML = detail(e);
    const b = $("confirmer");
    if (b) b.onclick = () => confirmer(e.study_uid);
  } else {
    panneau.hidden = true;
  }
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
  $("compte").textContent = `${l.length} patient(s)`;
  $("patients").innerHTML = l.length ? l.map((p) => {
    const libres = p.films.filter((f) => !f.study_uid).length;
    return `<div class="patient ${p.cle === patientChoisi ? "choisi" : ""}" tabindex="0" data-patient="${texte(p.cle)}">
      <div><span class="nom">${texte(p.nom || "Sans nom")}</span>
        <div class="secondaire">${p.naissance ? "Né(e) le " + dateDicom(p.naissance) : "Date de naissance inconnue"}
          ${p.ids.size ? " · ID " + texte([...p.ids].join(", ")) : ""}</div></div>
      <div class="resume">${p.demandes.length ? `<strong>${texte(p.demandes.map((q) => q.libelle).join(", "))}</strong><br>` : ""}${p.examens.length} examen(s) · ${p.films.length} film(s)
        ${libres ? `<div><span class="etat presume">${libres} film(s) en attente des images</span></div>` : ""}
        <div class="secondaire">${heureIso(p.dernier)}</div></div>
    </div>`;
  }).join("") : `<p class="vide">Aucun patient${examens.length || films.length ? " ne correspond à la recherche" : " pour l'instant"}.</p>`;
}

function dossierPatient(p) {
  const ex = p.examens.slice().sort((a, b) => String(b.premiere_image).localeCompare(String(a.premiere_image)));
  const libres = p.films.filter((f) => !f.study_uid);
  return `<h2>${texte(p.nom || "Sans nom")}</h2>
    <dl>
      <dt>Naissance</dt><dd>${dateDicom(p.naissance) || "—"}</dd>
      <dt>ID patient</dt><dd>${texte([...p.ids].join(", ")) || "—"}</dd>
      <dt>Examens</dt><dd>${p.examens.length}</dd>
      <dt>Films</dt><dd>${p.films.length}</dd>
    </dl>
    ${p.demandes.map((q) => {
      const recu = p.examens.some((e) => e.ris_id === q.id);
      return `<div class="dossier-examen"><h4><span>Demande BMVie · ${texte(q.libelle)}</span>
        ${recu ? `<span class="etat complet">Examen reçu</span>` : `<span class="etat en_cours">En attente des images</span>`}</h4>
        <div class="secondaire">Enregistrée le ${heureIso(q.date)} · N° patient BMVie ${texte(q.patient_bmvie)}</div>
        ${!recu && p.films.some((f) => f.ris_id === q.id && !f.study_uid)
          ? `<p><a class="bouton" href="/static/compte_rendu.html?uid=${encodeURIComponent("ris:" + q.id)}">Compte rendu et livret</a> <button class="principal" data-imprimer-livret="${texte("ris:" + q.id)}">Imprimer le livret</button></p>` : ""}</div>`;
    }).join("")}
    ${ex.map((e) => {
      const fs = filmsDe(e.study_uid);
      return `<div class="dossier-examen">
        <h4><span>${dateDicom(e.date_examen, e.heure_examen) || heureIso(e.premiere_image)} · ${texte(e.type_examen || e.description || seriesUtiles(e).map((s) => s.description).join(", ") || "Examen")}</span>${badge(e)}</h4>
        <div class="secondaire">${e.nb_images} images${e.nb_ajouts ? ` · ${e.nb_ajouts} image(s) Myrian` : ""} · NIV ${texte(e.niv || "—")}</div>
        <div class="secondaire">BMVie : ${lienBmvie(e)}</div>
        ${e.reception === "terminee" ? `<p><a class="bouton" href="/static/compte_rendu.html?uid=${encodeURIComponent(e.study_uid)}">Compte rendu et livret</a> ${filmsDe(e.study_uid).length || e.nb_ajouts ? `<button class="principal" data-imprimer-livret="${texte(e.study_uid)}">Imprimer le livret</button>` : ""}
           <a class="bouton" href="/static/planches.html?uid=${encodeURIComponent(e.study_uid)}">Préparer les planches</a>
           <button class="lien" data-ouvrir-examen="${texte(e.study_uid)}">Détail de l'examen</button></p>` : ""}
        <div class="secondaire">Films du scanner : ${fs.length}</div>
        ${fs.length ? `<div class="films-examen">${fs.map((f) => vignette(f, true)).join("")}</div>` : ""}
      </div>`;
    }).join("")}
    ${libres.length ? `<div class="consigne">${libres.length} film(s) rangé(s) dans ce dossier, en attente des images.
      Dès que l'examen arrive, ils y seront rattachés automatiquement. ${boutonFilms(libres, "Rattacher à un autre dossier")}</div>
      <div class="films-examen">${libres.map((f) => vignette(f, false)).join("")}</div>` : ""}`;
}

async function afficherTableau() {
  const r = await fetch("/api/tableau").then((x) => x.json()).catch(() => null);
  if (!r || vue !== "jour") return;
  const l = r.lignes;
  const nb = (n) => l.filter((x) => x.niveau === n).length;
  $("tableau").innerHTML = `
    <div class="tb-resume">
      <span class="etat complet">${nb("fait")} imprimé(s)</span>
      <span class="etat a-faire">${nb("a_faire")} à imprimer</span>
      <span class="etat en_cours">${nb("attente")} en attente</span>
      <span class="secondaire">${l.length} scanner(s) aujourd'hui</span>
    </div>
    ${l.length ? `<table class="tb"><thead><tr><th>Heure</th><th>Patient</th><th>Examen</th><th class="num">Images</th>
      <th class="num">Films</th><th>Compte rendu</th><th>Étape</th><th></th></tr></thead><tbody>
    ${l.map((x) => `<tr class="tb-${x.niveau}">
      <td>${texte(x.heure || "")}</td><td>${texte(x.nom || "Sans nom")}</td><td>${texte(x.examen)}</td>
      <td class="num">${x.images ?? "—"}</td><td class="num">${x.films || "—"}</td>
      <td>${x.compte_rendu ? texte(x.compte_rendu) + (x.signature ? "" : " ⚠ sans signature") : "—"}</td>
      <td>${texte(x.etape)}${x.imprime_le ? `<div class="secondaire">${heureIso(x.imprime_le)}${x.nb_impressions > 1 ? ` (${x.nb_impressions}×)` : ""}</div>` : ""}</td>
      <td class="tb-actions"><a class="bouton" href="/static/compte_rendu.html?uid=${encodeURIComponent(x.uid)}">Ouvrir</a>
        ${x.films ? `<button class="principal" data-imprimer-livret="${texte(x.uid)}">${x.imprime_le ? "Réimprimer" : "Imprimer"}</button>` : ""}</td>
    </tr>`).join("")}</tbody></table>` : `<p class="vide">Aucun scanner enregistré aujourd'hui.</p>`}`;
}

function afficherVue() {
  $("vue-jour").classList.toggle("actif", vue === "jour");
  $("vue-patients").classList.toggle("actif", vue === "patients");
  $("vue-examens").classList.toggle("actif", vue === "examens");
  $("tableau").hidden = vue !== "jour";
  $("patients").hidden = vue !== "patients";
  $("table-examens").hidden = vue !== "examens";
  if (vue === "jour") {
    $("detail").hidden = true;
    afficherTableau();
  } else if (vue === "patients") {
    afficherPatients();
    const p = dossiers().find((x) => x.cle === patientChoisi);
    $("detail").hidden = !p;
    if (p) $("detail").innerHTML = dossierPatient(p);
  } else {
    afficher();
  }
}

$("vue-jour").onclick = () => { vue = "jour"; localStorage.setItem("filming.vue", vue); afficherVue(); };
document.addEventListener("livret-imprime", () => { if (vue === "jour") afficherTableau(); });
$("vue-patients").onclick = () => { vue = "patients"; localStorage.setItem("filming.vue", vue); afficherVue(); };
$("vue-examens").onclick = () => { vue = "examens"; localStorage.setItem("filming.vue", vue); afficherVue(); };
$("patients").addEventListener("click", (ev) => {
  const d = ev.target.closest("[data-patient]");
  if (d) { patientChoisi = d.dataset.patient; afficherVue(); }
});
$("patients").addEventListener("keydown", (ev) => {
  const d = ev.target.closest("[data-patient]");
  if (d && ev.key === "Enter") { patientChoisi = d.dataset.patient; afficherVue(); }
});
$("detail").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-ouvrir-examen]");
  if (b) { choisi = b.dataset.ouvrirExamen; vue = "examens"; afficherVue(); }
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

function proposition(f) {
  // Proposition calculee par le serveur (nom + date de naissance lus sur le film).
  return f.propose_uid ? examens.find((e) => e.study_uid === f.propose_uid) || null : null;
}

function luSurFilm(f) {
  if (!f.lu_le) return `<div class="secondaire">Lecture du nom en cours…</div>`;
  if (!f.nom_lu) return `<div class="secondaire">Nom illisible sur le film</div>`;
  return `<div class="lu">Lu : <strong>${texte(f.nom_lu)}</strong>${f.naissance_lu ? " · né(e) le " + dateDicom(f.naissance_lu) : ""}</div>`;
}

function afficherFilms() {
  const zone = $("films");
  // A classer = ni examen, ni demande BMVie : les autres sont deja dans un dossier patient.
  const libres = films.filter((f) => !f.study_uid && !f.ris_id);
  $("nb-a-classer").textContent = libres.length || "";
  const sig = JSON.stringify([libres.map((f) => [f.id, f.lu_le, f.propose_uid, f.propose_motif]),
    examens.map((e) => [e.study_uid, e.patient_nom])]);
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
  zone.innerHTML = Object.entries(parJour).map(([jour, l]) => `<div class="jour">${texte(jour)} · ${l.length} film(s)
      ${boutonFilms(l, l.length > 1 ? `Rattacher les ${l.length} films à un dossier` : "Rattacher à un dossier", "principal")}</div>
    <div class="films">${l.map((f) => {
      const p = proposition(f);
      return `<div class="film libre">
        <a href="/api/films/${encodeURIComponent(f.id)}.png" target="_blank" title="Ouvrir le film en grand">
          <img src="/api/films/${encodeURIComponent(f.id)}.png" alt="Film du ${heureIso(f.recu_le)}" loading="lazy"></a>
        <div>${heureIso(f.recu_le)}</div>
        ${luSurFilm(f)}
        ${p ? `<div class="proposition">Proposé : <strong>${texte(p.patient_nom || "Sans nom")}</strong> · ${texte(p.patient_id)}
            <br><span class="secondaire">${texte(f.propose_motif || "")}</span>
            <button data-film="${texte(f.id)}" data-examen="${texte(p.study_uid)}">Confirmer</button></div>`
          : `<div class="proposition secondaire">${texte(f.propose_motif || "En attente de l'examen")}.</div>`}
        ${l.length > 1 ? boutonFilms([f], "Celui-ci seulement", "lien") : ""}
      </div>`;
    }).join("")}</div>`).join("");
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

function afficherARelier() {
  // 30 derniers jours, sauf ceux detaches expres.
  const limite = Date.now() - 30 * 86400000;
  const l = examens.filter((e) => !e.ris_id && e.reception === "terminee" && e.ris_motif !== "détaché à la main"
    && new Date(e.premiere_image) >= limite);
  $("examens-a-relier").hidden = !l.length;
  $("nb-a-relier").textContent = l.length || "";
  const sig = JSON.stringify(l.map((e) => [e.study_uid, e.nb_images, e.nb_ajouts]));
  if (sig === signatureRelier) return;  // pas de bouton redessine sous la souris
  signatureRelier = sig;
  $("liste-a-relier").innerHTML = l.map((e) => `<div class="ra-ligne"><div><strong>${texte(e.patient_nom || "Sans nom")}</strong>
      <div class="secondaire">${texte(e.description || "Examen")} · reçu le ${heureIso(e.premiere_image)} · ${e.nb_images} images${e.nb_ajouts ? ` · ${e.nb_ajouts} Myrian` : ""}</div></div>
      <button data-relier-examen="${texte(e.study_uid)}">Relier à une demande BMVie</button></div>`).join("");
}

$("films").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-film]");
  if (b) rattacher(b.dataset.film, b.dataset.examen);
});
for (const id of ["recherche", "periode", "tri"]) {
  $(id).addEventListener("input", () => { signatureFilms = ""; afficherVue(); afficherFilms(); });
}

async function charger() {
  try {
    const [etat, liste] = await Promise.all([
      fetch("/api/etat").then((r) => r.json()),
      fetch("/api/examens").then((r) => r.json()),
    ]);
    examens = liste;
    films = await fetch("/api/films").then((r) => r.json());
    demandes = await fetch("/api/demandes").then((r) => r.json());
    $("centre").textContent = etat.centre;
    $("version").textContent = `Version ${etat.version.version}${etat.version.empreinte ? " · " + etat.version.empreinte : " · poste de développement"}`;
    const rec = $("reception");
    rec.textContent = etat.orthanc_disponible ? `Réception active · ${etat.aet} : ${etat.port_dicom}` : "Réception arrêtée";
    rec.className = "pastille " + (etat.orthanc_disponible && !etat.disque.reception_bloquee ? "ok" : "ko");

    const d = etat.disque;
    $("disque").className = "disque " + d.niveau;
    $("jauge").style.width = Math.max(2, Math.min(100, (d.libre_go / d.total_go) * 100)) + "%";
    $("disque-texte").textContent = `${d.libre_go} Go libres`;

    const msgs = [];
    let couleur = "orange";
    if (!etat.orthanc_disponible) { msgs.push("Le service de réception (Orthanc VITAFILM) ne répond pas : le scanner ne peut pas envoyer."); couleur = "rouge"; }
    if (d.niveau === "refus") { msgs.push(`Disque presque plein (${d.libre_go} Go) : les nouvelles images sont refusées.`); couleur = "rouge"; }
    else if (d.niveau === "alerte") msgs.push(`Espace disque faible : ${d.libre_go} Go libres (alerte sous ${d.alerte_go} Go).`);
    if (etat.a_relever.length) msgs.push("Configuration à compléter : " + etat.a_relever.join(", ") + ".");
    const b = $("bandeau");
    b.hidden = !msgs.length;
    b.className = "bandeau " + couleur;
    b.innerHTML = msgs.map((m) => `<p>${texte(m)}</p>`).join("");
    afficherVue();
    afficherFilms();
    afficherARelier();
  } catch (err) {
    $("reception").textContent = "Application injoignable";
    $("reception").className = "pastille ko";
  }
}

$("examens").addEventListener("click", (ev) => {
  const tr = ev.target.closest("tr[data-uid]");
  if (tr) { choisi = tr.dataset.uid; afficher(); }
});
afficherVue();
$("examens").addEventListener("keydown", (ev) => {
  const tr = ev.target.closest("tr[data-uid]");
  if (!tr) return;
  if (ev.key === "Enter") { choisi = tr.dataset.uid; afficher(); }
  if (ev.key === "ArrowDown" && tr.nextElementSibling) { ev.preventDefault(); tr.nextElementSibling.focus(); }
  if (ev.key === "ArrowUp" && tr.previousElementSibling) { ev.preventDefault(); tr.previousElementSibling.focus(); }
});

charger();
setInterval(charger, 3000);
