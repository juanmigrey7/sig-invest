// Renders the report of an area analysis (/sites/{id}/analyze) as HTML.
// Shared by the map sidebar (app.js) and the printable page (informe.html).

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const fmt = (n, d = 0) => (n == null ? "—" : Number(n).toLocaleString("es-CO",
  { maximumFractionDigits: d }));
export const money = (v) => (v == null ? "—" : "$" + fmt(v));
const millions = (v) => (v == null ? "—" : `$${fmt(v / 1e6)} M`);
const tag = (kind) => (kind === "estimated"
  ? '<span class="tag est">estimado</span>' : '<span class="tag obs">observado</span>');

const SEMAFORO_ES = { verde: "Verde", amarillo: "Amarillo", rojo: "Rojo" };
const ORIGIN_ES = { drawn: "dibujada en el mapa", kml: "importada de Google Earth (KML/KMZ)",
  geojson: "importada (GeoJSON)", parcels: "englobe de predios del catastro" };
const CLASS_ES = { low: "Baja", medium: "Media", high: "Alta" };
const TREAT_ES = { development: "Desarrollo", consolidation: "Consolidación",
  conservation: "Conservación", integral_upgrading: "Mejoramiento integral",
  renewal_reactivation: "Renovación (reactivación)", renewal_redevelopment: "Renovación (redesarrollo)" };
const ACT_ES = { mixed_use: "Usos mixtos", residential: "Residencial", industrial: "Industrial",
  structuring_axis: "Eje estructurante" };
const KIND_ES = { apartment: "Apartamento", house: "Casa", lot: "Lote", farm: "Predio rural",
  commercial: "Local", office: "Oficina", warehouse: "Bodega", other: "Inmueble", unknown: "Inmueble" };
const LISTS = [
  ["puntos_a_favor", "A favor"],
  ["puntos_en_contra", "En contra"],
  ["que_falta_verificar", "Qué falta verificar"],
  ["siguientes_analisis", "Siguientes pasos sugeridos"],
];
const SCEN = [["conservador", "Conservador"], ["base", "Base"], ["optimista", "Optimista"]];

function factTip(facts) {
  return (facts || []).map((f) => `${f.key} = ${f.value} (${f.valuation === "estimated"
    ? "estimado" : "observado"}; fuente: ${f.source})`).join("\n");
}

function section(title, body, open) {
  return `<details class="rep" ${open ? "open" : ""}><summary>${esc(title)}</summary>${body}</details>`;
}

function distBar(dist) {
  const entries = Object.entries(dist || {});
  if (!entries.length) return '<span class="muted">sin datos</span>';
  return entries.sort().map(([k, v]) => `${esc(CLASS_ES[k] || k)}: ${fmt(v)} %`).join(" · ");
}

function summaryBlock(r) {
  const a = r.areas;
  const s = r.summary || {};
  const i = r.interpretation;
  const base = r.valuation?.scenarios?.base;
  let html = "";
  if (i) {
    const sem = i.semaforo;
    html += `<div class="semaforo ${esc(sem.color)}"><span class="dot"></span>
      <div><b>Semáforo: ${esc(SEMAFORO_ES[sem.color] || sem.color)}</b><br>
      ${sem.reasons.map(esc).join("<br>")}</div></div>
      <p class="headline">${esc(i.headline)}</p>`;
  }
  html += `<div class="kpis">
    <div><span>Área trazada</span><b>${fmt(a.site_m2)} m²</b><small>${fmt(r.site.area_ha, 2)} ha</small></div>
    <div><span>Predios del catastro</span><b>${fmt(r.parcels.length)}</b><small>${fmt(a.private_pct, 0)} % del área es privada</small></div>
    <div><span>Con restricciones</span><b>${fmt(a.restricted_pct, 0)} %</b><small>${fmt(a.restricted_m2)} m²</small></div>
    <div><span>Aprovechable</span><b>${fmt(a.buildable_m2)} m²</b><small>libre y privada ${tag("estimated")}</small></div>
    ${base ? `<div><span>Suelo (residual base)</span><b>${money(base.land_per_gross_m2)}/m²</b><small>total ${millions(base.land_value)} ${tag("estimated")}</small></div>
    <div><span>Si se aporta (valor hoy)</span><b>${money(base.pv_per_gross_m2)}/m²</b><small>pago al final del proyecto</small></div>` : ""}
  </div>`;
  if (s.norm) html += `<p class="muted">Norma principal: ${esc(s.norm)}.</p>`;
  return html;
}

function parcelsBlock(r) {
  if (!r.parcels.length) {
    return '<p class="muted">El área no toca predios del catastro cargado (¿vía, espacio público o zona rural?).</p>';
  }
  let html = `<table class="grid"><tr><th>Predio (NPN)</th><th>Matrícula</th><th>Área predio</th>
    <th>Dentro del trazado</th><th>Libre</th></tr>`;
  for (const p of r.parcels) {
    html += `<tr><td><a href="/?predio=${esc(p.npn)}" target="_blank" rel="noopener">${esc(p.npn)}</a></td>
      <td>${esc(p.matricula || "—")}</td><td>${fmt(p.parcel_area_m2)} m²</td>
      <td>${fmt(p.overlap_m2)} m² (${fmt(p.pct_of_parcel, 0)} %)</td><td>${fmt(p.free_m2)} m²</td></tr>`;
  }
  html += "</table>";
  if (r.areas.non_private_m2 > 1) {
    html += `<p class="muted">${fmt(r.areas.non_private_m2)} m² del trazado no pertenecen a ningún predio
      (vías o espacio público) y no cuentan como lote.</p>`;
  }
  return html;
}

function normBlock(r) {
  const zoning = r.overlays.filter((o) => o.theme === "zoning")
    .sort((x, y) => (y.overlap_m2 || 0) - (x.overlap_m2 || 0));
  const others = r.overlays.filter((o) => o.theme !== "zoning" && o.theme !== "boundary");
  let html = "<h4>Norma urbana (POT)</h4>";
  if (!zoning.length) html += '<p class="muted">Sin norma urbana cargada (¿suelo rural?).</p>';
  for (const o of zoning) {
    html += `<div class="overlay"><b>${esc(o.norm_code || "")} · ${esc(o.treatment_local || TREAT_ES[o.treatment] || "")} · ${esc(o.local_class || ACT_ES[o.canonical_class] || "")}</b>
      Cubre ${fmt(o.overlap_m2)} m² (${fmt(o.overlap_pct, 1)} % del área) ${tag("estimated")}</div>`;
  }
  html += `<h4>Restricciones y afectaciones</h4>
    <p>Unión sin doble conteo: <b>${fmt(r.areas.restricted_m2)} m²</b> (${fmt(r.areas.restricted_pct, 1)} %).
    Libre: <b>${fmt(r.areas.free_m2)} m²</b> ${tag("estimated")}</p>`;
  for (const o of others) {
    const amount = o.overlap_m2 != null
      ? `${fmt(o.overlap_m2)} m² (${fmt(o.overlap_pct, 1)} %)` : `a ${fmt(o.distance_m)} m`;
    html += `<div class="overlay"><b>${esc(o.title)}${o.label ? ` · ${esc(o.label)}` : ""}</b>
      ${o.plan_code ? `plano ${esc(o.plan_code)} · ` : ""}${amount} ${tag("estimated")}</div>`;
  }
  html += `<p class="muted">${esc(r.areas.note)}</p>`;
  return html;
}

function terrainBlock(r) {
  const t = r.terrain || {};
  if (t.status === "not_requested") {
    return '<p class="muted">No consultado. Repita el análisis con "Consultar servidor municipal" activado (desde el computador de la casa).</p>';
  }
  if (t.status !== "ok") return `<p class="warn">No se pudo consultar: ${esc(t.status)}</p>`;
  let html = `<p class="muted">${esc(t.method)}; ${fmt(t.n_points_free)} de esos puntos caen en el área libre.</p>
    <table class="grid"><tr><th>Capa</th><th>Toda el área</th><th>Solo área libre</th></tr>`;
  for (const l of t.layers) {
    html += `<tr><td>${esc(l.title)}<br><span class="muted">${esc(l.labels_status)}</span></td>
      <td>${distBar(l.whole.distribution)}</td><td>${distBar(l.free.distribution)}</td></tr>`;
  }
  return `${html}</table>`;
}

function contextBlock(r) {
  const c = r.context || {};
  if (c.status === "not_requested") {
    return '<p class="muted">No consultado (requiere "Consultar servidor municipal").</p>';
  }
  if (!(c.items || []).length) return `<p class="muted">Sin datos (${esc(c.status)}).</p>`;
  let html = '<table class="grid"><tr><th>Dato</th><th>Valor</th></tr>';
  for (const it of c.items) {
    let v;
    if (it.status !== "ok") v = `<span class="muted">no disponible (${esc(it.status)})</span>`;
    else if (Array.isArray(it.value)) {
      v = it.value.map((x) => `zona ${esc(x.label)}: ${fmt(x.value)} ${esc(it.unit || "")}`).join("<br>") || "ninguna";
    } else v = `${fmt(it.value)} ${esc(it.unit || "")}`;
    html += `<tr><td><a href="${esc(it.source_ref)}" target="_blank" rel="noopener">${esc(it.title)}</a>
      ${it.note ? `<br><span class="muted">${esc(it.note)}</span>` : ""}</td><td>${v} ${it.status === "ok" ? tag("observed") : ""}</td></tr>`;
  }
  return `${html}</table>`;
}

function comparablesBlock(r) {
  const c = r.comparables;
  let html = `<p class="muted">${esc(c.label)} Radio: ${fmt(c.radius_m)} m.</p>`;
  const st = Object.entries(c.stats || {});
  if (st.length) {
    html += '<table class="grid"><tr><th>Tipo</th><th>Anuncios</th><th>Mediana $/m²</th><th>Rango</th></tr>';
    for (const [k, s] of st) {
      html += `<tr><td>${esc(KIND_ES[k] || k)}</td><td>${s.n}</td><td>${money(s.median_m2)}</td>
        <td>${money(s.min_m2)} – ${money(s.max_m2)}</td></tr>`;
    }
    html += "</table>";
  } else {
    html += '<p class="muted">No hay anuncios cargados cerca. Agréguelos en data/listings/manual.csv.</p>';
  }
  for (const s of c.possible_same_lot || []) {
    html += `<p class="warn">¿Es este mismo lote? Anuncio de ${esc(KIND_ES[s.kind] || s.kind)} a ${fmt(s.distance_m)} m
      con ${fmt(s.area_land_m2 || s.area_m2)} m² (${fmt(s.diff_pct, 1)} % de diferencia con ${fmt(s.matched_area_m2)} m²),
      pide ${millions(s.price)}${s.url ? ` · <a href="${esc(s.url)}" target="_blank" rel="noopener">ver</a>` : ""}.</p>`;
  }
  const items = (c.items || []).slice(0, 15);
  if (items.length) {
    html += '<h4>Más cercanos</h4><table class="grid"><tr><th>Tipo</th><th>Distancia</th><th>Precio</th><th>$/m²</th></tr>';
    for (const it of items) {
      const what = `${esc(KIND_ES[it.kind] || it.kind)} · ${it.channel === "auction" ? "remate (avalúo)" : "anuncio"}`;
      html += `<tr><td>${what}${it.barrio ? `<br><span class="muted">${esc(it.barrio)}</span>` : ""}</td>
        <td>${fmt(it.distance_m)} m</td><td>${millions(it.price)}</td><td>${money(it.price_per_m2)}</td></tr>`;
    }
    html += "</table>";
  }
  return html;
}

function valuationBlock(r) {
  const v = r.valuation;
  if (!v) return '<p class="muted">Este mercado no tiene modelo de valor residual configurado.</p>';
  let html = `<p class="${v.price_basis.source === "assumption" ? "warn" : "muted"}">${esc(v.price_basis.text)}</p>
    <p class="muted">Base de cálculo: ${fmt(v.free_m2)} m² aprovechables sobre ${fmt(v.gross_m2)} m² brutos.</p>
    <table class="grid"><tr><th></th>${SCEN.map(([, t]) => `<th>${t}</th>`).join("")}</tr>`;
  const row = (label, f) => `<tr><th>${label}</th>${SCEN.map(([k]) => `<td>${f(v.scenarios[k])}</td>`).join("")}</tr>`;
  html += row("Cesiones", (s) => `${fmt(s.inputs.cesion * 100)} %`);
  html += row("Índice de construcción (IC)", (s) => fmt(s.inputs.ic, 1));
  html += row("Precio venta $/m²", (s) => money(s.inputs.price_m2));
  html += row("Costo directo $/m²", (s) => money(s.inputs.cost_m2));
  html += row("Área vendible", (s) => `${fmt(s.sellable_m2)} m² (~${fmt(s.units_100m2)} aptos)`);
  html += row("Ventas", (s) => millions(s.sales));
  html += row("<b>Valor del suelo</b>", (s) => `<b>${millions(s.land_value)}</b>`);
  html += row("Suelo / ventas", (s) => `${fmt(s.alpha_pct, 1)} %${s.capped_by_alpha ? " (tope)" : ""}`);
  html += row("<b>$/m² bruto</b>", (s) => `<b>${money(s.land_per_gross_m2)}</b>`);
  html += row("Valor hoy si se aporta", (s) => `${money(s.pv_per_gross_m2)}/m²`);
  html += "</table>";
  const sens = v.sensitivity;
  html += `<h4>Sensibilidad ($/m² bruto, escenario base)</h4><table class="grid"><tr><th>IC \\ costo</th>
    ${sens.cost_columns.map((c) => `<th>${millions(c).replace(" M", " M/m²")}</th>`).join("")}</tr>`;
  for (const rw of sens.rows) {
    html += `<tr><th>${fmt(rw.ic, 1)}</th>${rw.values.map((x) => `<td>${money(x)}</td>`).join("")}</tr>`;
  }
  html += "</table>";
  html += `<ul class="interp">${(v.notes || []).map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
  return html;
}

function interpretationBlock(r) {
  const i = r.interpretation;
  if (!i) return '<p class="muted">Sin reglas de interpretación para este mercado.</p>';
  let html = `<p class="muted">Confianza: ${esc(i.confianza)} · pase el mouse sobre cada punto para ver el dato y su fuente.</p>`;
  for (const [key, title] of LISTS) {
    const items = i[key] || [];
    if (!items.length) continue;
    html += `<h4>${esc(title)}</h4><ul class="interp">`;
    for (const it of items) html += `<li title="${esc(factTip(it.facts))}">${esc(it.text)}</li>`;
    html += "</ul>";
  }
  for (const g of i.que_significa || []) {
    html += `<details class="term"><summary>${esc(g.termino)}</summary><p>${esc(g.explicacion)}</p></details>`;
  }
  return html;
}

function sourcesBlock(r) {
  const refs = new Map();
  for (const o of r.overlays) if (o.source_ref) refs.set(o.source_ref, o.title);
  for (const l of r.terrain?.layers || []) refs.set(l.source_ref, l.title);
  for (const it of r.context?.items || []) refs.set(it.source_ref, it.title);
  let html = '<ul class="sources">';
  for (const [ref, title] of refs) {
    const link = /^https?:/.test(ref) ? `<a href="${esc(ref)}" target="_blank" rel="noopener">${esc(ref)}</a>` : esc(ref);
    html += `<li>${esc(title)}: ${link}</li>`;
  }
  html += `</ul><p class="muted">Generado ${esc((r.generated_at || "").replace("T", " ").slice(0, 16))} UTC ·
    método: ${esc(r.method)}</p>`;
  return html;
}

export function reportHTML(r, { open = false } = {}) {
  const site = r.site;
  let html = `<div class="rep-head"><b>${esc(site.name)}</b>
    <span class="muted">Área ${esc(ORIGIN_ES[site.origin] || site.origin)}${site.source_ref ? ` · ${esc(site.source_ref)}` : ""}</span></div>`;
  html += summaryBlock(r);
  for (const w of r.warnings || []) html += `<p class="warn small">${esc(w)}</p>`;
  html += section("Interpretación y sugerencias", interpretationBlock(r), true);
  html += section("Predios que toca (englobe)", parcelsBlock(r), open);
  html += section("Norma y restricciones", normBlock(r), open);
  html += section("Pendientes y amenaza", terrainBlock(r), open);
  html += section("Contexto (valor catastral, obras, servicios)", contextBlock(r), open);
  html += section("Comparables cercanos", comparablesBlock(r), open);
  html += section("Valor residual del suelo", valuationBlock(r), open);
  html += section("Fuentes", sourcesBlock(r), open);
  html += `<p class="warn small">${esc(r.interpretation?.disclaimer || "")}</p>`;
  return html;
}

export function suggestionsHTML(s) {
  let html = `<p><b>Veredicto:</b> ${esc(s.verdict)}</p>`;
  if ((s.suggestions || []).length) {
    html += "<ul class=\"interp\">" + s.suggestions.map((x) => `<li title="${esc((x.based_on || []).join(", "))}"><b>${esc(x.title)}.</b> ${esc(x.text)}</li>`).join("") + "</ul>";
  }
  if ((s.questions_for_owner || []).length) {
    html += "<h4>Preguntas para usted</h4><ul class=\"interp\">" + s.questions_for_owner.map((q) => `<li>${esc(q)}</li>`).join("") + "</ul>";
  }
  if ((s.unverified || []).length) {
    html += "<h4>Sin verificar</h4><ul class=\"interp\">" + s.unverified.map((q) => `<li>${esc(q)}</li>`).join("") + "</ul>";
  }
  return `${html}<p class="muted">${esc(s.method || "")}</p>`;
}
