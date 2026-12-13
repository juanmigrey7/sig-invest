// "Analizar un área": draw a lot on the map, import a Google Earth KML/KMZ, or assemble
// cadastral parcels ("englobe"); then run /sites/{id}/analyze and show the report.

import { esc, fmt, reportHTML, suggestionsHTML } from "./site_report.js";

const ORTHO_URL = "https://sig.manizales.gov.co/wadmzl/rest/services/Ortofotomapas/" +
  "2020_ORTOFOLIDAR_2021/MapServer/export?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857" +
  "&size=256,256&format=jpg&transparent=false&f=image";

const S = {
  drawing: false,
  vertices: [], // [lon, lat] while drawing
  draft: null, // {name, geometry, origin, source_ref, notes}
  englobe: [], // NPNs to assemble
  site: null, // stored site feature
  report: null,
};
let ctx = null; // {map, refresh, showParcel}

const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ geometry helpers
function ringAreaM2(ring) {
  // Spherical excess approximation, good enough for a live "about" figure.
  const R = 6378137;
  let sum = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x1, y1] = ring[i];
    const [x2, y2] = ring[i + 1];
    sum += ((x2 - x1) * Math.PI / 180) * (2 + Math.sin(y1 * Math.PI / 180) + Math.sin(y2 * Math.PI / 180));
  }
  return Math.abs(sum * R * R / 2);
}

function geomAreaM2(g) {
  const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  return polys.reduce((a, p) => a + ringAreaM2(p[0]) - p.slice(1).reduce((b, h) => b + ringAreaM2(h), 0), 0);
}

function bboxOf(g) {
  const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  let b = [180, 90, -180, -90];
  for (const p of polys) for (const [x, y] of p[0]) b = [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)];
  return [[b[0], b[1]], [b[2], b[3]]];
}

// ------------------------------------------------------------------ map sources
function setDraftSource() {
  const feats = [];
  if (S.drawing && S.vertices.length) {
    const ring = [...S.vertices, S.vertices[0]];
    if (S.vertices.length >= 3) feats.push({ type: "Feature", geometry: { type: "Polygon", coordinates: [ring] }, properties: {} });
    else feats.push({ type: "Feature", geometry: { type: "LineString", coordinates: S.vertices }, properties: {} });
    for (const v of S.vertices) feats.push({ type: "Feature", geometry: { type: "Point", coordinates: v }, properties: {} });
  } else if (S.draft) {
    feats.push({ type: "Feature", geometry: S.draft.geometry, properties: {} });
  }
  ctx.map.getSource("draft")?.setData({ type: "FeatureCollection", features: feats });
}

function addMapSources(map) {
  map.addSource("ortho", { type: "raster", tiles: [ORTHO_URL], tileSize: 256, maxzoom: 20,
    attribution: "Ortofoto 2021 © Alcaldía de Manizales" });
  map.addLayer({ id: "ortho", type: "raster", source: "ortho", layout: { visibility: "none" } });
  map.addSource("draft", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  map.addLayer({ id: "draft-fill", type: "fill", source: "draft", filter: ["==", "$type", "Polygon"],
    paint: { "fill-color": "#f97316", "fill-opacity": 0.15 } });
  map.addLayer({ id: "draft-line", type: "line", source: "draft", filter: ["!=", "$type", "Point"],
    paint: { "line-color": "#f97316", "line-width": 3, "line-dasharray": [2, 1] } });
  map.addLayer({ id: "draft-pts", type: "circle", source: "draft", filter: ["==", "$type", "Point"],
    paint: { "circle-radius": 5, "circle-color": "#fff", "circle-stroke-color": "#f97316", "circle-stroke-width": 2 } });
}

export function setOrtho(on) {
  ctx.map.setLayoutProperty("ortho", "visibility", on ? "visible" : "none");
  $("ortho-on").checked = on;
}

// ------------------------------------------------------------------ deck layers (results)
export function siteDeckLayers() {
  if (!S.report) return [];
  const g = S.report.areas.geometry || {};
  const out = [];
  if (g.restricted) {
    out.push(new deck.GeoJsonLayer({ id: "site-restricted", data: g.restricted, filled: true, stroked: false,
      getFillColor: [220, 38, 38, 70] }));
  }
  const free = g.free_private || g.free; // show what is free AND private (excludes roads)
  if (free) {
    out.push(new deck.GeoJsonLayer({ id: "site-free", data: free, filled: true, stroked: true,
      getFillColor: [22, 163, 74, 70], getLineColor: [22, 163, 74, 255], lineWidthUnits: "pixels", getLineWidth: 1 }));
  }
  out.push(new deck.GeoJsonLayer({ id: "site-outline", data: S.report.site.geometry, filled: false, stroked: true,
    getLineColor: [249, 115, 22, 255], lineWidthUnits: "pixels", getLineWidth: 3 }));
  return out;
}

export const isDrawing = () => S.drawing;

// ------------------------------------------------------------------ drawing
function startDrawing() {
  S.drawing = true;
  S.vertices = [];
  S.draft = null;
  S.report = null;
  ctx.map.doubleClickZoom.disable();
  ctx.map.getCanvas().style.cursor = "crosshair";
  if (!$("ortho-on").checked) setOrtho(true);
  renderDraft();
  ctx.refresh();
}

function finishDrawing() {
  if (S.vertices.length < 3) {
    $("site-msg").textContent = "Marque al menos 3 puntos.";
    return;
  }
  S.drawing = false;
  ctx.map.getCanvas().style.cursor = "";
  setTimeout(() => ctx.map.doubleClickZoom.enable(), 300);
  S.draft = { name: $("site-name").value, origin: "drawn", notes: [],
    geometry: { type: "Polygon", coordinates: [[...S.vertices, S.vertices[0]]] } };
  setDraftSource();
  renderDraft();
}

function clearDraft() {
  S.drawing = false;
  S.vertices = [];
  S.draft = null;
  S.englobe = [];
  ctx.map.getCanvas().style.cursor = "";
  ctx.map.doubleClickZoom.enable();
  setDraftSource();
  renderDraft();
}

function onMapClick(e) {
  if (!S.drawing) return;
  S.vertices.push([e.lngLat.lng, e.lngLat.lat]);
  setDraftSource();
  renderDraft();
}

function onMapDblClick(e) {
  if (!S.drawing) return;
  e.preventDefault();
  // the double click also fired two clicks: drop the duplicate vertex
  if (S.vertices.length > 3) S.vertices.pop();
  finishDrawing();
}

function renderDraft() {
  const box = $("draft");
  const info = $("draft-info");
  const active = S.drawing || S.draft || S.englobe.length;
  box.hidden = !active;
  $("draw-undo").hidden = !S.drawing;
  $("draw-finish").hidden = !S.drawing;
  if (S.drawing) {
    const n = S.vertices.length;
    const area = n >= 3 ? geomAreaM2({ type: "Polygon", coordinates: [[...S.vertices, S.vertices[0]]] }) : 0;
    info.innerHTML = `Haga clic en cada esquina del lote (${n} punto${n === 1 ? "" : "s"}${n >= 3 ? `, ~${fmt(area)} m²` : ""}).
      Doble clic o "Terminar" para cerrar.`;
  } else if (S.draft) {
    info.innerHTML = `Área lista: ~${fmt(geomAreaM2(S.draft.geometry))} m² (aprox.)${S.draft.source_ref ? ` · ${esc(S.draft.source_ref)}` : ""}
      ${(S.draft.notes || []).map((n) => `<br><span class="muted">${esc(n)}</span>`).join("")}`;
  } else if (S.englobe.length) {
    info.innerHTML = `Englobe de ${S.englobe.length} predio(s): ${S.englobe.map((c) => `<code>${esc(c.slice(-12))}</code>`).join(" ")}
      <br><span class="muted">Siga sumando predios desde la ficha de cada uno.</span>`;
  }
  $("site-analyze").disabled = S.drawing || !(S.draft || S.englobe.length);
}

// ------------------------------------------------------------------ import
async function importFile(file) {
  const msg = $("site-msg");
  msg.textContent = "Leyendo archivo…";
  const res = await fetch(`/sites/parse?filename=${encodeURIComponent(file.name)}`, {
    method: "POST", body: await file.arrayBuffer() });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) { msg.textContent = body.detail || "No se pudo leer el archivo."; return; }
  msg.textContent = "";
  let area = body.areas[0];
  if (body.areas.length > 1) {
    const names = body.areas.map((a, i) => `${i + 1}. ${a.name}`).join("\n");
    const pick = Number(window.prompt(`El archivo trae ${body.areas.length} áreas. ¿Cuál analizar?\n${names}`, "1"));
    area = body.areas[Math.max(0, Math.min(body.areas.length - 1, (pick || 1) - 1))];
  }
  S.drawing = false;
  S.englobe = [];
  S.report = null;
  S.draft = { name: area.name, geometry: area.geometry, notes: area.notes,
    origin: file.name.toLowerCase().endsWith(".json") || file.name.toLowerCase().endsWith(".geojson") ? "geojson" : "kml",
    source_ref: file.name };
  if (!$("site-name").value) $("site-name").value = area.name;
  setDraftSource();
  renderDraft();
  ctx.refresh();
  ctx.map.fitBounds(bboxOf(area.geometry), { padding: 60, maxZoom: 18 });
}

// ------------------------------------------------------------------ englobe
export function addToEnglobe(npn) {
  if (!S.englobe.includes(npn)) S.englobe.push(npn);
  S.draft = null;
  S.drawing = false;
  setDraftSource();
  renderDraft();
  $("sites").scrollIntoView({ behavior: "smooth" });
}

export async function analyzeParcel(npn) {
  S.englobe = [npn];
  S.draft = null;
  $("site-name").value = $("site-name").value || `Predio ${npn.slice(-12)}`;
  renderDraft();
  await analyze();
}

// ------------------------------------------------------------------ analyse
async function analyze() {
  const msg = $("site-msg");
  const btn = $("site-analyze");
  const live = $("site-live").checked;
  btn.disabled = true;
  msg.textContent = "Guardando el área…";
  const payload = S.draft
    ? { name: $("site-name").value || S.draft.name, origin: S.draft.origin, geometry: S.draft.geometry,
      source_ref: S.draft.source_ref || null }
    : { name: $("site-name").value || "Englobe", origin: "parcels", parcel_codes: S.englobe };
  let res = await fetch("/sites", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload) });
  let body = await res.json().catch(() => ({}));
  if (!res.ok) { msg.textContent = body.detail || "No se pudo guardar el área."; btn.disabled = false; return; }
  S.site = body;
  msg.textContent = live ? "Analizando… consultando el servidor municipal (puede tardar 1–2 minutos)."
    : "Analizando…";
  res = await fetch(`/sites/${body.id}/analyze?live=${live}`, { method: "POST" });
  body = await res.json().catch(() => ({}));
  btn.disabled = false;
  if (!res.ok) { msg.textContent = body.detail || "El análisis falló."; return; }
  msg.textContent = "";
  showReport(body);
  S.draft = null;
  S.englobe = [];
  setDraftSource();
  renderDraft();
  loadSiteList();
}

function showReport(r) {
  S.report = r;
  const sec = $("site-report");
  sec.hidden = false;
  $("site-report-body").innerHTML = reportHTML(r);
  $("site-assist-body").innerHTML = "";
  const id = r.site.id;
  $("site-print").href = `informe.html?area=${id}`;
  $("site-kml").href = `/sites/${id}/kml`;
  $("site-assist").dataset.id = id;
  ctx.refresh();
  ctx.map.fitBounds(bboxOf(r.site.geometry), { padding: 60, maxZoom: 18 });
  sec.scrollIntoView({ behavior: "smooth" });
  checkAssist(id, false);
}

async function openSite(id) {
  const res = await fetch(`/sites/${id}/analysis`);
  if (!res.ok) { $("site-msg").textContent = "Esa área todavía no tiene análisis."; return; }
  showReport(await res.json());
}

async function loadSiteList() {
  const box = $("site-list");
  const res = await fetch("/sites");
  if (!res.ok) { box.innerHTML = '<p class="muted">No disponible.</p>'; return; }
  const rows = await res.json();
  if (!rows.length) { box.innerHTML = '<p class="muted">Aún no hay áreas guardadas.</p>'; return; }
  box.innerHTML = rows.map((r) => {
    const s = r.summary || {};
    return `<div class="auc-item site-item" data-id="${esc(r.id)}">
      <span class="dotc ${esc(s.color || "")}"></span><b>${esc(r.name)}</b>
      <span class="muted">${fmt(r.area_m2)} m²${s.buildable_m2 != null ? ` · ${fmt(s.buildable_m2)} m² aprovechables` : ""}
      · ${esc((r.created_at || "").slice(0, 10))}</span></div>`;
  }).join("");
  box.querySelectorAll(".site-item").forEach((el) => el.addEventListener("click", () => openSite(el.dataset.id)));
}

// ------------------------------------------------------------------ assisted mode
async function checkAssist(id, announce) {
  const box = $("site-assist-body");
  const res = await fetch(`/sites/${id}/assist`);
  const body = await res.json().catch(() => ({}));
  if (body.status === "done") box.innerHTML = suggestionsHTML(body);
  else if (body.status === "pending" && announce) {
    box.innerHTML = '<p class="muted">Pendiente: abra Claude Code en la carpeta del proyecto y escriba "procesa las tareas de inbox". Luego pulse de nuevo este botón.</p>';
  }
  return body.status;
}

async function requestAssist() {
  const id = $("site-assist").dataset.id;
  if (!id) return;
  const status = await checkAssist(id, false);
  if (status === "done") return;
  if (status === "pending") { await checkAssist(id, true); return; }
  const res = await fetch(`/sites/${id}/assist`, { method: "POST" });
  const body = await res.json().catch(() => ({}));
  $("site-assist-body").innerHTML = res.ok
    ? `<p class="muted">${esc(body.how)}</p>` : `<p class="warn">${esc(body.detail || "No se pudo crear la tarea.")}</p>`;
}

// ------------------------------------------------------------------ init
export function initSites(context) {
  ctx = context;
  const { map } = ctx;
  addMapSources(map);
  map.on("click", onMapClick);
  map.on("dblclick", onMapDblClick);
  $("draw-btn").addEventListener("click", startDrawing);
  $("draw-undo").addEventListener("click", () => { S.vertices.pop(); setDraftSource(); renderDraft(); });
  $("draw-finish").addEventListener("click", finishDrawing);
  $("draft-clear").addEventListener("click", clearDraft);
  $("site-analyze").addEventListener("click", analyze);
  $("kml-file").addEventListener("change", (e) => { if (e.target.files[0]) importFile(e.target.files[0]); e.target.value = ""; });
  $("ortho-on").addEventListener("change", (e) => setOrtho(e.target.checked));
  $("site-assist").addEventListener("click", requestAssist);
  $("site-close").addEventListener("click", () => { S.report = null; $("site-report").hidden = true; ctx.refresh(); });
  document.addEventListener("keydown", (e) => {
    if (!S.drawing) return;
    if (e.key === "Escape") clearDraft();
    if (e.key === "Enter") finishDrawing();
    if (e.key === "Backspace" && document.activeElement === document.body) { S.vertices.pop(); setDraftSource(); renderDraft(); }
  });
  renderDraft();
  loadSiteList();
  const area = new URLSearchParams(location.search).get("area");
  if (area) openSite(area);
}
