// SIG Invest viewer: MapLibre GL JS basemap + deck.gl layers over the local API.
// Plain ES module; maplibregl and deck are loaded as globals by index.html.

import { initZones, onZoneClick, zoneDeckLayers, zoneTooltip } from "./zones.js";
import { addToEnglobe, analyzeParcel, initSites, isDrawing, siteDeckLayers } from "./sites.js";

const CENTER = [-75.5138, 5.0689];
const BASEMAP = "https://tiles.openfreemap.org/styles/liberty";

const THEME_LABEL = {
  zoning: "Norma urbana",
  land_class: "Clasificación del suelo",
  risk: "Amenaza y riesgo",
  protection: "Protección ambiental",
  road_plan: "Plan vial",
  value_capture: "Plusvalía",
  boundary: "Límites",
  parcels: "Catastro",
};
const THEME_ORDER = ["parcels", "zoning", "land_class", "value_capture", "protection", "risk",
  "road_plan", "boundary"];

const CLASS_COLOR = {
  mixed_use: [244, 140, 6], residential: [250, 204, 21], industrial: [139, 92, 246],
  structuring_axis: [220, 38, 38],
};
const THEME_COLOR = {
  zoning: [180, 180, 180], land_class: [34, 197, 94], risk: [220, 38, 38],
  protection: [37, 99, 235], road_plan: [55, 65, 81], value_capture: [217, 70, 239],
  boundary: [17, 24, 39], parcels: [90, 90, 90],
};
const DEFAULT_ON = new Set(["mzl.u.zoning", "parcels", "mzl.u.perimeter",
  "mzl.u.hydraulic_protection", "mzl.u.atg", "mzl.u.flood_geologic_setback"]);

const CANONICAL_ES = {
  mixed_use: "Usos mixtos", residential: "Residencial", industrial: "Industrial",
  structuring_axis: "Eje estructurante", development: "Desarrollo",
  consolidation: "Consolidación", conservation: "Conservación",
  integral_upgrading: "Mejoramiento integral", renewal_reactivation: "Renovación – reactivación",
  renewal_redevelopment: "Renovación – redesarrollo",
};

const state = { layers: [], visible: new Set(DEFAULT_ON), selected: null, legend: null,
  auctions: [], auctionsOn: true, listings: [], listingsOn: true };

const KIND_ES = { apartment: "Apartamento", house: "Casa", lot: "Lote", farm: "Predio rural",
  commercial: "Local", office: "Oficina", warehouse: "Bodega", other: "Inmueble", unknown: "Inmueble" };
const PROCESS_ES = { ejecutivo: "Ejecutivo", ejecutivo_garantia_real: "Ejecutivo hipotecario",
  divisorio: "Divisorio", sucesion: "Sucesión", liquidacion: "Liquidación",
  restitucion: "Restitución", otro: "Otro" };
const GEOCODE_ES = { registry_number: "por matrícula", cadastral_code: "por código catastral",
  cadastral_code_prefix: "por código catastral (aprox.)", address_cadastre: "por dirección",
  address_same_block: "por dirección (misma cuadra)", municipality_seat: "solo municipio (aprox.)",
  address_cadastre_ambiguous: "por dirección (varios predios)", not_located: "sin ubicar",
  source_point: "punto marcado a mano (aprox.)" };

const map = new maplibregl.Map({
  container: "map",
  style: BASEMAP,
  center: CENTER,
  zoom: 13,
  attributionControl: { compact: false },
});
map.addControl(new maplibregl.NavigationControl(), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");

const overlay = new deck.MapboxOverlay({ interleaved: false, layers: [] });
map.addControl(overlay);

function colorFor(layer, props) {
  if (layer.theme === "zoning") return CLASS_COLOR[props.canonical_class] || THEME_COLOR.zoning;
  return THEME_COLOR[layer.theme] || [120, 120, 120];
}

function deckLayers() {
  const out = [...zoneDeckLayers()]; // zone hexagons under everything else
  // Draw order: overlays first, parcel outlines on top so they stay visible and clickable.
  const rank = (l) => (l.key === "parcels" ? 99 : THEME_ORDER.indexOf(l.theme));
  const ordered = [...state.layers].sort((a, b) => rank(a) - rank(b));
  for (const layer of ordered) {
    if (!state.visible.has(layer.key) || !layer.loaded) continue;
    const isParcels = layer.key === "parcels";
    const isLine = layer.theme === "road_plan";
    const outlineOnly = layer.theme === "boundary" || isParcels;
    out.push(new deck.MVTLayer({
      id: `mvt-${layer.key}`,
      data: `/tiles/${layer.key}/{z}/{x}/{y}.pbf`,
      minZoom: isParcels ? 14 : (layer.loaded > 5000 ? 12 : 0),
      maxZoom: 16,
      binary: false,
      pickable: true,
      autoHighlight: isParcels,
      highlightColor: [31, 111, 235, 90],
      filled: !outlineOnly && !isLine,
      stroked: true,
      lineWidthUnits: "pixels",
      getLineWidth: isLine ? 2 : (outlineOnly ? 1 : 0.6),
      getFillColor: (f) => [...colorFor(layer, f.properties), layer.theme === "zoning" ? 90 : 70],
      getLineColor: (f) => [...colorFor(layer, f.properties), isParcels ? 140 : 200],
      updateTriggers: { getFillColor: layer.key },
    }));
  }
  if (state.listingsOn && state.listings.length) {
    out.push(new deck.ScatterplotLayer({
      id: "listings",
      data: state.listings,
      pickable: true,
      stroked: true,
      radiusUnits: "pixels",
      getPosition: (f) => f.geometry.coordinates,
      getRadius: 6,
      getFillColor: (f) => (f.properties.last_drop_pct ? [22, 163, 74, 230] : [14, 116, 144, 210]),
      getLineColor: [255, 255, 255, 255],
      lineWidthUnits: "pixels",
      getLineWidth: 1.5,
    }));
  }
  if (state.auctionsOn && state.auctions.length) {
    out.push(new deck.ScatterplotLayer({
      id: "auctions",
      data: state.auctions,
      pickable: true,
      stroked: true,
      radiusUnits: "pixels",
      getPosition: (f) => f.geometry.coordinates,
      getRadius: (f) => (f.properties.in_band ? 11 : 7),
      getFillColor: (f) => (f.properties.status === "closed" ? [150, 150, 150, 160]
        : f.properties.in_band ? [234, 88, 12, 230] : [124, 58, 237, 200]),
      getLineColor: (f) => (f.properties.geocode_confidence < 0.5 ? [250, 204, 21, 255]
        : [255, 255, 255, 255]),
      lineWidthUnits: "pixels",
      getLineWidth: (f) => (f.properties.geocode_confidence < 0.5 ? 3 : 1.5),
    }));
  }
  out.push(...siteDeckLayers());
  if (state.selected) {
    out.push(new deck.GeoJsonLayer({
      id: "selected",
      data: state.selected,
      stroked: true,
      filled: true,
      getFillColor: [31, 111, 235, 40],
      getLineColor: [31, 111, 235, 255],
      lineWidthUnits: "pixels",
      getLineWidth: 3,
    }));
  }
  return out;
}

function refresh() {
  overlay.setProps({ layers: deckLayers(), onClick: onMapClick, getTooltip });
}

function getTooltip({ object, layer }) {
  if (!object || !layer) return null;
  if (layer.id === "zones") return zoneTooltip(object);
  const p = object.properties || {};
  if (layer.id === "mvt-parcels") return `Predio ${p.npn || ""}`;
  if (layer.id === "listings") {
    return `Anuncio · ${KIND_ES[p.kind] || "Inmueble"} · ${p.barrio || p.municipality || ""}\n` +
      `Pide ${money(p.price)}${p.price_per_m2 ? ` · ${money(p.price_per_m2)}/m²` : ""}`;
  }
  if (layer.id === "auctions") {
    return `Remate · ${KIND_ES[p.kind] || "Inmueble"} · ${p.municipality || ""}\n` +
      `Avalúo ${money(p.appraisal)} · ${p.auction_at ? p.auction_at.slice(0, 10) : "sin fecha"}`;
  }
  const parts = [p.local_class, p.norm_code, p.treatment && CANONICAL_ES[p.treatment]]
    .filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

async function onMapClick(info) {
  if (isDrawing()) return true; // clicks add vertices (handled in sites.js)
  if (info.object && info.layer && info.layer.id === "auctions") {
    renderAuction(info.object);
    return true;
  }
  if (info.object && info.layer && info.layer.id === "listings") {
    renderListing(info.object);
    return true;
  }
  if (info.object && info.layer && info.layer.id === "mvt-parcels") {
    await showParcel(info.object.properties.npn, false);
    return true;
  }
  if (info.object && info.layer && info.layer.id === "zones") {
    await onZoneClick(info.object);
    return true;
  }
  return false;
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const tag = (kind) => kind === "estimated"
  ? '<span class="tag est">estimado</span>' : '<span class="tag obs">observado</span>';
const fmt = (n, d = 0) => (n == null ? "—" : Number(n).toLocaleString("es-CO",
  { maximumFractionDigits: d }));

function renderParcel(feature) {
  const p = feature.properties;
  const ids = p.identifiers || {};
  const a = p.attributes || {};
  const zoning = p.overlays.filter((o) => o.theme === "zoning");
  const others = p.overlays.filter((o) => o.theme !== "zoning" && o.theme !== "boundary");
  const z = zoning.sort((x, y) => (y.overlap_m2 || 0) - (x.overlap_m2 || 0));
  let html = `<dl>
    <dt>NPN</dt><dd>${esc(p.npn)}</dd>
    <dt>Código catastral</dt><dd>${esc(p.local_id)}</dd>
    ${ids.ficha ? `<dt>Ficha</dt><dd>${esc(ids.ficha)}</dd>` : ""}
    ${ids.matricula ? `<dt>Matrícula</dt><dd>${esc(ids.matricula)}</dd>` : ""}
    <dt>Área calculada</dt><dd>${fmt(p.area_m2, 1)} m² ${tag("estimated")}</dd>
    <dt>Área catastro (geo)</dt><dd>${fmt(p.area_reported_m2, 1)} m² ${tag("observed")}</dd>
    ${a.area_lote_privada_m2 != null ? `<dt>Área lote (ficha)</dt><dd>${fmt(a.area_lote_privada_m2, 1)} m² ${tag("observed")}</dd>` : ""}
    ${a.area_construida_m2 != null ? `<dt>Área construida</dt><dd>${fmt(a.area_construida_m2, 1)} m² ${tag("observed")}</dd>` : ""}
    ${a.destino_economico != null ? `<dt>Destino económico</dt><dd>${esc(a.destino_economico)} ${tag("observed")}</dd>` : ""}
    ${a.vigencia_catastral ? `<dt>Vigencia catastral</dt><dd>${esc(a.vigencia_catastral)}</dd>` : ""}
  </dl>`;
  html += "<h3>Norma urbana (POT)</h3>";
  if (!z.length) html += '<p class="muted">Sin norma urbana en la base (¿suelo rural?).</p>';
  for (const o of z) {
    html += `<div class="overlay" style="border-color:rgb(${(CLASS_COLOR[o.canonical_class] || [180, 180, 180]).join(",")})">
      <b>${esc(o.norm_code || "")} · ${esc(o.treatment_local || CANONICAL_ES[o.treatment] || o.treatment || "")} · ${esc(o.local_class || "")}</b>
      Área de actividad: ${esc(CANONICAL_ES[o.canonical_class] || o.canonical_class || "—")} ${tag("observed")}<br>
      Ámbito normativo: ${esc(o.norm_code || "—")} · subámbito ${esc(o.sub_norm_code || "—")}<br>
      Tratamiento: ${esc(CANONICAL_ES[o.treatment] || o.treatment || "—")}<br>
      Cubre ${fmt(o.overlap_m2)} m² (${fmt(o.overlap_pct, 1)} %) ${tag("estimated")}
    </div>`;
  }
  const r = p.restrictions;
  if (r) {
    html += `<h3>Restricciones (sin doble conteo)</h3><dl>
      <dt>Área con restricciones (unión)</dt><dd>${fmt(r.union_m2)} m² (${fmt(r.union_pct, 1)} %) ${tag("estimated")}</dd>
      <dt>Área libre de restricciones poligonales</dt><dd>${fmt(r.free_m2)} m² ${tag("estimated")}</dd>
    </dl><p class="muted">${esc(r.note)}</p>`;
  }
  html += "<h3>Deslizamiento (planos U-4 y U-5)</h3>";
  const samples = p.raster_samples || [];
  if (!samples.length) {
    html += `<p class="muted">Estos planos solo existen como imagen. Se consultan bajo pedido
      (unos 20 puntos del lote, ~30 s, una consulta por segundo al servidor municipal).</p>
      <button type="button" id="btn-raster" class="small">Consultar deslizamiento</button>`;
  } else {
    const LV = { low: "Baja", medium: "Media", high: "Alta" };
    for (const s of samples) {
      const parts = Object.entries(s.distribution).sort()
        .map(([k, v]) => `${esc(LV[k] || k)} ${fmt(v)} %`).join(" · ");
      const name = s.layer_key.endsWith("hazard") ? "Amenaza (U-4)" : "Riesgo indicativo (U-5)";
      html += `<div class="overlay" style="border-color:rgb(220,38,38)"><b>${name}</b>
        ${parts || "sin datos"} ${tag("estimated")}<br>
        <span class="muted">${esc(s.method)} · ${esc(s.labels_status)}</span></div>`;
    }
  }
  html += "<h3>Riesgo, protección y otras afectaciones</h3>";
  if (!others.length) html += '<p class="muted">Ninguna capa cargada cruza este predio.</p>';
  for (const o of others) {
    const color = THEME_COLOR[o.theme] || [120, 120, 120];
    const amount = o.overlap_m2 != null
      ? `Cruza ${fmt(o.overlap_m2)} m² (${fmt(o.overlap_pct, 1)} %) ${tag("estimated")}`
      : `Tramo más cercano a ${fmt(o.distance_m)} m ${tag("estimated")}`;
    html += `<div class="overlay" style="border-color:rgb(${color.join(",")})">
      <b>${esc(o.title)}${o.label ? ` · ${esc(o.label)}` : ""}</b>
      ${esc(THEME_LABEL[o.theme] || o.theme)}${o.plan_code ? ` · plano ${esc(o.plan_code)}` : ""}
      ${o.local_class ? ` · ${esc(o.local_class)}` : ""}<br>${amount}
    </div>`;
  }
  html += `<div class="btnrow">
      <button type="button" id="btn-site-parcel" class="small">🔎 Análisis completo de este predio</button>
      <button type="button" id="btn-englobe" class="small">➕ Sumar al englobe</button></div>`;
  html += `<p class="warn">${esc(p.warning)}</p>
    <p class="muted">Fuente: <a href="${esc(p.source_ref)}" target="_blank" rel="noopener">capa
    catastral</a> · consultado ${esc((p.retrieved_at || "").slice(0, 10))}</p>`;
  document.getElementById("info-body").innerHTML = html;
  document.getElementById("info").hidden = false;
  document.getElementById("btn-site-parcel").addEventListener("click", () => analyzeParcel(p.npn));
  document.getElementById("btn-englobe").addEventListener("click", () => addToEnglobe(p.npn));
  const btn = document.getElementById("btn-raster");
  if (btn) {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Consultando… (~30 s)";
      const r = await fetch(`/parcels/${encodeURIComponent(p.npn)}/raster-samples`);
      if (!r.ok) { btn.textContent = "No se pudo consultar"; return; }
      await showParcel(p.npn, false);
    });
  }
}

async function showParcel(code, fly) {
  const msg = document.getElementById("search-msg");
  msg.textContent = "";
  const res = await fetch(`/parcels/${encodeURIComponent(code)}`);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    msg.textContent = body.detail || `No se encontró el predio (${res.status}).`;
    return;
  }
  const feature = await res.json();
  state.selected = feature;
  renderParcel(feature);
  loadInterpretation(feature.properties.npn);
  refresh();
  if (fly) {
    const { lon, lat } = feature.properties;
    map.flyTo({ center: [lon, lat], zoom: 17 });
  }
}

function renderLayerList() {
  const byTheme = {};
  for (const l of state.layers) (byTheme[l.theme] ||= []).push(l);
  let html = "";
  for (const theme of THEME_ORDER) {
    const items = (byTheme[theme] || []).filter((l) => l.loaded);
    if (!items.length) continue;
    html += `<div class="group">${esc(THEME_LABEL[theme] || theme)}</div>`;
    for (const l of items) {
      const c = (theme === "zoning" ? [244, 140, 6] : THEME_COLOR[theme]) || [120, 120, 120];
      html += `<div class="layer">
        <input type="checkbox" id="l-${esc(l.key)}" data-key="${esc(l.key)}"
               ${state.visible.has(l.key) ? "checked" : ""}>
        <span class="swatch" style="background:rgb(${c.join(",")})"></span>
        <label for="l-${esc(l.key)}">${esc(l.title)}${l.plan_code ? ` <span class="count">${esc(l.plan_code)}</span>` : ""}</label>
        <span class="count" title="${l.loaded > 5000 || l.key === "parcels" ? "visible al acercarse" : ""}">${fmt(l.loaded)}${l.loaded > 5000 || l.key === "parcels" ? " 🔍" : ""}</span>
      </div>`;
    }
  }
  const list = document.getElementById("layer-list");
  list.innerHTML = html || '<p class="muted">Aún no hay capas cargadas.</p>';
  list.querySelectorAll("input[type=checkbox]").forEach((el) => {
    el.addEventListener("change", () => {
      if (el.checked) state.visible.add(el.dataset.key); else state.visible.delete(el.dataset.key);
      refresh();
    });
  });
}

document.getElementById("search").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const q = document.getElementById("q").value.trim();
  if (q) showParcel(q, true);
});

function applyLegendColors(legend) {
  for (const [k, v] of Object.entries(legend.themes || {})) THEME_COLOR[k] = v.color;
  for (const [k, v] of Object.entries(legend.zoning_classes || {})) {
    if (k !== "_other") CLASS_COLOR[k] = v.color;
    else THEME_COLOR.zoning = v.color;
  }
}

function renderLegend(legend) {
  const sw = (c, line) => `<span class="swatch${line ? " line" : ""}" style="background:rgb(${c.join(",")})"></span>`;
  let html = `<p class="muted">${esc(legend.intro || "")}</p>`;
  html += '<div class="group">Norma urbana · área de actividad</div>';
  for (const v of Object.values(legend.zoning_classes || {})) {
    html += `<div class="item">${sw(v.color)}<div><b>${esc(v.label)}</b> ${esc(v.text)}</div></div>`;
  }
  html += '<div class="group">Capas</div>';
  for (const v of Object.values(legend.themes || {})) {
    html += `<div class="item">${sw(v.color, v.symbol === "line")}<div><b>${esc(v.label)}</b> ${esc(v.text)}</div></div>`;
  }
  if (legend.selected) {
    html += `<div class="item">${sw(legend.selected.color, true)}<div>${esc(legend.selected.text)}</div></div>`;
  }
  for (const m of legend.missing || []) html += `<p class="muted">No disponible: ${esc(m)}</p>`;
  document.getElementById("legend-body").innerHTML = html;
}

const SEMAFORO_ES = { verde: "Verde", amarillo: "Amarillo", rojo: "Rojo" };
const LIST_TITLES = [
  ["puntos_a_favor", "A favor"],
  ["puntos_en_contra", "En contra"],
  ["que_falta_verificar", "Qué falta verificar"],
  ["siguientes_analisis", "Siguientes análisis sugeridos"],
];

function factTip(facts) {
  return (facts || []).map((f) => `${f.key} = ${f.value} (${f.valuation === "estimated" ? "estimado" : "observado"}; fuente: ${f.source})`).join("\n");
}

function renderInterpretation(r) {
  const s = r.semaforo;
  let html = `<div class="semaforo ${esc(s.color)}"><span class="dot"></span>
    <div><b>Semáforo: ${esc(SEMAFORO_ES[s.color] || s.color)}</b><br>${s.reasons.map(esc).join("<br>")}</div></div>
    <p class="headline">${esc(r.headline)}</p>
    <p class="muted">Confianza de la interpretación: ${esc(r.confianza)} · pase el mouse sobre cada punto para ver el dato y su fuente.</p>`;
  for (const [key, title] of LIST_TITLES) {
    const items = r[key] || [];
    if (!items.length) continue;
    html += `<h3>${esc(title)}</h3><ul class="interp">`;
    for (const it of items) html += `<li title="${esc(factTip(it.facts))}">${esc(it.text)}</li>`;
    html += "</ul>";
  }
  if ((r.que_significa || []).length) {
    html += "<h3>¿Qué significa?</h3>";
    for (const g of r.que_significa) {
      html += `<details class="term"><summary>${esc(g.termino)}</summary><p>${esc(g.explicacion)}</p></details>`;
    }
  }
  html += `<p class="warn">${esc(r.disclaimer)}</p>`;
  document.getElementById("interp-body").innerHTML = html;
}

async function loadInterpretation(code) {
  const box = document.getElementById("interp-body");
  box.innerHTML = '<p class="muted">Calculando…</p>';
  const res = await fetch(`/parcels/${encodeURIComponent(code)}/interpretation`);
  if (!res.ok) {
    box.innerHTML = '<p class="muted">Interpretación no disponible para este predio.</p>';
    return;
  }
  renderInterpretation(await res.json());
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".tabpane").forEach((p) => { p.hidden = p.id !== btn.dataset.tab; });
  });
});

const money = (v) => (v == null ? "—" : "$" + Number(v).toLocaleString("es-CO",
  { maximumFractionDigits: 0 }));

function auctionQuery() {
  const v = (id) => document.getElementById(id);
  const q = new URLSearchParams({
    band_min: String(Math.round(Number(v("auc-min").value || 0) * 1e6)),
    band_max: String(Math.round(Number(v("auc-max").value || 0) * 1e6)),
    include_closed: String(v("auc-closed").checked),
    only_band: String(v("auc-band").checked),
  });
  if (v("auc-from").value) q.set("date_from", v("auc-from").value);
  if (v("auc-to").value) q.set("date_to", v("auc-to").value);
  return q;
}

async function loadAuctions() {
  const list = document.getElementById("auction-list");
  try {
    const res = await fetch(`/auctions?${auctionQuery()}`);
    if (!res.ok) throw new Error(res.statusText);
    state.auctions = (await res.json()).features;
  } catch (e) {
    list.innerHTML = '<p class="muted">No se pudieron cargar los remates.</p>';
    return;
  }
  const inBand = state.auctions.filter((f) => f.properties.in_band).length;
  list.innerHTML = `<p class="muted">${state.auctions.length} remates · ${inBand} en el rango</p>` +
    state.auctions.map((f, i) => {
      const p = f.properties;
      return `<div class="auc-item ${p.in_band ? "band" : ""}" data-i="${i}">
        <span class="when">${esc(p.auction_at ? p.auction_at.slice(0, 10) : "sin fecha")}</span>
        · ${esc(KIND_ES[p.kind] || "Inmueble")} · ${esc(p.municipality || "")}<br>
        Avalúo ${money(p.appraisal)} · Base ${money(p.base_value)}
        ${p.in_band ? '<span class="badge band">rango</span>' : ""}
        ${p.geocode_confidence < 0.5 ? '<span class="badge low">ubicación aprox.</span>' : ""}
      </div>`;
    }).join("");
  list.querySelectorAll(".auc-item").forEach((el) => el.addEventListener("click", () => {
    const f = state.auctions[Number(el.dataset.i)];
    map.flyTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 15) });
    renderAuction(f);
  }));
  refresh();
}

function renderAuction(f) {
  const p = f.properties;
  const box = document.getElementById("auction-info");
  box.querySelector("h2").textContent = "Remate";
  const base = p.base_value != null
    ? `${money(p.base_value)}${p.base_pct ? ` (${fmt(p.base_pct)} %)` : ""} ${tag(p.base_valuation)}`
    : (p.base_pct ? `${fmt(p.base_pct)} % del avalúo` : "—");
  const rows = [
    ["Fecha del remate", p.auction_at ? p.auction_at.replace("T", " ").slice(0, 16) : "sin fecha"],
    ["Estado", { new: "Nuevo", updated: "Actualizado", closed: "Ya pasó" }[p.status] || p.status],
    ["Tipo", KIND_ES[p.kind] || "Inmueble"],
    ["Municipio", p.municipality || "—"],
    ["Avalúo", `${money(p.appraisal)} ${tag("observed")}`],
    ["Base", base],
    ["Para participar consignar", p.deposit_pct ? `${fmt(p.deposit_pct)} % del avalúo` : "—"],
    ["Parte que se remata", p.share_pct ? `${fmt(p.share_pct, 2)} % (cuota parte)` : "No indica cuota (se asume 100 %)"],
    ["Proceso", PROCESS_ES[p.process_type] || "—"],
    ["Juzgado", p.court || "—"],
    ["Radicado", p.radicado || "—"],
    ["Matrícula(s)", (p.matriculas || []).join(", ") || "—"],
    ["Dirección (normalizada)", p.address_norm || "—"],
    ["Ubicación en el mapa", `${GEOCODE_ES[p.geocode_method] || p.geocode_method} · confianza ${fmt(p.geocode_confidence, 2)}`],
    ["Modalidad", p.modality === "virtual" ? "Virtual" : (p.modality || "—")],
    ["Publicado", `${p.published_on || "—"}${p.times_published > 1 ? ` · ${p.times_published} avisos` : ""}`],
  ];
  if (p.assets && p.assets.length) {
    rows.splice(5, 0, ["Avalúo por bien", p.assets.map((a) =>
      `${a.matricula}: ${money(a.appraisal)}`).join(" · ") + " (el avalúo de arriba es la suma)"]);
  }
  const issues = p.issues.length
    ? `<p class="warn small">Datos por revisar: ${esc(p.issues.join(", "))}</p>` : "";
  document.getElementById("auction-body").innerHTML = `
    <p class="warn"><strong>⚠ Verificación obligatoria.</strong> ${esc(p.warning)}</p>
    ${issues}
    <table class="kv">${rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${
      k === "Avalúo" || k === "Base" ? v : esc(v)}</td></tr>`).join("")}</table>
    <p><a href="${esc(p.notice_url)}" target="_blank" rel="noopener noreferrer">Ver el aviso original
      en La Patria</a> (código ${esc(p.notice_code || "")})</p>`;
  box.hidden = false;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadListings() {
  const list = document.getElementById("listing-list");
  const v = (id) => document.getElementById(id).value;
  const q = new URLSearchParams();
  if (v("lst-kind")) q.set("kinds", v("lst-kind"));
  if (v("lst-min")) q.set("price_min", String(Math.round(Number(v("lst-min")) * 1e6)));
  if (v("lst-max")) q.set("price_max", String(Math.round(Number(v("lst-max")) * 1e6)));
  try {
    const res = await fetch(`/listings?${q}`);
    if (!res.ok) throw new Error(res.statusText);
    state.listings = (await res.json()).features;
  } catch (e) {
    list.innerHTML = '<p class="muted">No se pudieron cargar los anuncios.</p>';
    return;
  }
  list.innerHTML = state.listings.length
    ? `<p class="muted">${state.listings.length} anuncios</p>` + state.listings.map((f, i) => {
      const p = f.properties;
      return `<div class="auc-item" data-i="${i}">${esc(KIND_ES[p.kind] || "Inmueble")} ·
        ${esc(p.barrio || p.municipality || "")}<br>Pide ${money(p.price)}
        ${p.price_per_m2 ? ` · ${money(p.price_per_m2)}/m²` : ""}
        ${p.last_drop_pct ? `<span class="badge band">bajó ${fmt(p.last_drop_pct, 1)} %</span>` : ""}
        ${p.matches && p.matches.length ? '<span class="badge low">posible duplicado</span>' : ""}
      </div>`;
    }).join("")
    : '<p class="muted">Aún no hay anuncios. Copie la plantilla a data/listings/manual.csv.</p>';
  list.querySelectorAll(".auc-item").forEach((el) => el.addEventListener("click", () => {
    const f = state.listings[Number(el.dataset.i)];
    map.flyTo({ center: f.geometry.coordinates, zoom: Math.max(map.getZoom(), 15) });
    renderListing(f);
  }));
  refresh();
}

function renderListing(f) {
  const p = f.properties;
  const area = [p.area_built_m2 && `${fmt(p.area_built_m2, 1)} m² construidos`,
    p.area_land_m2 && `${fmt(p.area_land_m2, 1)} m² de lote`].filter(Boolean).join(" · ");
  const rows = [
    ["Precio pedido", money(p.price)],
    ["Precio por m²", p.price_per_m2 ? `${money(p.price_per_m2)} (pedido)` : "—"],
    ["Administración", p.admin_fee ? money(p.admin_fee) : "—"],
    ["Tipo", KIND_ES[p.kind] || "Inmueble"],
    ["Área", area || "—"],
    ["Habitaciones / baños / parqueaderos", [p.rooms, p.baths, p.parking].map((x) => x ?? "—").join(" / ")],
    ["Estrato", p.estrato ?? "—"],
    ["Barrio / municipio", [p.barrio, p.municipality].filter(Boolean).join(" · ") || "—"],
    ["Dirección (sin apto)", p.address_norm || "—"],
    ["Anunciante (empresa)", p.advertiser_company || "—"],
    ["Ubicación en el mapa", `${GEOCODE_ES[p.geocode_method] || p.geocode_method} · confianza ${fmt(p.geocode_confidence, 2)}`],
    ["Historial de precio", p.price_history.map((h) => `${h.on}: ${money(h.price)}`).join(" · ") || "—"],
    ["Posibles duplicados", (p.matches || []).map((m) =>
      `${m.channel === "auction" ? "remate" : "anuncio"} (${m.label}, ${fmt(m.score * 100)} %)`).join(" · ") || "ninguno"],
  ];
  document.getElementById("auction-body").innerHTML = `
    <p class="warn"><strong>${esc(p.label)}.</strong> Datos copiados de un portal; confirme
      con el anunciante.</p>
    <table class="kv">${rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</table>
    ${p.url ? `<p><a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">Ver el anuncio
      original</a> (${esc(p.portal)})</p>` : ""}`;
  const box = document.getElementById("auction-info");
  box.querySelector("h2").textContent = "Anuncio";
  box.hidden = false;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
}

document.getElementById("listing-filter").addEventListener("change", (ev) => {
  if (ev.target.id === "lst-on") {
    state.listingsOn = ev.target.checked;
    refresh();
    return;
  }
  loadListings();
});

document.getElementById("auction-filter").addEventListener("change", (ev) => {
  if (ev.target.id === "auc-on") {
    state.auctionsOn = ev.target.checked;
    refresh();
    return;
  }
  loadAuctions();
});

async function init() {
  initZones({ map, refresh });
  initSites({ map, refresh, showParcel });
  try {
    const lg = await fetch("/legend");
    if (lg.ok) {
      state.legend = await lg.json();
      applyLegendColors(state.legend);
      renderLegend(state.legend);
    }
  } catch (e) {
    console.warn("legend not loaded", e);
  }
  const res = await fetch("/layers");
  state.layers = await res.json();
  renderLayerList();
  refresh();
  loadAuctions();
  loadListings();
  const code = new URLSearchParams(location.search).get("predio");
  if (code) showParcel(code, true);
}

map.on("load", init);
