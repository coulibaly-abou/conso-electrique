"use strict";
const COULEURS = { reel: "#1E3A5F", modele: "#2A9D8F", rte: "#E07B00", reference: "#94A3B8", seuil: "#D62828" };
const nombre = (v) => (v === null ? "–" : v.toLocaleString("fr-FR") + " MW");
const surTelephone = () => window.matchMedia("(max-width: 640px)").matches;
// Sur téléphone, « 22/12 00:00 » passe sur deux lignes pour que les dates ne se chevauchent pas
function dateAxe(valeur) {
  const libelle = this.getLabelForValue(valeur);
  return surTelephone() ? libelle.split(" ") : libelle;
}
const lire = (id) => JSON.parse(document.getElementById(id).textContent);

function tracer(id, labels, datasets, minimumZero) {
  new Chart(document.getElementById(id), {
    type: "line",
    data: { labels, datasets: datasets.map((d) => ({ pointRadius: 0, borderWidth: 2.5, tension: 0.2, ...d })) },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { ticks: { maxTicksLimit: 13, maxRotation: 0, autoSkipPadding: 14, callback: dateAxe }, grid: { display: false } },
        y: { beginAtZero: minimumZero, ticks: { callback: (v) => v.toLocaleString("fr-FR") }, title: { display: true, text: "MW" } },
      },
      plugins: {
        legend: { position: "top", align: "start", labels: { usePointStyle: true, pointStyle: "line", filter: (l) => l.text !== "Haut de la fourchette" } },
        tooltip: { callbacks: { label: (c) => c.dataset.label + " : " + nombre(c.parsed.y) } },
      },
    },
  });
}

if (document.getElementById("courbes")) {
  const c = lire("courbes");
  const series = [
    { label: "Consommation réelle", data: c.reel, borderColor: COULEURS.reel },
    { label: "Prévision LightGBM", data: c.modele, borderColor: COULEURS.modele },
    { label: "Prévision RTE", data: c.rte, borderColor: COULEURS.rte, borderDash: [6, 4] },
  ];
  if (c.seuil) series.push({ label: "Seuil d'alerte", data: c.instants.map(() => c.seuil), borderColor: COULEURS.seuil, borderWidth: 1.5, borderDash: [2, 3] });
  if (c.marge) {
    const bord = (signe) => c.modele.map((v, n) => (v !== null && c.instants[n].startsWith(c.jour) ? v + signe * c.marge : null));
    const style = { borderColor: "rgba(42, 157, 143, 0.35)", backgroundColor: "rgba(42, 157, 143, 0.15)", borderWidth: 1 };
    series.push({ ...style, label: "Haut de la fourchette", data: bord(1) }, { ...style, label: "Fourchette probable", data: bord(-1), fill: "-1" });
  }
  if (c.choisi) {
    const i = c.instants.indexOf(c.choisi);
    series.unshift({ label: "Heure choisie", data: c.instants.map((_, n) => (n === i ? c.modele[n] : null)), borderColor: COULEURS.seuil, backgroundColor: COULEURS.seuil, pointRadius: 7, showLine: false });
  }
  tracer("graphique-jour", c.instants, series, false);
}

if (document.getElementById("erreurs")) {
  const e = lire("erreurs");
  tracer("graphique-erreurs", e.mois, [
    { label: "LightGBM", data: e.series["LightGBM"], borderColor: COULEURS.modele, pointRadius: 3 },
    { label: "RTE", data: e.series["RTE"], borderColor: COULEURS.rte, borderDash: [6, 4], pointRadius: 3 },
    { label: "Référence J-7", data: e.series["Référence J-7"], borderColor: COULEURS.reference, pointRadius: 3 },
  ], true);
}
