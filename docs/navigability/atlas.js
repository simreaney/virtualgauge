// The virtual atlas of the largest river basins (and Fiji): their outlets on a world map (data/atlas.json, written by
// tools/build_navigability_site.py), each linked to its navigability page. In English or French, as the basin pages:
// the table is written in both languages and the page's lang attribute shows one of them (style.css).
import { pickLanguage, saveLanguage } from "./i18n.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const WORDS = {
  en: { reaches: "reaches", index: "median index today", open: "Open its navigability map", none: "no index" },
  fr: { reaches: "tronçons", index: "indice médian aujourd'hui", open: "Ouvrir sa carte de navigabilité", none: "pas d'indice" },
};

function setLanguage(lang) {
  document.documentElement.lang = lang;
  document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === lang)));
}

async function main() {
  setLanguage(pickLanguage());
  document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => {
    setLanguage(b.dataset.lang);
    saveLanguage(b.dataset.lang);
  }));

  const [atlas, world] = await Promise.all([
    fetch("data/atlas.json").then((r) => r.json()),
    fetch("data/world_countries.geojson").then((r) => r.json()),
  ]);
  const lang = () => document.documentElement.lang === "fr" ? "fr" : "en";

  const map = L.map("atlas-map", { minZoom: 1, maxZoom: 6, zoomSnap: 0.25, worldCopyJump: true, attributionControl: true });
  map.attributionControl.setPrefix('<a href="https://leafletjs.com" rel="noopener">Leaflet</a>');
  map.attributionControl.addAttribution("SWOT · SWORD · Natural Earth");
  map.setView([18, 12], 2);
  L.geoJSON(world, { interactive: false, style: { color: css("--line2"), weight: 0.4, fillColor: css("--land"), fillOpacity: 1 } }).addTo(map);

  const bands = atlas.bands.bands;
  const colour = (m) => {
    if (m == null) return atlas.bands.no_index_colour;
    return bands.filter((b) => m >= b.from).pop()?.colour ?? atlas.bands.no_index_colour;
  };
  const maxArea = Math.max(...atlas.basins.map((b) => b.area_km2));
  for (const b of atlas.basins) {
    const marker = L.circleMarker([b.outlet.lat, b.outlet.lon], {
      radius: 4 + 12 * Math.sqrt(b.area_km2 / maxArea),
      color: css("--bg"), weight: 1.5, fillColor: colour(b.median), fillOpacity: 0.92,
    });
    marker.bindTooltip(() => `${b.rank}. ${esc(b.name[lang()])}`);
    marker.bindPopup(() => {
      const w = WORDS[lang()];
      const index = b.median == null ? w.none : `${Math.round(b.median)} (${w.index})`;
      return `<strong>${b.rank}. ${esc(b.name[lang()])}</strong><br>${esc(b.outlet.river || "—")}<br>`
        + `${b.reaches.toLocaleString(lang() === "fr" ? "fr-FR" : "en-GB")} ${w.reaches} · ${index}<br>`
        + `<a href="${esc(b.href)}">${w.open} →</a>`;
    });
    marker.addTo(map);
  }
}

main().catch((e) => {
  console.error(e);
  $("atlas-map").textContent = "The map could not be loaded (data/atlas.json). · La carte n'a pas pu être chargée.";
});
