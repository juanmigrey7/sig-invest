// "Explorar zonas": hexagon heat map of the zone opportunity index (IOZ).
// The server sends each cell's five pillar scores once; the browser combines them with the
// profile weights, so moving a slider recolours the map instantly (same formula as
// core/zones/scoring.py::zone_index).

const zs = {
  on: false, cfg: null, cells: [], profile: null, weights: {}, minConf: 0.5, minSafe: 0,
  onlyVacant: false, advanced: false, selected: null, card: null,
  refresh: () => {}, map: null,
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const $ = (id) => document.getElementById(id);
const TERM_ES = {
  development: "Desarrollo", consolidation: "Consolidación", conservation: "Conservación",
  integral_upgrading: "Mejoramiento integral", renewal_reactivation: "Renovación – reactivación",
  renewal_redevelopment: "Renovación – redesarrollo", mixed_use: "Usos mixtos",
  residential: "Residencial", industrial: "Industrial", structuring_axis: "Eje estructurante",
  low: "baja", medium: "media", high: "alta",
};
const KIND_ES = { apartment: "Apartamento", house: "Casa", lot: "Lote", farm: "Predio rural",
  commercial: "Local", office: "Oficina", warehouse: "Bodega" };
const term = (t) => TERM_ES[t] || t;
const CLASS_ES = { green: "verde", yellow: "amarillo", red: "rojo", insufficient: "gris" };
const CLASS_TEXT = {
  green: "Entre las mejores zonas de la ciudad para este perfil",
  yellow: "Zona intermedia: revise los pilares débiles",
  red: "En la mitad baja de la ciudad para este perfil",
  insufficient: "Datos insuficientes para calificar con confianza",
};

// IOZ = sum(w*c*P)/sum(w*c); confidence = sum(w*c)/sum(w) (missing pillars give their weight away)
export function zoneIndex(pillars, weights) {
  let num = 0; let den = 0; let total = 0;
  for (const [k, w] of Object.entries(weights)) {
    if (w <= 0) continue;
    total += w;
    const p = pillars[k];
    if (!p || p.score == null) continue;
    num += w * p.confidence * p.score;
    den += w * p.confidence;
  }
  return { score: den ? num / den : null, confidence: total ? den / total : 0 };
}

function classOf(r) {
  const c = zs.cfg.classes;
  if (r.score == null || r.confidence < c.min_confidence) return "insufficient";
  if (r.score >= c.green) return "green";
  if (r.score >= c.yellow) return "yellow";
  return "red";
}

// red (0) -> amber (50) -> green (100)
function rampColor(score) {
  const stops = [[0, [220, 38, 38]], [50, [234, 179, 8]], [100, [22, 163, 74]]];
  const s = Math.max(0, Math.min(100, score));
  for (let i = 1; i < stops.length; i++) {
    const [s1, c1] = stops[i]; const [s0, c0] = stops[i - 1];
    if (s <= s1) {
      const t = (s - s0) / (s1 - s0);
      return c0.map((v, j) => Math.round(v + t * (c1[j] - v)));
    }
  }
  return stops[stops.length - 1][1];
}

function passes(f) {
  const p = f.properties;
  if (zs.minSafe > 0) {
    const safe = p.pillars.riesgo;
    if (!safe || safe.score == null || safe.score < zs.minSafe) return false;
  }
  if (zs.onlyVacant && !(p.large_vacant_lots > 0)) return false;
  return true;
}

function recompute() {
  for (const f of zs.cells) {
    const r = zoneIndex(f.properties.pillars, zs.weights);
    f.properties._ioz = r;
    f.properties._class = classOf(r);
    f.properties._pass = passes(f);
  }
  const c = zs.cfg.classes;
  if (c.mode === "rank") { // green = best share of the city for this profile (scoring.py)
    const valid = zs.cells.filter((f) => f.properties._class !== "insufficient")
      .sort((a, b) => b.properties._ioz.score - a.properties._ioz.score);
    valid.forEach((f, i) => {
      const frac = i / valid.length;
      f.properties._class = frac < c.green_top ? "green" : (frac < c.yellow_top ? "yellow" : "red");
      f.properties._rank = i + 1;
    });
  }
}

export function zoneDeckLayers() {
  if (!zs.on || !zs.cells.length) return [];
  const layers = [new deck.GeoJsonLayer({
    id: "zones",
    data: zs.cells,
    pickable: true,
    stroked: true,
    filled: true,
    lineWidthUnits: "pixels",
    getLineWidth: 0.5,
    getLineColor: [255, 255, 255, 160],
    getFillColor: (f) => {
      const p = f.properties;
      if (!p._pass) return [200, 200, 200, 25];
      if (p._ioz.score == null || p._ioz.confidence < zs.minConf) return [150, 150, 150, 70];
      return [...rampColor(p._ioz.score), 150];
    },
    updateTriggers: { getFillColor: [JSON.stringify(zs.weights), zs.minConf, zs.minSafe,
      zs.onlyVacant] },
  })];
  if (zs.selected) {
    layers.push(new deck.GeoJsonLayer({
      id: "zone-selected", data: [zs.selected], stroked: true, filled: false,
      lineWidthUnits: "pixels", getLineWidth: 3, getLineColor: [17, 24, 39, 255],
    }));
  }
  return layers;
}

export function zoneTooltip(object) {
  const p = object.properties;
  const r = p._ioz || {};
  const score = r.score == null ? "sin datos" : Math.round(r.score);
  return `Zona ${p.key} · índice ${score}/100 · confianza ${Math.round((r.confidence || 0) * 100)} %` +
    "\nClic para ver la ficha";
}

export async function onZoneClick(object) {
  zs.selected = object;
  zs.refresh();
  const res = await fetch(`/zones/${encodeURIComponent(object.properties.key)}`);
  if (!res.ok) {
    $("zone-body").innerHTML = `<p class="muted">No se pudo cargar la zona (${res.status}).</p>`;
    $("zone-info").hidden = false;
    return;
  }
  zs.card = await res.json();
  scrollNext = true;
  renderCard();
}

function fmtValue(v, unit) {
  if (v == null) return "—";
  if (unit === "share") return `${Math.round(v * 100)} %`;
  if (unit === "COP/m²") return `$${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 0 })}/m²`;
  if (unit === "m") return `${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 0 })} m`;
  return `${Number(v).toLocaleString("es-CO", { maximumFractionDigits: 1 })}${unit ? ` ${esc(unit)}` : ""}`;
}

function bar(score, color) {
  const w = score == null ? 0 : Math.max(2, Math.round(score));
  return `<span class="zbar"><span style="width:${w}%;background:${color}"></span></span>`;
}

function renderCard() {
  const c = zs.card;
  if (!c) return;
  const r = zoneIndex(c.pillars, zs.weights);
  const cell = zs.cells.find((f) => f.properties.key === c.key);
  const cls = cell ? cell.properties._class : classOf(r);
  const nValid = zs.cells.filter((f) => f.properties._rank).length;
  const rankTxt = cell && cell.properties._rank
    ? ` · puesto ${cell.properties._rank} de ${nValid}` : "";
  const prof = zs.cfg.profiles[zs.profile];
  const tuned = prof && Object.entries(prof.weights).some(([k, w]) => zs.weights[k] !== w);
  const totalW = Object.values(zs.weights).reduce((a, b) => a + Math.max(0, b), 0) || 1;
  let html = `<div class="semaforo ${CLASS_ES[cls]}">
      <span class="dot"></span><div><b>${r.score == null ? "Sin calificación" : `${Math.round(r.score)} / 100`}</b>
      · ${esc(CLASS_TEXT[cls])}<br><span class="muted">Perfil: ${esc(prof ? prof.label : "personalizado")}${tuned ? " (ajustado)" : ""} ·
      confianza ${Math.round(r.confidence * 100)} %${rankTxt} · ${Number(c.land_area_m2 / 10000).toLocaleString("es-CO", { maximumFractionDigits: 1 })} ha</span></div></div>`;
  html += "<h3>Por qué tiene esta nota</h3><div class=\"pillars\">";
  for (const [k, pil] of Object.entries(zs.cfg.pillars)) {
    const p = c.pillars[k] || {};
    const w = Math.round(100 * Math.max(0, zs.weights[k] || 0) / totalW);
    const col = p.score == null ? "#bbb" : `rgb(${rampColor(p.score).join(",")})`;
    html += `<div class="prow" title="${esc(pil.description)}"><span class="plabel">${esc(pil.label)}</span>
      ${bar(p.score, col)}<span class="pval">${p.score == null ? "—" : Math.round(p.score)}</span>
      <span class="muted pw">peso ${w} %${p.confidence < 1 ? ` · conf. ${Math.round((p.confidence || 0) * 100)} %` : ""}</span></div>`;
  }
  html += "</div>";
  const item = (x) => `<li>${esc(x.label)}: <b>${fmtValue(x.value, x.unit)}</b>
    <span class="muted">(nota ${Math.round(x.score)})</span>${x.valuation === "estimated" ? ' <span class="tag est">estimado</span>' : ""}</li>`;
  if (c.explain.pros.length) html += `<h3>A favor</h3><ul class="interp">${c.explain.pros.slice(0, 5).map(item).join("")}</ul>`;
  if (c.explain.cons.length) html += `<h3>En contra</h3><ul class="interp">${c.explain.cons.slice(0, 5).map(item).join("")}</ul>`;
  if (c.explain.missing.length) {
    html += `<p class="muted">Sin dato en esta zona: ${c.explain.missing.map((x) => esc(x.label)).join(", ")}.</p>`;
  }
  if (c.offers.length) {
    html += "<h3>Remates y anuncios dentro de la zona</h3><ul class=\"interp\">";
    for (const o of c.offers) {
      const link = o.notice_url || o.listing_url;
      const what = o.channel === "auction" ? "Remate" : "Anuncio";
      html += `<li>${what} · ${esc(KIND_ES[o.kind] || "Inmueble")}${o.auction_at ? ` · ${esc(o.auction_at.slice(0, 10))}` : ""}
        ${link ? ` · <a href="${esc(link)}" target="_blank" rel="noopener">ver fuente</a>` : ""}</li>`;
    }
    html += "</ul><p class=\"warn small\">Verifique cada remate contra el aviso del juzgado y el certificado de tradición.</p>";
  }
  if (zs.advanced) {
    html += "<h3>Todos los indicadores</h3><table class=\"kv zind\"><tr><th>Indicador</th><td><b>Valor · nota</b></td></tr>";
    for (const i of c.indicators) {
      const src = i.sources.map((s) => (s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : esc(s.title))).join(", ");
      const extra = i.detail.dominant ? ` · ${esc(term(i.detail.dominant))}`
        : (i.detail.class ? ` · ${esc(term(i.detail.class))}` : "");
      const tag = i.value == null ? '<span class="tag">sin dato</span>'
        : (i.valuation === "estimated" ? '<span class="tag est">estimado</span>' : '<span class="tag obs">observado</span>');
      html += `<tr><th>${esc(i.label)}${i.weight === 0 ? ' <span class="muted">(informativo)</span>' : ""}</th>
        <td>${fmtValue(i.value, i.unit)}${extra} · ${i.score == null ? "—" : Math.round(i.score)}
        ${tag}<br><span class="muted">${src}</span></td></tr>`;
    }
    html += "</table>";
  }
  html += `<h3>Qué falta verificar</h3><ul class="interp">${c.to_verify.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
  html += `<p class="warn small">${esc(c.warning)}</p>
    <p class="muted">Zona ${esc(c.key)} · cálculo del ${esc((c.run.computed_at || "").slice(0, 10))}</p>`;
  const wasHidden = $("zone-info").hidden;
  $("zone-body").innerHTML = html;
  $("zone-info").hidden = false;
  if (wasHidden || scrollNext) $("zone-info").scrollIntoView({ behavior: "smooth", block: "start" });
  scrollNext = false;
}
let scrollNext = false;

function renderTop() {
  const ranked = zs.cells
    .filter((f) => f.properties._pass && f.properties._ioz.score != null
      && f.properties._ioz.confidence >= zs.minConf)
    .sort((a, b) => b.properties._ioz.score - a.properties._ioz.score)
    .slice(0, 10);
  $("zn-top").innerHTML = ranked.length ? ranked.map((f) => {
    const p = f.properties;
    const vac = p.large_vacant_lots > 0 ? ` · ${p.large_vacant_lots} lote(s) vacío(s)` : "";
    const offers = p.offers > 0 ? ` · ${p.offers} oferta(s)` : "";
    return `<li data-key="${esc(p.key)}"><b>${Math.round(p._ioz.score)}</b> · zona ${esc(p.key)}${vac}${offers}</li>`;
  }).join("") : "<li class=\"muted\">Ninguna zona cumple los filtros.</li>";
  $("zn-top").querySelectorAll("li[data-key]").forEach((li) => {
    li.addEventListener("click", () => {
      const f = zs.cells.find((x) => x.properties.key === li.dataset.key);
      if (!f) return;
      const ring = f.geometry.coordinates[0];
      const lon = ring.reduce((a, c) => a + c[0], 0) / ring.length;
      const lat = ring.reduce((a, c) => a + c[1], 0) / ring.length;
      zs.map.flyTo({ center: [lon, lat], zoom: 15.5 });
      onZoneClick(f);
    });
  });
}

function update() {
  recompute();
  renderTop();
  renderCard();
  zs.refresh();
}

function renderSliders() {
  $("zn-sliders").innerHTML = Object.entries(zs.cfg.pillars).map(([k, p]) => `
    <label class="zslider" title="${esc(p.description)}"><span>${esc(p.label)}</span>
      <input type="range" min="0" max="50" step="1" data-pillar="${esc(k)}" value="${zs.weights[k] ?? 0}">
      <output>${zs.weights[k] ?? 0}</output></label>`).join("");
  $("zn-sliders").querySelectorAll("input[type=range]").forEach((inp) => {
    inp.addEventListener("input", () => {
      zs.weights[inp.dataset.pillar] = Number(inp.value);
      inp.nextElementSibling.textContent = inp.value;
      update();
    });
  });
}

function setProfile(name) {
  zs.profile = name;
  zs.weights = { ...zs.cfg.profiles[name].weights };
  $("zn-profile-desc").textContent = zs.cfg.profiles[name].description || "";
  renderSliders();
  update();
}

async function loadZones() {
  const [cfgRes, cellsRes] = await Promise.all([fetch("/zones/config"), fetch("/zones")]);
  if (!cfgRes.ok) {
    $("zn-run").textContent = "Este mercado no tiene configuración de zonas.";
    return;
  }
  zs.cfg = await cfgRes.json();
  const fc = cellsRes.ok ? await cellsRes.json() : { features: [] };
  zs.cells = fc.features;
  const run = zs.cfg.run;
  if (!run) {
    $("zn-run").innerHTML = "Todavía no hay cálculo de zonas. Ejecute <code>python -m core.zones.cli build --market co_manizales</code>.";
  } else {
    $("zn-run").textContent = `${run.cells} zonas · calculado el ${(run.computed_at || "").slice(0, 10)}`
      + (run.stale_config ? " · la configuración cambió: vuelva a calcular" : "")
      + (run.notes && run.notes.length ? ` · ${run.notes.length} aviso(s) de datos faltantes` : "");
  }
  $("zn-profile").innerHTML = Object.entries(zs.cfg.profiles)
    .map(([k, p]) => `<option value="${esc(k)}">${esc(p.label)}</option>`).join("");
  $("zn-profile").value = zs.cfg.default_profile;
  zs.minConf = zs.cfg.classes.min_confidence;
  $("zn-conf").value = String(Math.round(zs.minConf * 100));
  $("zn-conf-out").textContent = `${Math.round(zs.minConf * 100)} %`;
  setProfile(zs.cfg.default_profile);
}

export function initZones({ map, refresh }) {
  zs.map = map;
  zs.refresh = refresh;
  $("zn-on").addEventListener("change", async (ev) => {
    zs.on = ev.target.checked;
    $("zn-body").hidden = !zs.on;
    if (zs.on && !zs.cfg) await loadZones();
    if (!zs.on) { zs.selected = null; $("zone-info").hidden = true; }
    refresh();
  });
  $("zn-profile").addEventListener("change", (ev) => setProfile(ev.target.value));
  $("zn-reset").addEventListener("click", () => setProfile(zs.profile));
  $("zn-conf").addEventListener("input", (ev) => {
    zs.minConf = Number(ev.target.value) / 100;
    $("zn-conf-out").textContent = `${ev.target.value} %`;
    update();
  });
  $("zn-safe").addEventListener("input", (ev) => {
    zs.minSafe = Number(ev.target.value);
    $("zn-safe-out").textContent = ev.target.value === "0" ? "sin filtro" : ev.target.value;
    update();
  });
  $("zn-vacant").addEventListener("change", (ev) => { zs.onlyVacant = ev.target.checked; update(); });
  $("zn-advanced").addEventListener("change", (ev) => { zs.advanced = ev.target.checked; renderCard(); });
  if (new URLSearchParams(location.search).get("zonas") === "1") {
    $("zn-on").checked = true;
    $("zn-on").dispatchEvent(new Event("change"));
  }
}
