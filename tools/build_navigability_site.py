"""Write the data files of the navigability web pages (docs/navigability/), a static site for GitHub Pages.

Usage: python tools/build_navigability_site.py [basin ...] [cache folder] [--no-download] [--atlas-only]
       (default: every basin of the atlas, then the atlas; cache ./cache)

Each basin has a page: congo.html the Congo, amazon.html the Amazon, and one page for each of the other basins
(navigation.ATLAS_BASINS: <basin>.html, made from amazon.html, Fiji included). atlas.html is the virtual atlas of all of
them: a world map of their outlets and a table with each basin's area, reaches and index today. index.html is the
front page that links to the atlas and to every basin.

This tool does the slow part once: it downloads (or updates) the whole SWOT record of each basin (about 10 minutes for
the Congo, 45 for the Amazon, a few minutes for the smaller basins), cleans it and writes, for every reach, its place on
the map, the lowest and highest level recorded, and what the page needs to judge new levels with the same rules as the
package (docs/navigability/data/<basin>.json: about 1.5 MB for the Congo, 6 MB for the Amazon), with the basin's
country outlines. The page then asks Hydrocron only for the levels since this snapshot, so it stays up to date without
being rebuilt. Rebuild now and then, so the ranges include new extremes.

Country outlines: the Congo's and the Amazon's are bundled with the package; the other basins take theirs from
docs/navigability/data/world_countries.geojson (Natural Earth 110m, public domain), kept to the countries near the basin.
"""
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import virtualgauge as vg                                   # noqa: E402
from virtualgauge import navigation, store                  # noqa: E402
from virtualgauge import geopackage                         # noqa: E402
from virtualgauge.i18n import _pair                         # noqa: E402

SITE = ROOT / "docs" / "navigability"
WHY = ["", "no SWOT data", "not downloaded", "never measured", "too few good levels", "record too short",
       "range too small", "too noisy"]
N_RECENT = 8            # good levels kept per reach: the latest one is shown at once, the others judge new levels
BUNDLED = ("congo", "amazon")                               # the basins whose outlines ship with the package
BASINS = BUNDLED + tuple(navigation.ATLAS_BASINS) + navigation.ATLAS_EXTRA           # every basin with a page, the Congo and the Amazon first
PAGES = BASINS                                              # (kept for the tests: one page per basin)
ATLAS = "atlas.html"
TEMPLATE = SITE / "amazon.html"                             # the page every other basin's page is made from
WORLD = SITE / "data" / "world_countries.geojson"


def _secs(s):
    """Times as whole seconds since 1970 (None where missing)"""
    v = pd.to_datetime(s).astype("datetime64[s]").astype("int64")
    return [None if pd.isna(x) else int(i) for x, i in zip(s, v)]


def _num(s, nd):
    return [None if not np.isfinite(x) else round(float(x), nd) for x in np.asarray(s, float)]


def build(survey):
    p, tab, lv = survey.params, survey.table.reset_index(drop=True), survey.levels
    ids = tab.reach_id.to_numpy()

    # the limits used to judge a new level, exactly as navigation.clean_levels computes them
    q_ok = lv[lv.reason.isin(["kept", "5 far from other levels", "6 spike"])].groupby("reach_id").wse
    median = q_ok.median().reindex(ids)
    far = (p.k_mad * np.maximum(q_ok.agg(navigation.robust_spread), p.min_spread_m)).reindex(ids)
    before_spikes = lv[lv.reason.isin(["kept", "6 spike"])]
    noise = navigation.pass_noise(before_spikes, p.noise_days).reindex(ids)
    jump = np.maximum(p.jump_m, p.jump_k * noise).fillna(2 * p.jump_m)

    kept = lv[lv.reason == "kept"].sort_values(["reach_id", "time"])
    tail = kept.groupby("reach_id").tail(N_RECENT)
    tail = tail.assign(s=tail.time.astype("datetime64[s]").astype("int64"))
    recent = {rid: [[int(a), round(float(b), 3)] for a, b in zip(g.s, g.wse)] for rid, g in tail.groupby("reach_id")}

    seg, lone = survey._network()
    lines = {rid: g[["x0", "y0", "x1", "y1"]].round(4).to_numpy().ravel().tolist() for rid, g in seg.groupby("reach_id")}

    rivers = sorted(set(tab.river_name))
    river_i = {r: i for i, r in enumerate(rivers)}
    km = tab.length_km.fillna(tab.length_km.median())
    reaches = {
        "id": [str(r) for r in ids],
        "river": [river_i[r] for r in tab.river_name],
        "lon": _num(tab.lon, 4), "lat": _num(tab.lat, 4),
        "width": [None if not np.isfinite(w) or w <= 0 else int(round(w)) for w in tab.width_m],
        "km": _num(km, 1),
        "why": [WHY.index(w) for w in tab.why],
        "n": [int(n) for n in tab.n_good],
        "low": _num(tab.low_m, 3), "high": _num(tab.high_m, 3),
        "low_t": _secs(tab.low_date), "high_t": _secs(tab.high_date),
        "median": _num(median, 3), "far": _num(far, 3), "jump": _num(jump, 3),
        "recent": [recent.get(r, []) for r in ids],
        "line": [lines.get(r, []) for r in ids],
    }
    return {
        "name": _both(survey.name), "region": survey.key,
        "as_of": f"{survey.as_of:%Y-%m-%d}", "as_of_t": int(survey.as_of.timestamp()),
        "first": f"{kept.time.min():%Y-%m-%d}",
        "source": "SWOT L2 HR RiverSP reach, Version D (NASA/CNES, PO.DAAC), via Hydrocron",
        "hydrocron": vg.download.HYDROCRON,
        "params": {k: getattr(p, k) for k in ("max_reach_q", "max_xovr_q", "max_dark_frac", "jump_days", "max_age_days")},
        "bands": [{"from": lo, "label": _both_key(key), "colour": c} for lo, key, c in navigation.BANDS],
        "no_index": _both_key("nv_no_index"), "no_index_colour": navigation.NO_INDEX_C,
        "why": WHY, "rivers": rivers,
        "ports": [{**port, "reach_id": str(port["reach_id"])} for port in survey._ports()],
        "reaches": reaches,
    }


def _both_key(key):
    """A message in English and French: {"en": …, "fr": …} (the page shows one, src/virtualgauge/messages.py has both)"""
    return dict(zip(("en", "fr"), _pair(key, {})))


def _both(text):
    return dict(zip(("en", "fr"), text.pair() if hasattr(text, "pair") else (str(text), str(text))))


def qgis_styles():
    """The QGIS styles the page puts into its GeoPackage, as the package writes them (band names in each language)"""
    reaches = {}
    for lang in ("en", "fr"):
        vg.set_language(lang)
        reaches[lang] = geopackage.reaches_style(navigation.BANDS, navigation.NO_INDEX_C)
    vg.set_language("en")
    return {"geometry_column": geopackage.GEOM, "reaches": reaches, "ports": geopackage.ports_style()}


# --- the other basins: outlines, pages, strings, atlas -------------------------------------------------------------
def basin_outline(region, reaches):
    """The countries that touch the basin (its reaches' extent plus 3°), from the world file, as a FeatureCollection"""
    from shapely.geometry import box, shape
    lon, lat = np.asarray(reaches["lon"], float), np.asarray(reaches["lat"], float)
    lon, lat = lon[np.isfinite(lon)], lat[np.isfinite(lat)]
    window = box(lon.min() - 3, lat.min() - 3, lon.max() + 3, lat.max() + 3)
    world = json.loads(WORLD.read_text())
    feats = [f for f in world["features"] if shape(f["geometry"]).intersects(window)]
    return {"type": "FeatureCollection", "source": world["source"], "features": feats}


def _fr_count(n):
    return f"{n:,}".replace(",", " ")


def basin_strings(name, n):
    """The page's words for a basin that is not the Congo or the Amazon (en and fr, as src/…/i18n.js expects)"""
    en, fr = name["en"], name["fr"]
    return {
        "en": {"title": f"{en} navigability — live from SWOT",
               "description": (f"How navigable are the rivers of the {en} today? A navigability index for {n:,} river "
                               "reaches, updated in your browser from the latest SWOT satellite water levels."),
               "eyebrow": f"{en} · SWOT satellite",
               "mapLabel": f"Map of the navigability index of the {en}",
               "otherBasin": 'The <a href="atlas.html">atlas of the river basins</a>.'},
        "fr": {"title": f"Navigabilité — {fr} — en direct depuis SWOT",
               "description": (f"Un indice de navigabilité pour {_fr_count(n)} tronçons de rivière ({fr}), mis à jour "
                               "dans votre navigateur à partir des derniers niveaux d'eau du satellite SWOT."),
               "eyebrow": f"{fr} · satellite SWOT",
               "mapLabel": f"Carte de l'indice de navigabilité — {fr}",
               "otherBasin": 'L\'<a href="atlas.html">atlas des bassins fluviaux</a>.'},
    }


def write_page(region, strings):
    """docs/navigability/<region>.html: the template page with this basin's name, words and data file"""
    page = TEMPLATE.read_text()
    en = strings["en"]
    swaps = [
        ('data-region="amazon"', f'data-region="{region}"'),
        ("<title>Amazon basin navigability — live from SWOT</title>", f"<title>{en['title']}</title>"),
        ('content="How navigable are the rivers of the Amazon basin today? A navigability index for 16,957 river reaches, '
         'updated in your browser from the latest SWOT satellite water levels.">',
         f'content="{en["description"]}">'),
        ('<p class="eyebrow" data-i18n="eyebrow">Amazon basin · SWOT satellite</p>',
         f'<p class="eyebrow" data-i18n="eyebrow">{en["eyebrow"]}</p>'),
        ('aria-label="Map of the navigability index of the Amazon basin"', f'aria-label="{en["mapLabel"]}"'),
        ('<p data-i18n-html="otherBasin">The same map for the <a href="congo.html">Congo basin</a>.</p>',
         f'<p data-i18n-html="otherBasin">{en["otherBasin"]}</p>'),
    ]
    for old, new in swaps:
        assert page.count(old) == 1, f"template: {old[:60]!r} not found once"
        page = page.replace(old, new)
    (SITE / f"{region}.html").write_text(page)


def write_strings(strings_by_region):
    """docs/navigability/regions.js: the words of the basin pages, read by i18n.js (REGION_STRINGS)"""
    body = json.dumps(strings_by_region, ensure_ascii=False, indent=2)
    (SITE / "regions.js").write_text(
        "// Written by tools/build_navigability_site.py: the page words of the atlas basins (en, fr).\n"
        f"export const ATLAS_STRINGS = {body};\n")


def atlas_entry(survey, region):
    """What the atlas shows of one basin: its area and outlet (the reach index), its reaches and its index today"""
    meta = navigation.region_reach_list(region)
    top = meta.loc[meta.facc_km2.idxmax()]
    tab = survey.table
    index = navigation.index_at(tab, survey.levels, pd.Timestamp(survey.as_of), survey.params)["index"]
    kept = survey.levels[survey.levels.reason == "kept"]
    median = float(index.median()) if index.notna().any() else None
    river = top.river_name if isinstance(top.river_name, str) else ""
    return {
        "key": region, "name": _both(survey.name),
        "area_km2": round(float(meta.facc_km2.max()), -3),
        "outlet": {"river": river, "lon": round(float(top.lon), 4), "lat": round(float(top.lat), 4)},
        "reaches": int(len(tab)), "with_index": int(index.notna().sum()), "median": None if median is None else round(median, 1),
        "levels": int(len(kept)), "first": f"{kept.time.min():%Y-%m-%d}", "as_of": f"{survey.as_of:%Y-%m-%d}",
    }


ATLAS_TEXT = {
    "en": dict(title="The 30 largest river basins, and Fiji", eyebrow="Virtual atlas · SWOT satellite",
               lede=("Each basin has its own navigability map, the same as the Congo's: every river reach coloured by "
                     "how high the water is today, between its lowest and highest level recorded by SWOT since 2023."),
               map="Map of the outlets of the 31 basins; the colour is the median index today",
               rank="Rank", basin="Basin", outlet="Outlet", area="Area (km²)", reaches="Reaches",
               index="Median index", levels="SWOT since", none="no index",
               note=("The basins are the largest river basins of the SWORD reach database, ranked by the drainage area at "
                     "their outlet (the reach index bundled with virtualgauge). Each page is a static copy of the Congo "
                     "map, judged in the browser with SWOT levels from Hydrocron. Data: SWOT L2 HR RiverSP Version D "
                     "(NASA/CNES, PO.DAAC); river network: SWORD v17b; country outlines: Natural Earth (public domain)."),
               ),
    "fr": dict(title="Les 30 plus grands bassins fluviaux, et Fidji", eyebrow="Atlas virtuel · satellite SWOT",
               lede=("Chaque bassin a sa carte de navigabilité, comme celle du Congo : chaque tronçon est coloré selon "
                     "le niveau de l'eau aujourd'hui, entre son niveau le plus bas et le plus haut enregistrés par SWOT "
                     "depuis 2023."),
               map="Carte des exutoires des 31 bassins ; la couleur est l'indice médian aujourd'hui",
               rank="Rang", basin="Bassin", outlet="Exutoire", area="Superficie (km²)", reaches="Tronçons",
               index="Indice médian", levels="SWOT depuis", none="pas d'indice",
               note=("Les bassins sont les plus grands bassins fluviaux de la base de tronçons SWORD, classés par la "
                     "surface drainée à leur exutoire (l'index de tronçons fourni avec virtualgauge). Chaque page est une "
                     "copie de la carte du Congo, jugée dans le navigateur avec les niveaux SWOT de Hydrocron. Données : "
                     "SWOT L2 HR RiverSP version D (NASA/CNES, PO.DAAC) ; réseau : SWORD v17b ; contours des pays : "
                     "Natural Earth (domaine public)."),
               ),
}


def _bi(en, fr):
    """A text in both languages: one span is shown, the other hidden by the page's lang attribute"""
    return f'<span lang="en">{en}</span><span lang="fr">{fr}</span>'


def write_atlas(entries):
    """atlas.html (static table, both languages) and data/atlas.json (the outlets, for the map)"""
    entries = sorted(entries, key=lambda e: -e["area_km2"])
    for rank, e in enumerate(entries, 1):
        e["rank"] = rank
        e["href"] = f"{e['key']}.html"
    (SITE / "data" / "atlas.json").write_text(json.dumps({"basins": entries, "bands": _atlas_bands()},
                                                         ensure_ascii=False, separators=(",", ":")))
    t_en, t_fr = ATLAS_TEXT["en"], ATLAS_TEXT["fr"]

    def num(text):
        return f'<td class="num">{text}</td>'

    rows = []
    for e in entries:
        en, fr = e["name"]["en"], e["name"]["fr"]
        river = e["outlet"]["river"] or "—"
        if e["median"] is None:
            index = f'<span class="tag">{t_en["none"]}</span>'
            index_fr = f'<span class="tag">{t_fr["none"]}</span>'
        else:
            index = index_fr = f"{e['median']:.0f}"
        cells = [f'<td class="num">{e["rank"]}</td>',
                 f'<td><a href="{e["href"]}">{_bi(en, fr)}</a></td>',
                 f"<td>{_bi(river, river)}</td>",
                 num(f"{e['area_km2']:,.0f}".replace(",", " ")),
                 num(f"{e['reaches']:,}".replace(",", " ")),
                 num(_bi(index, index_fr)),
                 num(f"{e['first'][:4]}–{e['as_of'][:4]}")]
        rows.append("<tr>" + "".join(cells) + "</tr>")
    head = ""
    for k in ("rank", "basin", "outlet", "area", "reaches", "index", "levels"):
        cls = ' class="num"' if k in ("rank", "area", "reaches", "index", "levels") else ""
        head += f'<th scope="col"{cls}>{_bi(t_en[k], t_fr[k])}</th>'
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t_en["title"]} — virtual atlas · {t_fr["title"]}</title>
<meta name="description" content="{t_en["lede"]}">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%231c5cab'/%3E%3Cpath d='M5 21c4-6 7-6 11 0s7 6 11 0' fill='none' stroke='%23fff' stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E">
<link rel="stylesheet" href="vendor/leaflet/leaflet.css">
<link rel="stylesheet" href="style.css">
</head>
<body class="atlas-page">
<main class="atlas">
  <header class="atlas-head">
    <div class="head-top">
      <p class="eyebrow">{_bi(t_en["eyebrow"], t_fr["eyebrow"])}</p>
      <div class="lang" role="group" aria-label="Language">
        <button data-lang="en" aria-pressed="true" lang="en" title="English">EN</button>
        <button data-lang="fr" aria-pressed="false" lang="fr" title="Français">FR</button>
      </div>
    </div>
    <h1>{_bi(t_en["title"], t_fr["title"])}</h1>
    <p class="lede">{_bi(t_en["lede"], t_fr["lede"])}</p>
    <p class="home"><a href="index.html">{_bi("← Front page", "← Accueil")}</a></p>
  </header>
  <section class="atlas-map-wrap">
    <div id="atlas-map" role="img" aria-label="{t_en["map"]}"></div>
    <p class="hint">{_bi(t_en["map"], t_fr["map"])}</p>
  </section>
  <section class="atlas-table-wrap">
    <table class="atlas-table">
      <thead><tr>{head}</tr></thead>
      <tbody>
        {chr(10).join("        " + r for r in rows)}
      </tbody>
    </table>
    <p class="hint">{_bi(t_en["note"], t_fr["note"])}</p>
  </section>
</main>
<script src="vendor/leaflet/leaflet.js"></script>
<script type="module" src="atlas.js"></script>
</body>
</html>
"""
    (SITE / ATLAS).write_text(page)


FRONT_TEXT = {
    "en": dict(title="Navigable rivers from space", eyebrow="Virtual atlas · SWOT satellite",
               lede=("SWOT is a satellite that measures the water surface of the rivers, again and again, since July 2023. "
                     "For each river reach, the navigability index says where today's water level stands between the lowest "
                     "and the highest level SWOT has recorded: 0 is the lowest, 100 the highest."),
               open="Open the virtual atlas", basins="The basins",
               basins_note="Each basin has its own map, the same as the Congo's. Largest first.",
               reaches="reaches", index="index", none="no index",
               about="How to read it",
               about_text=("The index does not measure the depth of the water, nor whether a particular boat can pass. "
                           "It compares each reach with its own record."),
               credits=("Levels: SWOT L2 HR RiverSP reach product, Version D (NASA/CNES, PO.DAAC), through Hydrocron. "
                        "River network: SWORD v17b. Made with virtualgauge.")),
    "fr": dict(title="Rivières navigables vues de l'espace", eyebrow="Atlas virtuel · satellite SWOT",
               lede=("SWOT est un satellite qui mesure la surface de l'eau des rivières, encore et encore, depuis juillet 2023. "
                     "Pour chaque tronçon, l'indice de navigabilité dit où se situe le niveau d'eau d'aujourd'hui entre le plus "
                     "bas et le plus haut niveau enregistrés par SWOT : 0 est le plus bas, 100 le plus haut."),
               open="Ouvrir l'atlas virtuel", basins="Les bassins",
               basins_note="Chaque bassin a sa propre carte, comme celle du Congo. Du plus grand au plus petit.",
               reaches="tronçons", index="indice", none="pas d'indice",
               about="Comment la lire",
               about_text=("L'indice ne mesure pas la profondeur de l'eau, ni si un bateau donné peut passer. "
                           "Il compare chaque tronçon à son propre historique."),
               credits=("Niveaux : produit SWOT L2 HR RiverSP, version D (NASA/CNES, PO.DAAC), via Hydrocron. "
                        "Réseau : SWORD v17b. Réalisé avec virtualgauge.")),
}


def write_front(entries):
    """index.html: the front page. Every basin of the atlas, largest first, each linked to its page."""
    t_en, t_fr = FRONT_TEXT["en"], FRONT_TEXT["fr"]
    cards = []
    for e in entries:
        en, fr = e["name"]["en"], e["name"]["fr"]
        if e["median"] is None:
            index = _bi(t_en["none"], t_fr["none"])
        else:
            index = _bi(f'{t_en["index"]} {e["median"]:.0f}', f'{t_fr["index"]} {e["median"]:.0f}')
        area = f"{e['area_km2']:,.0f}".replace(",", " ")
        reaches = f"{e['reaches']:,}".replace(",", " ")
        meta = _bi(f"{area} km² · {reaches} {t_en['reaches']}", f"{area} km² · {_fr_count(e['reaches'])} {t_fr['reaches']}")
        cards.append(f'      <li><a href="{e["href"]}">{_bi(en, fr)}<small>{meta} · {index}</small></a></li>')
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t_en["title"]} · {t_fr["title"]}</title>
<meta name="description" content="{t_en["lede"]}">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%231c5cab'/%3E%3Cpath d='M5 21c4-6 7-6 11 0s7 6 11 0' fill='none' stroke='%23fff' stroke-width='3' stroke-linecap='round'/%3E%3Cpath d='M5 13c4-6 7-6 11 0s7 6 11 0' fill='none' stroke='%2386b6ef' stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E">
<link rel="stylesheet" href="style.css">
</head>
<body class="atlas-page front-page">
<main class="atlas front">
  <header class="atlas-head">
    <div class="head-top">
      <p class="eyebrow">{_bi(t_en["eyebrow"], t_fr["eyebrow"])}</p>
      <div class="lang" role="group" aria-label="Language">
        <button data-lang="en" aria-pressed="true" lang="en" title="English">EN</button>
        <button data-lang="fr" aria-pressed="false" lang="fr" title="Français">FR</button>
      </div>
    </div>
    <h1>{_bi(t_en["title"], t_fr["title"])}</h1>
    <p class="lede">{_bi(t_en["lede"], t_fr["lede"])}</p>
    <p class="front-actions"><a class="button" href="atlas.html">{_bi(t_en["open"], t_fr["open"])}</a></p>
  </header>
  <section class="front-basins" aria-labelledby="h-basins">
    <h2 id="h-basins">{_bi(t_en["basins"], t_fr["basins"])}</h2>
    <p class="hint">{_bi(t_en["basins_note"], t_fr["basins_note"])}</p>
    <ul class="front-grid">
{chr(10).join(cards)}
    </ul>
  </section>
  <section class="front-about" aria-labelledby="h-about">
    <h2 id="h-about">{_bi(t_en["about"], t_fr["about"])}</h2>
    <p>{_bi(t_en["about_text"], t_fr["about_text"])}</p>
    <p class="hint">{_bi(t_en["credits"], t_fr["credits"])} <a href="https://github.com/simreaney/virtualgauge">GitHub</a></p>
  </section>
</main>
<script type="module" src="front.js"></script>
</body>
</html>
"""
    (SITE / "index.html").write_text(page)


def _atlas_bands():
    return {"bands": [{"from": lo, "colour": c, "label": _both_key(key)} for lo, key, c in navigation.BANDS],
            "no_index_colour": navigation.NO_INDEX_C, "no_index": _both_key("nv_no_index")}


def main(regions=BASINS, cache="cache", download=True):
    vg.configure(cache_dir=cache, offline=not download)
    vg.set_language("en")
    data = SITE / "data"
    data.mkdir(parents=True, exist_ok=True)
    for region in regions:
        survey = vg.river_survey(region, download=download)
        print(survey)
        if survey.error:
            raise SystemExit(f"{region}: {survey.error}")
        built = build(survey)
        built["atlas"] = atlas_entry(survey, region)
        out = data / f"{region}.json"
        out.write_text(json.dumps(built, separators=(",", ":"), allow_nan=False))
        if region in BUNDLED:
            shutil.copy2(store.bundle_dir() / "locations" / f"{region}_countries.geojson", data / f"{region}_countries.geojson")
        else:
            (data / f"{region}_countries.geojson").write_text(json.dumps(basin_outline(region, built["reaches"]),
                                                                        separators=(",", ":"), ensure_ascii=False))
        print(f"{out.relative_to(ROOT)}  {out.stat().st_size / 1e6:.2f} MB, levels to {survey.as_of:%Y-%m-%d}")
    (data / "qgis.json").write_text(json.dumps(qgis_styles(), separators=(",", ":"), ensure_ascii=False))
    # the pages and the atlas: every basin with a data file (so a rebuild of one basin keeps the others)
    done = [r for r in BASINS if (data / f"{r}.json").exists()]
    strings, entries = {}, []
    for region in done:
        info = json.loads((data / f"{region}.json").read_text())
        if "atlas" not in info:                       # written before the atlas: rebuild it to include it
            print(f"{region}: no atlas summary yet (rebuild this basin)")
            continue
        entries.append(info["atlas"])
        if region not in BUNDLED:
            strings[region] = basin_strings(info["name"], len(info["reaches"]["id"]))
            write_page(region, strings[region])
    write_strings(strings)
    write_atlas(entries)
    write_front(sorted(entries, key=lambda e: -e["area_km2"]))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    regions = [a for a in args if a in BASINS] or BASINS
    folders = [a for a in args if a not in BASINS]
    main(regions, *folders[:1], download="--no-download" not in sys.argv)
