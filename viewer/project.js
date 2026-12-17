// Project evaluator: one dossier per lot (documents, CAD plans, map areas) and a live residual
// model whose every variable can be moved by hand. Talks to /dossiers and /sites.

import { setupChat } from "./chat.js";

const BASEMAP = "https://tiles.openfreemap.org/styles/liberty";
const ORTHO_URL = "https://sig.manizales.gov.co/wadmzl/rest/services/Ortofotomapas/" +
  "2020_ORTOFOLIDAR_2021/MapServer/export?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857" +
  "&size=256,256&format=jpg&transparent=false&f=image";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmt = (n, d = 0) => (n == null || Number.isNaN(n) ? "—"
  : Number(n).toLocaleString("es-CO", { maximumFractionDigits: d }));
const mill = (v) => (v == null ? "—" : `$${fmt(v / 1e6)} M`);
const bn = mill; // Colombian usage: "7.080 M" (millions of pesos)
const mm2 = (v) => (v == null ? "—" : `$${fmt(v / 1e6, 2)} M`); // a price per m2
const kcop = (v) => (v == null ? "—" : `$${fmt(v / 1e3)} mil`);
const encPath = (p) => p.split("/").map(encodeURIComponent).join("/");

const STATUS_ES = { observed: ["observado", "obs"], estimated: ["estimado", "est"],
  unverified: ["por verificar", "unv"], owner: ["dato del propietario", "own"] };
const tag = (s) => { const [t, c] = STATUS_ES[s] || [s, "est"]; return `<span class="tag ${c}">${esc(t)}</span>`; };
const KIND_ICON = { cad: "📐", pdf: "📄", report: "📝", text: "📝", data: "🧮", geo: "🌍",
  sheet: "📊", doc: "📄", image: "🖼️", other: "📎" };

// ------------------------------------------------------------------ variables
// kind: pct (stored 0..1, shown %), money, m2, num, yrs
const GROUPS = [
  ["Terreno", [
    ["gross_m2", "Área bruta del lote", "m2", 100, 60000, 10,
      "Todo el lote; se usa para el valor por m² y para comparar con el precio pedido."],
    ["free_m2", "Área libre de restricciones", "m2", 0, 60000, 10,
      "Sin amenaza alta, protección hídrica ni retiros del POT."],
    ["usable_share", "Parte del área libre aprovechable", "pct", 0, 1, 0.01,
      "Descuenta pendientes no construibles o formas inservibles (sale del plano topográfico)."],
    ["cesion", "Cesiones (vías y parques)", "pct", 0, 0.5, 0.01,
      "Suelo que se entrega al municipio. Lo fija la ficha normativa."],
  ]],
  ["Edificabilidad", [
    ["ic_mode", "Cómo defino lo construible", "mode"],
    ["ic", "Índice de construcción (m² construidos por m² útil)", "num", 0.3, 6, 0.05,
      "La variable que más mueve el valor en ladera."],
    ["occupancy", "Índice de ocupación (huella)", "pct", 0.05, 0.9, 0.01, "Parte del suelo útil bajo edificios."],
    ["floors", "Pisos promedio", "num", 1, 40, 1, "Altura media de las torres."],
    ["sellable_ratio", "Área vendible / construida", "pct", 0.5, 0.95, 0.01,
      "Descuenta muros, circulaciones, puntos fijos y zonas comunes."],
    ["unit_m2", "Área promedio por unidad", "m2", 30, 300, 1, "Para estimar cuántos apartamentos salen."],
  ]],
  ["Ventas y costos", [
    ["price_m2", "Precio de venta por m² vendible", "money", 2e6, 15e6, 50000, ""],
    ["cost_m2", "Costo directo por m² construido", "money", 1.5e6, 7e6, 50000, "Obra gris + acabados + estructura."],
    ["steep_share", "Parte del suelo útil en pendiente costosa", "pct", 0, 1, 0.01,
      "Sale del plano: área con pendiente sobre el umbral costoso."],
    ["steep_premium", "Sobrecosto en ladera", "pct", 0, 0.6, 0.01,
      "Muros de contención, cimentación profunda, movimiento de tierra."],
    ["site_works_m2", "Urbanismo por m² útil", "money", 0, 1.5e6, 10000, "Vías internas, redes, muros perimetrales."],
    ["indirect", "Costos indirectos (% ventas)", "pct", 0, 0.3, 0.005, "Diseños, licencias, impuestos, fiducia, ventas."],
    ["finance", "Financiación (% ventas)", "pct", 0, 0.15, 0.005, "Crédito constructor."],
    ["profit", "Utilidad del constructor (% ventas)", "pct", 0, 0.35, 0.005, ""],
    ["alpha_cap", "Tope del lote (% ventas)", "pct", 0.03, 0.3, 0.005,
      "Los constructores rara vez pagan más que esto por el suelo."],
  ]],
  ["Tiempo y comparación", [
    ["years_to_payout", "Años hasta recibir el pago", "yrs", 0, 10, 0.25,
      "Si el lote se aporta al proyecto, se cobra al final."],
    ["discount_rate", "Tasa de descuento anual", "pct", 0, 0.35, 0.005, "Para traer el valor a pesos de hoy."],
    ["asking_m2", "Precio pedido u ofrecido por m² bruto", "money", 0, 3e6, 10000,
      "0 = sin comparación."],
  ]],
];
const FIELD = Object.fromEntries(GROUPS.flatMap(([, fs]) => fs.map((f) => [f[0], f])));

const S = { list: [], d: null, slug: null, land: null, inputs: null, result: null,
  sens: { row: "ic", col: "cost_m2" }, timer: null, map: null, mapReady: false, chat: null };

// ------------------------------------------------------------------ api
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = `${r.status}`;
    try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json();
}
const jpost = (path, body, method = "POST") => api(path, { method,
  headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const say = (t, bad = false) => { const m = $("pj-msg"); m.textContent = t; m.classList.toggle("bad", bad); };

// ------------------------------------------------------------------ dossier load
async function loadList(select) {
  S.list = await api("/dossiers");
  const sel = $("pj-select");
  sel.innerHTML = S.list.length ? S.list.map((d) =>
    `<option value="${esc(d.slug)}">${esc(d.name)}</option>`).join("")
    : '<option value="">(sin proyectos)</option>';
  const want = select || new URLSearchParams(location.search).get("p") || S.list[0]?.slug;
  if (want) { sel.value = want; await openDossier(want); }
}

async function openDossier(slug) {
  say("Cargando…");
  S.slug = slug;
  history.replaceState(null, "", `?p=${encodeURIComponent(slug)}`);
  S.d = await api(`/dossiers/${encodeURIComponent(slug)}`);
  document.title = `${S.d.name} · Evaluador`;
  renderLandSelect();
  renderPresets();
  renderDocs();
  renderData();
  await renderReport(S.d.report);
  S.chat?.load(slug);
  await refreshMap(true);
  const first = S.d.land[0];
  if (first) chooseLand(first.key, "base");
  else { $("results").innerHTML = '<p class="muted">Este proyecto todavía no tiene terreno. ' +
    "Suba un plano o un KML en <b>Documentos</b>, o agregue un alcance en <b>Datos</b>.</p>"; }
  say("");
}

// ------------------------------------------------------------------ land + presets
function renderLandSelect() {
  const sel = $("land-select");
  sel.innerHTML = S.d.land.map((o) => `<option value="${esc(o.key)}">${esc(o.label)} · ` +
    `${fmt(o.gross_m2)} m² (libre ${fmt(o.free_m2)})</option>`).join("") ||
    '<option value="">(sin terreno)</option>';
}

function landInputs(o) {
  const out = { gross_m2: o.gross_m2, free_m2: o.free_m2 };
  out.usable_share = o.usable_share ?? 1;
  out.steep_share = o.steep_share ?? 0;
  return out;
}

function chooseLand(key, preset) {
  const o = S.d.land.find((x) => x.key === key) || S.d.land[0];
  S.land = o;
  $("land-select").value = o.key;
  $("land-src").innerHTML = `${tag(o.status)} ${esc(o.source || "")}` +
    (o.usable_share != null ? `<br>Pendientes: ${fmt(o.usable_share * 100)} % del área libre ` +
      `aprovechable, ${fmt((o.steep_share || 0) * 100)} % en pendiente costosa.` : "");
  const base = preset ? presetInputs(preset) : { ...S.inputs };
  S.inputs = { ...base, ...landInputs(o) };
  renderVars();
  schedule();
}

function presetInputs(name) {
  const p = { ...(S.d.presets[name] || {}) };
  const sd = S.d.survey_defaults || {};
  if (sd.steep_premium != null) p.steep_premium = sd.steep_premium;
  Object.assign(p, S.d.defaults || {});
  return p;
}

function renderPresets() {
  const names = { conservador: "Conservador", base: "Base", optimista: "Optimista" };
  $("preset-btns").innerHTML = Object.keys(S.d.presets).map((k) =>
    `<button type="button" class="small" data-preset="${k}">${names[k] || k}</button>`).join("");
  $("saved-select").innerHTML = '<option value="">Escenarios guardados…</option>' +
    Object.entries(S.d.scenarios || {}).map(([k, v]) =>
      `<option value="${esc(k)}">${esc(k)} · lote ${bn(v.result?.land_value)}</option>`).join("");
}

// ------------------------------------------------------------------ variables UI
function display(f, v) {
  const kind = f[2];
  if (kind === "pct") return Math.round(v * 1000) / 10;
  return v;
}
function parse(f, v) {
  const n = Number(v);
  return f[2] === "pct" ? n / 100 : n;
}
function unitOf(kind) {
  return { pct: "%", money: "COP", m2: "m²", yrs: "años", num: "" }[kind] || "";
}

function renderVars() {
  const box = $("var-groups");
  const mode = S.inputs.ic_mode || "ic";
  box.innerHTML = GROUPS.map(([title, fs]) => `<details class="vgroup" open><summary>${esc(title)}</summary>` +
    fs.map((f) => {
      const [key, label, kind, min, max, step, help] = f;
      if (kind === "mode") {
        return `<div class="vmode">${esc(label)}:
          <label><input type="radio" name="ic_mode" value="ic" ${mode === "ic" ? "checked" : ""}> índice</label>
          <label><input type="radio" name="ic_mode" value="floors" ${mode === "floors" ? "checked" : ""}> ocupación × pisos</label></div>`;
      }
      const hide = (mode === "ic" && (key === "occupancy" || key === "floors")) ||
        (mode === "floors" && key === "ic");
      const v = S.inputs[key] ?? 0;
      const shown = display(f, v);
      const smin = kind === "pct" ? min * 100 : min;
      const smax = Math.max(kind === "pct" ? max * 100 : max, shown);
      const sstep = kind === "pct" ? step * 100 : step;
      return `<div class="vrow" ${hide ? "hidden" : ""}>
        <label for="v-${key}">${esc(label)} <span class="unit">${unitOf(kind)}</span></label>
        <input type="range" id="r-${key}" data-k="${key}" min="${smin}" max="${smax}" step="${sstep}" value="${shown}">
        <input type="number" id="v-${key}" data-k="${key}" step="${sstep}" value="${shown}">
        ${help ? `<small>${esc(help)}</small>` : ""}</div>`;
    }).join("") + "</details>").join("");
}

function onVarInput(e) {
  const k = e.target.dataset.k;
  if (e.target.name === "ic_mode") {
    S.inputs.ic_mode = e.target.value;
    if (e.target.value === "floors" && S.inputs.occupancy && S.inputs.floors == null) S.inputs.floors = 8;
    renderVars(); schedule(); return;
  }
  if (!k) return;
  const f = FIELD[k];
  S.inputs[k] = parse(f, e.target.value);
  const twin = $(e.target.type === "range" ? `v-${k}` : `r-${k}`);
  if (twin) twin.value = e.target.value;
  schedule();
}

function schedule() {
  clearTimeout(S.timer);
  S.timer = setTimeout(run, 120);
}

async function run() {
  try {
    S.result = await jpost(`/dossiers/${encodeURIComponent(S.slug)}/evaluate`,
      { inputs: S.inputs, sensitivity_row: S.sens.row, sensitivity_col: S.sens.col });
    renderResults();
  } catch (err) {
    $("results").innerHTML = `<p class="warn">${esc(err.message)}</p>`;
  }
}

// ------------------------------------------------------------------ results
function renderResults() {
  const r = S.result;
  const a = r.areas, m = r.money, l = r.land, p = r.inputs;
  const sales = m.sales || 1;
  const verdict = l.negative ? ["rojo", "Con estos supuestos el proyecto no alcanza a pagar el lote."]
    : l.capped_by_alpha ? ["verde", `El proyecto da para más; el lote queda en el tope de ${fmt(p.alpha_cap * 100, 1)} % de las ventas.`]
      : l.alpha_pct < 6 ? ["amarillo", "El lote vale poco frente a las ventas: proyecto ajustado."]
        : ["verde", "El proyecto paga el lote con un margen razonable."];
  const extra = Math.max(0, m.land_uncapped - l.value);
  const segs = [
    ["Costo directo", m.direct_cost, "#94a3b8"], ["Urbanismo", m.site_works, "#a8a29e"],
    ["Indirectos", m.indirect, "#c4b5fd"], ["Financiación", m.finance, "#fca5a5"],
    ["Utilidad constructor", m.developer_profit, "#fcd34d"],
    ["Margen extra (sobre el tope)", extra, "#fde68a"], ["Lote", l.value, "#16a34a"],
  ].filter((s) => s[1] > 0);
  const shortfall = m.land_uncapped < 0 ? -m.land_uncapped : 0;
  const ask = r.asking;
  $("results").innerHTML = `
    <div class="semaforo ${verdict[0]}"><span class="dot"></span><div><b>${esc(verdict[1])}</b>
      <div class="muted">Cifras ESTIMADAS con los supuestos de la izquierda. No es un avalúo ni asesoría financiera.</div></div></div>
    <div class="pj-kpis">
      <div class="big"><span>Valor del lote (residual, nominal)</span><b>${bn(l.value)}</b>
        <small>${kcop(l.per_gross_m2)}/m² bruto · ${kcop(l.per_free_m2)}/m² libre · ${fmt(l.alpha_pct, 1)} % de las ventas</small></div>
      <div class="big"><span>Valor presente hoy</span><b>${bn(l.pv_today)}</b>
        <small>${kcop(l.pv_per_gross_m2)}/m² bruto · pago en ${fmt(p.years_to_payout, 2)} años al ${fmt(p.discount_rate * 100, 1)} %</small></div>
      <div><span>Unidades (~${fmt(p.unit_m2)} m²)</span><b>${fmt(a.units)}</b></div>
      <div><span>Ventas totales</span><b>${bn(m.sales)}</b></div>
      <div><span>Área construida</span><b>${fmt(a.built_m2)} m²</b><small>índice ${fmt(a.ic_effective, 2)}${a.footprint_m2 != null ? ` · huella ${fmt(a.footprint_m2)} m²` : ""}</small></div>
      <div><span>Área vendible</span><b>${fmt(a.sellable_m2)} m²</b></div>
    </div>
    <h3>Del lote bruto al suelo útil</h3>
    ${landBars(a)}
    <h3>¿A dónde va cada peso de las ventas?</h3>
    <div class="wfall">${segs.map(([n, v, c]) => `<span style="flex:${v};background:${c}" title="${esc(n)}: ${mill(v)}"></span>`).join("")}</div>
    <table class="grid wf"><tbody>
      ${segs.map(([n, v, c]) => `<tr><td><i class="sw" style="background:${c}"></i>${esc(n)}</td><td>${mill(v)}</td><td>${fmt(100 * v / sales, 1)} %</td></tr>`).join("")}
      ${shortfall ? `<tr class="neg"><td>Faltante (el proyecto pierde)</td><td>-${mill(shortfall)}</td><td>${fmt(100 * shortfall / sales, 1)} %</td></tr>` : ""}
      <tr><td><b>Ventas</b></td><td><b>${mill(m.sales)}</b></td><td>100 %</td></tr>
    </tbody></table>
    <p class="muted">Costo directo efectivo: ${mm2(m.direct_cost_m2_effective)} / m² construido (incluye sobrecosto de ladera).</p>
    ${ask ? askBlock(ask, l) : ""}
    <h3>Sensibilidad</h3>
    <div class="btnrow small">Filas <select id="sens-row">${axisOpts(S.sens.row)}</select>
      Columnas <select id="sens-col">${axisOpts(S.sens.col)}</select>
      <span class="muted">valor del lote por m² bruto (miles COP)</span></div>
    ${sensTable(r.sensitivity)}`;
}

function landBars(a) {
  const max = a.gross_m2 || 1;
  const rows = [["Bruto", a.gross_m2, "#cbd5e1"], ["Libre de restricciones", a.free_m2, "#86efac"],
    ["Aprovechable (pendiente)", a.usable_m2, "#4ade80"], ["Útil (después de cesiones)", a.useful_m2, "#16a34a"]];
  return `<div class="lbars">${rows.map(([n, v, c]) => `<div class="lbar"><span>${n}</span>
    <i><em style="width:${Math.max(0.5, 100 * v / max)}%;background:${c}"></em></i><b>${fmt(v)} m²</b></div>`).join("")}</div>`;
}

function askBlock(ask, l) {
  const cls = ask.vs_residual_pct > 10 ? "rojo" : ask.vs_pv_pct > 0 ? "amarillo" : "verde";
  return `<h3>Comparación con el precio pedido/ofrecido</h3>
    <div class="semaforo ${cls}"><span class="dot"></span><div>
      ${kcop(ask.per_gross_m2)}/m² × área bruta = <b>${bn(ask.total)}</b> (${fmt(ask.alpha_pct, 1)} % de las ventas).<br>
      Frente al residual nominal: <b>${ask.vs_residual_pct == null ? "—" : (ask.vs_residual_pct > 0 ? "+" : "") + fmt(ask.vs_residual_pct, 1) + " %"}</b>;
      frente al valor presente: <b>${ask.vs_pv_pct == null ? "—" : (ask.vs_pv_pct > 0 ? "+" : "") + fmt(ask.vs_pv_pct, 1) + " %"}</b>.<br>
      Si el constructor pagara ese precio, su utilidad quedaría en <b>${fmt(ask.developer_margin_pct, 1)} %</b> de las ventas.</div></div>`;
}

const AXES = { ic: "Índice de construcción", price_m2: "Precio de venta", cost_m2: "Costo directo",
  usable_share: "Parte aprovechable" };
const axisOpts = (cur) => Object.entries(AXES).map(([k, v]) =>
  `<option value="${k}" ${k === cur ? "selected" : ""}>${v}</option>`).join("");
const axisFmt = (k, v) => (k === "ic" ? fmt(v, 2) : k === "usable_share" ? `${fmt(v * 100)} %` : mm2(v));

function sensTable(s) {
  if (!s) return "";
  const all = s.rows.flatMap((r) => r.cells).filter((v) => v != null);
  const hi = Math.max(...all, 1);
  const cur = { r: S.inputs[s.row] ?? S.result.areas.ic_effective, c: S.inputs[s.col] };
  const near = (a, b) => Math.abs(a - b) <= Math.abs(b) * 1e-3;
  return `<table class="grid sens"><thead><tr><th>${esc(AXES[s.row])} \\ ${esc(AXES[s.col])}</th>
    ${s.cols.map((c) => `<th>${axisFmt(s.col, c)}</th>`).join("")}</tr></thead><tbody>
    ${s.rows.map((r) => `<tr><th>${axisFmt(s.row, r.value)}</th>${r.cells.map((v, i) => {
      const t = v / hi; const bg = v <= 0 ? "#fee2e2" : `rgba(22,163,74,${0.12 + 0.6 * t})`;
      const me = near(r.value, cur.r) && near(s.cols[i], cur.c);
      return `<td style="background:${bg}" class="${me ? "me" : ""}">${fmt(v / 1e3)}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table>`;
}

// ------------------------------------------------------------------ report (markdown)
async function renderReport(path) {
  const box = $("tab-report");
  if (!path) {
    box.innerHTML = '<p class="muted">Sin informe principal. En <b>Documentos</b>, elija un archivo .md y pulse "Usar como informe".</p>';
    return;
  }
  try {
    const r = await fetch(`/dossiers/${encodeURIComponent(S.slug)}/files/${encPath(path)}`);
    if (!r.ok) throw new Error(r.status);
    const md = await r.text();
    const html = window.DOMPurify.sanitize(window.marked.parse(md));
    const dir = path.includes("/") ? path.slice(0, path.lastIndexOf("/") + 1) : "";
    const base = new URL(`/dossiers/${encodeURIComponent(S.slug)}/files/${encPath(dir)}`, location.origin);
    box.innerHTML = `<p class="muted">📝 ${esc(path)}</p>` + html;
    box.querySelectorAll("img[src], a[href]").forEach((el) => {
      const attr = el.tagName === "IMG" ? "src" : "href";
      const v = el.getAttribute(attr);
      if (v && !/^([a-z]+:|#|\/)/i.test(v)) el.setAttribute(attr, new URL(v, base).href);
      if (el.tagName === "A") { el.target = "_blank"; el.rel = "noopener"; }
    });
  } catch (err) {
    box.innerHTML = `<p class="warn">No se pudo abrir ${esc(path)} (${esc(err.message)}).</p>`;
  }
}

// ------------------------------------------------------------------ documents
function fileUrl(path, dl = false) {
  return `/dossiers/${encodeURIComponent(S.slug)}/files/${encPath(path)}${dl ? "?download=true" : ""}`;
}
function size(b) { return b > 1e6 ? `${fmt(b / 1e6, 1)} MB` : `${fmt(b / 1e3)} KB`; }

function renderDocs() {
  const d = S.d;
  const plans = Object.fromEntries((d.plans || []).map((p) => [p.path, p]));
  const groups = {};
  for (const f of d.files) {
    const dir = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "(raíz)";
    (groups[dir] ||= []).push(f);
  }
  $("tab-docs").innerHTML = `
    <div id="drop" class="drop">Arrastre aquí planos (DWG/DXF), PDF, fotos, KML, informes…
      <label class="btnlike small">Elegir archivos<input type="file" id="up-file" multiple hidden></label></div>
    <p class="muted">Se guardan en <code>data/dossiers/${esc(d.slug)}/docs/</code> (privado, fuera de git).
      También puede copiar archivos directamente en esa carpeta.</p>
    ${Object.entries(groups).map(([g, fs]) => `<h4>📁 ${esc(g)}</h4><ul class="files">${fs.map((f) => `
      <li><span class="ic">${KIND_ICON[f.kind] || "📎"}</span>
        <a href="${fileUrl(f.path)}" target="_blank" rel="noopener">${esc(f.name)}</a>
        <span class="muted">${size(f.bytes)}</span>
        ${f.note ? `<div class="muted">${esc(f.note)}</div>` : ""}
        <div class="btnrow">
          ${f.kind === "report" ? `<button type="button" class="small" data-report="${esc(f.path)}">Ver aquí</button>
            ${d.report === f.path ? '<span class="badge">informe principal</span>'
              : `<button type="button" class="small" data-mainreport="${esc(f.path)}">Usar como informe</button>`}` : ""}
          ${f.kind === "cad" ? `<button type="button" class="small" data-plan="${esc(f.path)}">
            ${f.processed ? "Volver a procesar" : "Procesar plano"}</button>` : ""}
          ${f.kind === "geo" && /\.(kml|kmz|geojson)$/i.test(f.name) ? `<button type="button" class="small" data-kml="${esc(f.path)}">Crear área desde este lindero</button>` : ""}
        </div>
        ${plans[f.path] ? planHTML(plans[f.path]) : ""}
        ${f.kind === "image" ? `<a href="${fileUrl(f.path)}" target="_blank" rel="noopener"><img class="thumb" src="${fileUrl(f.path)}" alt="" loading="lazy"></a>` : ""}
      </li>`).join("")}</ul>`).join("") || '<p class="muted">Todavía no hay documentos.</p>'}
    <h4>Áreas del mapa vinculadas</h4>
    <ul class="files">${(d.sites || []).map((s) => `<li>🗺️ ${esc(s.name || s.id)}
      <span class="muted">${fmt(s.site_m2)} m² · libre ${fmt(s.free_m2)} m²</span>
      <button type="button" class="linkbtn" data-unlink="${esc(s.id)}" title="Desvincular">✕</button></li>`).join("") ||
      '<li class="muted">Ninguna.</li>'}</ul>
    <div class="btnrow"><select id="site-pick"><option value="">Vincular un área ya analizada…</option></select></div>`;
  fillSitePick();
}

function planHTML(p) {
  if (p.error) return `<p class="warn small">${esc(p.error)}</p>`;
  const cls = (p.free?.classes || p.lot?.classes || []);
  const block = p.free ? "área libre del lote" : p.lot ? "lote" : null;
  return `<div class="plan small">
    <div>Sistema de coordenadas: <b>${esc(p.crs)}</b> · ${fmt(p.points)} puntos 3D · ${fmt(p.contours)} curvas
      ${p.z_range ? ` · cotas ${fmt(p.z_range[0])}–${fmt(p.z_range[1])} m` : ""}</div>
    ${p.note ? `<div class="muted">${esc(p.note)}</div>` : ""}
    ${block ? `<div>Pendientes del ${block} (${esc(p.lot_basis || "")}):</div>
      <div class="slopebar">${cls.map((c) => `<span style="flex:${c.m2};background:${slopeColor(c.from_pct)}" title="${esc(c.label)}: ${fmt(c.m2)} m²"></span>`).join("")}</div>
      <div class="muted">${cls.map((c) => `${esc(c.label)}: ${fmt(c.share_pct, 1)} %`).join(" · ")}</div>` : ""}
    ${p.free?.usable_share != null ? `<div>Aprovechable bajo ${fmt(p.thresholds.max_buildable_slope_pct)} %: <b>${fmt(p.free.below_max_slope_m2)} m²</b>
      (${fmt(p.free.usable_share * 100)} % del libre); costoso sobre ${fmt(p.thresholds.costly_slope_pct)} %: ${fmt(p.free.steep_share * 100)} %.</div>` : ""}
    ${(p.boundaries || []).length ? `<details><summary>Figuras cerradas del plano (${p.boundaries.length})</summary>
      <table class="grid"><tbody>${p.boundaries.map((b) => `<tr><td>#${b.i}</td><td>${esc(b.layer)}</td>
        <td>${fmt(b.area_m2)} m²</td><td><button type="button" class="small" data-bnd="${esc(p.path)}|${b.i}">Crear área</button></td></tr>`).join("")}
      </tbody></table></details>` : ""}
  </div>`;
}

async function fillSitePick() {
  try {
    const sites = await api("/sites");
    const linked = new Set(S.d.site_ids);
    $("site-pick").innerHTML += sites.filter((s) => !linked.has(String(s.id))).map((s) =>
      `<option value="${esc(s.id)}">${esc(s.name || s.id)}</option>`).join("");
  } catch { /* database offline: the dossier still works without map areas */ }
}

async function uploadFiles(files) {
  for (const f of files) {
    say(`Subiendo ${f.name}…`);
    try {
      await api(`/dossiers/${encodeURIComponent(S.slug)}/files?filename=${encodeURIComponent(f.name)}`,
        { method: "POST", body: f });
    } catch (err) { say(`${f.name}: ${err.message}`, true); return; }
  }
  say(`${files.length} archivo(s) subido(s).`);
  await reload();
}

async function processPlan(path) {
  say("Procesando el plano (convertir DWG, curvas y pendientes)… puede tardar 1 minuto.");
  try {
    await jpost(`/dossiers/${encodeURIComponent(S.slug)}/plans/${encPath(path)}`, {});
    say("Plano procesado.");
  } catch (err) { say(err.message, true); }
  await reload();
}

async function createSiteFrom(geometry, name, sourceRef) {
  say("Creando el área y analizando norma y restricciones…");
  const site = await jpost("/sites", { name, origin: "geojson", geometry, source_ref: sourceRef });
  await api(`/sites/${site.id}/analyze`, { method: "POST" });
  await patch({ site_ids: [...S.d.site_ids, site.id] });
  say("Área creada y vinculada. Use “Procesar plano” otra vez para medir pendientes dentro de ella.");
}

async function patch(body) {
  await jpost(`/dossiers/${encodeURIComponent(S.slug)}`, body, "PATCH");
  await reload();
}

async function reload() {
  const keep = { land: S.land?.key, inputs: S.inputs };
  S.d = await api(`/dossiers/${encodeURIComponent(S.slug)}`);
  renderLandSelect(); renderPresets(); renderDocs(); renderData();
  await refreshMap(false);
  const o = S.d.land.find((x) => x.key === keep.land) || S.d.land[0];
  if (o && keep.inputs) { S.land = o; $("land-select").value = o.key; S.inputs = { ...keep.inputs }; schedule(); }
  else if (o) chooseLand(o.key, "base");
}

async function onDocsClick(e) {
  const t = e.target.closest("button"); if (!t) return;
  try {
    if (t.dataset.report) { await renderReport(t.dataset.report); activateTab("tab-report"); }
    else if (t.dataset.mainreport) { await patch({ report: t.dataset.mainreport }); await renderReport(t.dataset.mainreport); }
    else if (t.dataset.plan) await processPlan(t.dataset.plan);
    else if (t.dataset.bnd) {
      const [path, i] = t.dataset.bnd.split("|");
      const g = await api(`/dossiers/${encodeURIComponent(S.slug)}/plans/${encPath(path)}/boundary/${i}`);
      await createSiteFrom(g, `${S.d.name} · plano #${i}`, `dossier:${S.slug}/${path}#${i}`);
    } else if (t.dataset.kml) {
      const blob = await (await fetch(fileUrl(t.dataset.kml))).blob();
      const name = t.dataset.kml.split("/").pop();
      const parsed = await api(`/sites/parse?filename=${encodeURIComponent(name)}`, { method: "POST", body: blob });
      if (!parsed.areas.length) throw new Error("el archivo no trae polígonos");
      await createSiteFrom(parsed.areas[0].geometry, parsed.areas[0].name || name, `dossier:${S.slug}/${t.dataset.kml}`);
    } else if (t.dataset.unlink) {
      await patch({ site_ids: S.d.site_ids.filter((x) => x !== t.dataset.unlink) });
    }
  } catch (err) { say(err.message, true); }
}

// ------------------------------------------------------------------ data tab
function renderData() {
  const d = S.d;
  $("tab-data").innerHTML = `
    <h4>Resumen</h4>
    <textarea id="d-summary" rows="6" maxlength="4000">${esc(d.summary)}</textarea>
    <input id="d-location" type="text" maxlength="300" placeholder="Ubicación" value="${esc(d.location)}">
    <button type="button" class="small" id="d-save">Guardar resumen</button>
    <h4>Datos clave</h4>
    <table class="grid"><tbody>${d.facts.map((f, i) => `<tr><th>${esc(f.label)}</th>
      <td>${esc(f.value)} ${tag(f.status)}<div class="muted">${esc(f.source)}</div></td>
      <td><button type="button" class="linkbtn" data-delfact="${i}" title="Quitar">✕</button></td></tr>`).join("") ||
      '<tr><td class="muted">Sin datos todavía.</td></tr>'}</tbody></table>
    <details><summary class="small">＋ Agregar dato</summary>
      <div class="form"><input id="f-label" placeholder="Dato (p. ej. Índice de construcción)">
      <input id="f-value" placeholder="Valor"><select id="f-status">
        ${Object.entries(STATUS_ES).map(([k, [t]]) => `<option value="${k}">${t}</option>`).join("")}</select>
      <input id="f-source" placeholder="Fuente (documento, URL, quién lo dijo)">
      <button type="button" class="small" id="f-add">Agregar</button></div></details>
    <h4>Alcances de terreno</h4>
    <table class="grid"><tbody>${d.land_options.map((o, i) => `<tr><td>${esc(o.label)}</td>
      <td>${fmt(o.gross_m2)} m²<br><span class="muted">libre ${fmt(o.free_m2)}</span></td>
      <td><button type="button" class="linkbtn" data-delland="${i}" title="Quitar">✕</button></td></tr>`).join("") ||
      '<tr><td class="muted">Solo los que vienen de las áreas del mapa.</td></tr>'}</tbody></table>
    <details><summary class="small">＋ Agregar alcance (p. ej. englobe con un vecino)</summary>
      <div class="form"><input id="l-label" placeholder="Nombre"><input id="l-gross" type="number" placeholder="Área bruta m²">
      <input id="l-free" type="number" placeholder="Área libre m²"><input id="l-source" placeholder="De dónde salen las cifras">
      <button type="button" class="small" id="l-add">Agregar</button></div></details>
    <h4>Preguntas abiertas</h4>
    <textarea id="d-questions" rows="5" placeholder="Una por línea">${esc(d.questions.join("\n"))}</textarea>
    <button type="button" class="small" id="q-save">Guardar preguntas</button>`;
}

async function onDataClick(e) {
  const t = e.target.closest("button"); if (!t) return;
  const d = S.d;
  try {
    if (t.id === "d-save") await patch({ summary: $("d-summary").value, location: $("d-location").value });
    else if (t.id === "q-save") await patch({ questions: $("d-questions").value.split("\n").map((s) => s.trim()).filter(Boolean) });
    else if (t.id === "f-add") {
      if (!$("f-label").value || !$("f-value").value) return say("Falta el dato o el valor.", true);
      await patch({ facts: [...d.facts, { label: $("f-label").value, value: $("f-value").value,
        status: $("f-status").value, source: $("f-source").value }] });
    } else if (t.dataset.delfact) await patch({ facts: d.facts.filter((_, i) => i !== Number(t.dataset.delfact)) });
    else if (t.id === "l-add") {
      const g = Number($("l-gross").value), f = Number($("l-free").value);
      if (!$("l-label").value || !(g > 0) || !(f >= 0)) return say("Complete nombre, área bruta y libre.", true);
      const key = `L${Date.now().toString(36)}`;
      await patch({ land_options: [...d.land_options, { key, label: $("l-label").value, gross_m2: g,
        free_m2: f, status: "estimated", source: $("l-source").value }] });
    } else if (t.dataset.delland) await patch({ land_options: d.land_options.filter((_, i) => i !== Number(t.dataset.delland)) });
    else return;
    say("Guardado.");
  } catch (err) { say(err.message, true); }
}

// ------------------------------------------------------------------ map
function slopeColor(lo) {
  return lo >= 100 ? "#7f1d1d" : lo >= 50 ? "#dc2626" : lo >= 30 ? "#f59e0b" : lo >= 15 ? "#facc15" : "#22c55e";
}
const EMPTY = { type: "FeatureCollection", features: [] };

function initMap() {
  S.map = new maplibregl.Map({ container: "pj-map", style: BASEMAP, center: [-75.5138, 5.0689],
    zoom: 13, attributionControl: { compact: true } });
  S.map.addControl(new maplibregl.NavigationControl(), "top-right");
  S.map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
  return new Promise((res) => S.map.on("load", () => {
    const m = S.map;
    m.addSource("ortho", { type: "raster", tiles: [ORTHO_URL], tileSize: 256, maxzoom: 20,
      attribution: "Ortofoto 2021 © Alcaldía de Manizales" });
    m.addLayer({ id: "ortho", type: "raster", source: "ortho", layout: { visibility: "none" } });
    for (const s of ["slope", "contour", "cad", "free", "restricted", "sites"]) m.addSource(s, { type: "geojson", data: EMPTY });
    m.addLayer({ id: "slope", type: "fill", source: "slope", paint: { "fill-opacity": 0.45,
      "fill-color": ["step", ["coalesce", ["get", "from_pct"], 0], "#22c55e", 15, "#facc15", 30, "#f59e0b", 50, "#dc2626", 100, "#7f1d1d"] } });
    m.addLayer({ id: "contour", type: "line", source: "contour", paint: { "line-color": "#57534e", "line-width": 0.8 } });
    m.addLayer({ id: "contour-lbl", type: "symbol", source: "contour", layout: { "symbol-placement": "line",
      "text-field": ["to-string", ["get", "z"]], "text-size": 10 }, paint: { "text-color": "#44403c", "text-halo-color": "#fff", "text-halo-width": 1 } });
    m.addLayer({ id: "restricted", type: "fill", source: "restricted", paint: { "fill-color": "#dc2626", "fill-opacity": 0.18 } });
    m.addLayer({ id: "free", type: "fill", source: "free", paint: { "fill-color": "#16a34a", "fill-opacity": 0.2 } });
    m.addLayer({ id: "free-line", type: "line", source: "free", paint: { "line-color": "#15803d", "line-width": 1.5, "line-dasharray": [2, 1] } });
    m.addLayer({ id: "cad", type: "line", source: "cad", layout: { visibility: "none" }, paint: { "line-color": "#7c3aed", "line-width": 1.5 } });
    m.addLayer({ id: "cad-lbl", type: "symbol", source: "cad", layout: { visibility: "none", "text-field": ["concat", "#", ["to-string", ["get", "i"]], " ", ["get", "layer"]], "text-size": 10 },
      paint: { "text-color": "#5b21b6", "text-halo-color": "#fff", "text-halo-width": 1 } });
    m.addLayer({ id: "sites-other", type: "line", source: "sites", filter: [">", ["get", "n"], 0],
      paint: { "line-color": "#0ea5e9", "line-width": 2, "line-dasharray": [3, 2] } });
    m.addLayer({ id: "sites", type: "line", source: "sites", filter: ["==", ["get", "n"], 0],
      paint: { "line-color": "#2563eb", "line-width": 3 } });
    m.on("click", "cad", (e) => {
      const p = e.features[0].properties;
      new maplibregl.Popup().setLngLat(e.lngLat).setHTML(`<b>Figura #${p.i}</b><br>${esc(p.layer)}<br>${fmt(p.area_m2)} m²`).addTo(m);
    });
    m.on("click", ["sites", "sites-other"], (e) => {
      const p = e.features[0].properties;
      new maplibregl.Popup().setLngLat(e.lngLat).setHTML(`<b>${esc(p.name)}</b><br>${fmt(p.site_m2)} m² · libre ${fmt(p.free_m2)} m²`).addTo(m);
    });
    S.mapReady = true;
    res();
  }));
}

async function refreshMap(fit) {
  if (!S.mapReady) return;
  const m = S.map, d = S.d;
  const sites = d.sites.map((s, n) => ({ type: "Feature", geometry: s.geometry,
    properties: { n, name: s.name, site_m2: s.site_m2, free_m2: s.free_m2 } }));
  const main = d.sites[0];
  m.getSource("sites").setData({ type: "FeatureCollection", features: sites });
  m.getSource("free").setData(main?.free ? { type: "Feature", geometry: main.free, properties: {} } : EMPTY);
  m.getSource("restricted").setData(main?.restricted ? { type: "Feature", geometry: main.restricted, properties: {} } : EMPTY);
  const merge = async (name) => {
    const feats = [];
    for (const l of d.layers.filter((x) => x.layer === name)) {
      try { feats.push(...(await api(fileUrl(l.path))).features); } catch { /* skip broken layer */ }
    }
    return { type: "FeatureCollection", features: feats };
  };
  m.getSource("slope").setData(await merge("slope_classes"));
  m.getSource("contour").setData(await merge("contours_5m"));
  const cad = await merge("boundaries");
  m.getSource("cad").setData(cad);
  if (fit) {
    const feats = sites.length ? sites : cad.features.slice(1, 2);
    const b = new maplibregl.LngLatBounds();
    const walk = (c) => (typeof c[0] === "number" ? b.extend(c) : c.forEach(walk));
    feats.forEach((f) => walk(f.geometry.coordinates));
    if (!b.isEmpty()) m.fitBounds(b, { padding: 40, maxZoom: 18, duration: 0 });
  }
}

function toggleLayer(ids, on) {
  for (const id of ids) S.map.getLayer(id) && S.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
}

// ------------------------------------------------------------------ wiring
function activateTab(id) {
  document.querySelectorAll(".pj-side .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === id));
  document.querySelectorAll(".pj-side .tabpane").forEach((p) => { p.hidden = p.id !== id; });
}

async function init() {
  // The basemap can be slow (external tiles): never make the data wait for it.
  S.chat = setupChat({ $, esc, fmt, mill, api, jpost, state: () => S,
    fieldLabel: (k) => FIELD[k]?.[1] || k,
    applyInputs: (changes) => {
      S.inputs = { ...S.inputs, ...changes };
      renderVars(); schedule();
      say("Valores del chat aplicados a las variables (no se guardan hasta que guarde un escenario).");
    } });
  initMap().then(() => { S.chat.mapReady(S.map); if (S.d) refreshMap(true); });
  $("pj-select").addEventListener("change", (e) => openDossier(e.target.value));
  $("pj-new").addEventListener("click", async () => {
    const name = prompt("Nombre del nuevo proyecto (p. ej. Hacienda Guadalajara):");
    if (!name) return;
    try { const d = await jpost("/dossiers", { name }); await loadList(d.slug); }
    catch (err) { say(err.message, true); }
  });
  $("land-select").addEventListener("change", (e) => chooseLand(e.target.value, null));
  $("preset-btns").addEventListener("click", (e) => {
    const k = e.target.dataset.preset; if (!k) return;
    S.inputs = { ...presetInputs(k), ...landInputs(S.land) }; renderVars(); schedule();
  });
  $("saved-select").addEventListener("change", (e) => {
    const sc = S.d.scenarios[e.target.value]; if (!sc) return;
    const o = S.d.land.find((x) => x.key === sc.land_key);
    if (o) { S.land = o; $("land-select").value = o.key; }
    S.inputs = { ...sc.inputs }; $("scn-name").value = e.target.value; renderVars(); schedule();
  });
  $("saved-del").addEventListener("click", async () => {
    const n = $("saved-select").value; if (!n || !confirm(`¿Borrar el escenario "${n}"?`)) return;
    await api(`/dossiers/${encodeURIComponent(S.slug)}/scenarios/${encodeURIComponent(n)}`, { method: "DELETE" });
    await reload();
  });
  $("scn-save").addEventListener("click", async () => {
    const name = $("scn-name").value.trim(); if (!name) return say("Póngale nombre al escenario.", true);
    try {
      await jpost(`/dossiers/${encodeURIComponent(S.slug)}/scenarios`, { name, inputs: S.inputs, land_key: S.land?.key });
      say(`Escenario "${name}" guardado.`); await reload();
    } catch (err) { say(err.message, true); }
  });
  $("var-groups").addEventListener("input", onVarInput);
  $("var-groups").addEventListener("change", onVarInput);
  $("results").addEventListener("change", (e) => {
    if (e.target.id === "sens-row") S.sens.row = e.target.value;
    else if (e.target.id === "sens-col") S.sens.col = e.target.value;
    else return;
    schedule();
  });
  document.querySelectorAll(".pj-side .tab").forEach((b) => b.addEventListener("click", () => activateTab(b.dataset.tab)));
  $("tab-docs").addEventListener("click", onDocsClick);
  $("tab-docs").addEventListener("change", async (e) => {
    if (e.target.id === "up-file" && e.target.files.length) uploadFiles([...e.target.files]);
    if (e.target.id === "site-pick" && e.target.value) await patch({ site_ids: [...S.d.site_ids, e.target.value] });
  });
  $("tab-docs").addEventListener("dragover", (e) => { e.preventDefault(); $("drop")?.classList.add("over"); });
  $("tab-docs").addEventListener("dragleave", () => $("drop")?.classList.remove("over"));
  $("tab-docs").addEventListener("drop", (e) => { e.preventDefault(); $("drop")?.classList.remove("over");
    if (e.dataTransfer.files.length) uploadFiles([...e.dataTransfer.files]); });
  $("tab-data").addEventListener("click", onDataClick);
  $("lyr-ortho").addEventListener("change", (e) => toggleLayer(["ortho"], e.target.checked));
  $("lyr-free").addEventListener("change", (e) => toggleLayer(["free", "free-line", "restricted"], e.target.checked));
  $("lyr-slope").addEventListener("change", (e) => toggleLayer(["slope"], e.target.checked));
  $("lyr-contour").addEventListener("change", (e) => toggleLayer(["contour", "contour-lbl"], e.target.checked));
  $("lyr-cad").addEventListener("change", (e) => toggleLayer(["cad", "cad-lbl"], e.target.checked));
  try { await loadList(); } catch (err) { say(`No se pudo cargar: ${err.message}`, true); }
}

init();
