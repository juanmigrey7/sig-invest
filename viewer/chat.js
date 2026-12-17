// AI chat about the open project. Questions go to /dossiers/{slug}/chat; answers come from the
// owner's local Claude Code (or the inbox/ assisted mode) with the reasoning, the evidence, map
// drawings computed by the server in metres, charts and what-if scenarios run by the real model.

const PCT = new Set(["usable_share", "steep_share", "cesion", "occupancy", "sellable_ratio",
  "steep_premium", "indirect", "finance", "profit", "alpha_cap", "discount_rate"]);
const CONF = { alta: ["Confianza alta", "ok"], media: ["Confianza media", "mid"], baja: ["Confianza baja", "low"] };
const STATUS = { observed: "observado", estimated: "estimado", owner: "propietario", unverified: "por verificar" };
const EMPTY = { type: "FeatureCollection", features: [] };

export function setupChat(h) {
  // h: { $, esc, fmt, api, jpost, state: () => S, applyInputs(changes), fieldLabel(key) }
  const C = { slug: null, turns: [], visible: new Set(), busy: false, poll: null, map: null, status: null };
  const pane = h.$("tab-chat");
  pane.innerHTML = `
    <div class="chat-head">
      <span id="chat-prov" class="small muted">…</span>
      <button type="button" id="chat-new" class="small" title="Archiva esta conversación y empieza otra">Nueva conversación</button>
    </div>
    <div id="chat-log" class="chat-log" aria-live="polite"></div>
    <form id="chat-form" class="chat-form">
      <textarea id="chat-q" rows="3" maxlength="4000"
        placeholder="Pregunte sobre este proyecto. Ej.: ¿Dónde están los mejores 3.000 m² para construir? Dibújelos."></textarea>
      <div class="chat-actions">
        <span class="small muted">Usa las variables que tiene en pantalla.</span>
        <button type="submit" id="chat-send" class="primary">Preguntar</button>
      </div>
    </form>`;
  const log = h.$("chat-log");

  // ---------------------------------------------------------------- map
  function mapReady(map) {
    C.map = map;
    map.addSource("ai", { type: "geojson", data: EMPTY });
    const col = ["coalesce", ["get", "color"], "#7c3aed"];
    map.addLayer({ id: "ai-fill", type: "fill", source: "ai", filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": col, "fill-opacity": ["coalesce", ["get", "fill_opacity"], 0.35] } });
    map.addLayer({ id: "ai-line", type: "line", source: "ai", filter: ["!=", ["geometry-type"], "Point"],
      paint: { "line-color": col, "line-width": 2.5 } });
    map.addLayer({ id: "ai-pt", type: "circle", source: "ai", filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-color": col, "circle-radius": 7, "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
    map.addLayer({ id: "ai-lbl", type: "symbol", source: "ai",
      layout: { "text-field": ["coalesce", ["get", "label"], ""], "text-size": 12, "text-font": ["Noto Sans Bold"] },
      paint: { "text-color": "#1f2328", "text-halo-color": "#fff", "text-halo-width": 1.5 } });
    map.on("click", ["ai-fill", "ai-line", "ai-pt"], (e) => {
      const p = e.features[0].properties;
      const m = p.area_m2 ? `${h.fmt(p.area_m2)} m²` : p.length_m ? `${h.fmt(p.length_m)} m` : "";
      new maplibregl.Popup().setLngLat(e.lngLat)
        .setHTML(`<b>${h.esc(p.title)}</b>${p.part ? ` · parte ${p.part}` : ""}<br>${m}<br><small>Dibujo del chat IA (ilustrativo)</small>`)
        .addTo(map);
    });
    drawMap();
  }

  function visualById(id) {
    for (const t of C.turns) for (const v of t.visuals || []) if (`${t.id}:${v.id}` === id) return v;
    return null;
  }

  function drawMap() {
    if (!C.map?.getSource("ai")) return;
    const feats = [];
    for (const id of C.visible) feats.push(...(visualById(id)?.geojson?.features || []));
    C.map.getSource("ai").setData({ type: "FeatureCollection", features: feats });
  }

  function zoomTo(v) {
    if (!C.map || !v?.geojson) return;
    const b = new maplibregl.LngLatBounds();
    const walk = (c) => (typeof c[0] === "number" ? b.extend(c) : c.forEach(walk));
    v.geojson.features.forEach((f) => walk(f.geometry.coordinates));
    if (!b.isEmpty()) C.map.fitBounds(b, { padding: 60, maxZoom: 19, duration: 400 });
  }

  // ---------------------------------------------------------------- render
  const md = (s) => DOMPurify.sanitize(marked.parse(s || ""));

  function chartSVG(c) {
    const labels = c.labels || [], series = (c.series || []).slice(0, 4);
    const vals = series.flatMap((s) => s.values || []).filter((x) => Number.isFinite(x));
    if (!labels.length || !vals.length) return "";
    const W = 360, H = 170, L = 46, B = 34, T = 10;
    const max = Math.max(0, ...vals), min = Math.min(0, ...vals), span = max - min || 1;
    const y = (v) => T + (H - T - B) * (1 - (v - min) / span);
    const colors = ["#2563eb", "#f97316", "#16a34a", "#9333ea"];
    const band = (W - L - 6) / labels.length;
    let marks = "";
    series.forEach((s, si) => {
      if (c.type === "line") {
        const pts = (s.values || []).map((v, i) => `${L + band * (i + 0.5)},${y(v)}`).join(" ");
        marks += `<polyline points="${pts}" fill="none" stroke="${colors[si]}" stroke-width="2"/>`;
      } else {
        const bw = (band * 0.8) / series.length;
        (s.values || []).forEach((v, i) => {
          const x = L + band * i + band * 0.1 + bw * si;
          marks += `<rect x="${x}" y="${Math.min(y(v), y(0))}" width="${bw}" height="${Math.abs(y(v) - y(0))}" fill="${colors[si]}"><title>${h.esc(s.name)} · ${h.esc(labels[i])}: ${h.fmt(v, 2)}</title></rect>`;
        });
      }
    });
    const axis = `<line x1="${L}" x2="${W}" y1="${y(0)}" y2="${y(0)}" stroke="#98a2b3"/>
      <text x="${L - 4}" y="${y(max) + 4}" text-anchor="end">${h.fmt(max, 1)}</text>
      <text x="${L - 4}" y="${y(min) + 4}" text-anchor="end">${h.fmt(min, 1)}</text>` +
      labels.map((lb, i) => `<text x="${L + band * (i + 0.5)}" y="${H - B + 14}" text-anchor="middle">${h.esc(String(lb).slice(0, 14))}</text>`).join("");
    const legend = series.length > 1 ? `<div class="small">${series.map((s, i) =>
      `<span class="sw" style="background:${colors[i]}"></span>${h.esc(s.name)}`).join(" &nbsp; ")}</div>` : "";
    return `<figure class="chat-chart"><figcaption>${h.esc(c.title)}${c.unit ? ` <span class="muted">(${h.esc(c.unit)})</span>` : ""}</figcaption>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${h.esc(c.title)}">${axis}${marks}</svg>${legend}</figure>`;
  }

  function changeText(k, v) {
    const val = PCT.has(k) ? `${h.fmt(v * 100, 1)} %` : h.fmt(v, k === "ic" || k === "floors" ? 2 : 0);
    return `${h.esc(h.fieldLabel(k))}: <b>${val}</b>`;
  }

  function whatIfHTML(t) {
    const rows = t.what_if || [];
    if (!rows.length) return "";
    const cur = h.state().result?.land;
    return `<div class="chat-whatif"><b>Calculado con el modelo</b> <span class="muted small">(sobre las variables que tenía al preguntar)</span>
      <table class="grid"><thead><tr><th>Escenario</th><th>Lote hoy (VP)</th><th>Valor lote</th><th>Unid.</th><th></th></tr></thead><tbody>
      ${rows.map((w, i) => `<tr><td>${h.esc(w.label)}<br><small>${Object.entries(w.changes || {}).map(([k, v]) => changeText(k, v)).join(" · ")}</small></td>
        ${w.error ? `<td colspan="3" class="warn">${h.esc(w.error)}</td>` :
        `<td>${h.mill(w.result.pv_today)}<br><small>${h.fmt(w.result.pv_per_gross_m2)}/m²</small></td>
         <td>${h.mill(w.result.land_value)}</td><td>${h.fmt(w.result.units)}</td>`}
        <td>${w.error ? "" : `<button type="button" class="small" data-apply="${t.id}:${i}" title="Pasar estos valores a las variables">Aplicar</button>`}</td></tr>`).join("")}
      </tbody></table>${cur ? `<small class="muted">Ahora en pantalla: lote hoy ${h.mill(cur.pv_today)}.</small>` : ""}</div>`;
  }

  function visualsHTML(t) {
    const vs = t.visuals || [];
    if (!vs.length) return "";
    return `<div class="chat-vis"><b>Dibujos en el mapa</b>${vs.map((v) => {
      const id = `${t.id}:${v.id}`;
      if (v.error) {
        return `<div class="chat-vrow err"><span>⚠️ ${h.esc(v.title)}: no se pudo dibujar</span>
          <div class="small muted">${h.esc(v.error)}</div></div>`;
      }
      const m = v.area_m2 ? `${h.fmt(v.area_m2)} m²` : v.length_m ? `${h.fmt(v.length_m)} m` : "";
      return `<div class="chat-vrow"><label><input type="checkbox" data-vis="${id}" ${C.visible.has(id) ? "checked" : ""}>
        <span class="sw" style="background:${h.esc(v.style.color)}"></span>${h.esc(v.title)}</label>
        <span class="small">${m}</span><button type="button" class="small" data-zoom="${id}" title="Acercar">🔍</button>
        ${v.note ? `<div class="small muted">${h.esc(v.note)}</div>` : ""}</div>`;
    }).join("")}<small class="muted">Medidas calculadas por el sistema sobre las capas del proyecto. Son ilustrativas: no son diseño ni linderos legales.</small></div>`;
  }

  function reasoningHTML(a) {
    const ev = a.evidence || [];
    const block = (title, arr) => (arr?.length ? `<p><b>${title}</b></p><ul>${arr.map((x) => `<li>${h.esc(x)}</li>`).join("")}</ul>` : "");
    return `<details class="chat-why"><summary>Cómo lo razoné</summary>
      ${a.reasoning?.length ? `<ol>${a.reasoning.map((s) => `<li>${h.esc(s)}</li>`).join("")}</ol>` : ""}
      ${ev.length ? `<p><b>De dónde sale</b></p><table class="grid"><tbody>${ev.map((e) =>
        `<tr><td>${h.esc(e.claim)}</td><td><small>${h.esc(e.source)}</small></td><td><span class="tag">${h.esc(STATUS[e.status] || e.status)}</span></td></tr>`).join("")}</tbody></table>` : ""}
      ${block("Supuestos", a.assumptions)}${block("Por verificar", a.unverified)}
    </details>`;
  }

  function turnHTML(t) {
    const q = `<div class="msg me">${h.esc(t.question)}</div>`;
    if (t.status === "pending") {
      return q + `<div class="msg ai pending">⏳ ${h.esc(t.note || "Esperando respuesta…")}</div>`;
    }
    if (t.status === "error") return q + `<div class="msg ai err">⚠️ ${h.esc(t.error)}</div>`;
    const a = t.answer || {};
    const [cl, cc] = CONF[a.confidence] || CONF.media;
    const meta = [t.model, t.duration_s ? `${h.fmt(t.duration_s, 0)} s` : null].filter(Boolean).join(" · ");
    return q + `<div class="msg ai">
      <div class="md">${md(a.answer)}</div>
      ${(a.charts || []).map(chartSVG).join("")}
      ${visualsHTML(t)}${whatIfHTML(t)}${reasoningHTML(a)}
      <div class="chat-foot"><span class="conf ${cc}">${cl}</span> <span class="muted small">${h.esc(meta)}</span></div>
      ${a.follow_ups?.length ? `<div class="chat-fu">${a.follow_ups.map((f) => `<button type="button" class="chip" data-ask="${h.esc(f)}">${h.esc(f)}</button>`).join("")}</div>` : ""}
    </div>`;
  }

  function render(scroll = true) {
    log.innerHTML = C.turns.length ? C.turns.map(turnHTML).join("") :
      `<div class="muted chat-empty"><p>Pregúnteme sobre este proyecto: el informe, los planos, las áreas del mapa y las variables que tiene en pantalla.</p>
       <p>Puedo dibujar en el mapa (zonas, retiros, huellas de torres, lotes) y probar escenarios con el modelo.</p>
       <div class="chat-fu">${["¿Qué tan buena es esta oportunidad y por qué?",
         "Dibuja el área libre con pendiente menor a 30 % y dime cuánto mide.",
         "¿Qué variable mueve más el valor del lote? Pruébala con 3 valores.",
         "¿Qué debo verificar antes de negociar?"].map((f) => `<button type="button" class="chip" data-ask="${h.esc(f)}">${h.esc(f)}</button>`).join("")}</div></div>`;
    if (C.busy) log.insertAdjacentHTML("beforeend", `<div class="msg me">${h.esc(C.busy)}</div><div class="msg ai pending">🤔 Pensando… <span id="chat-tick">0</span> s</div>`);
    if (scroll) log.scrollTop = log.scrollHeight;
    drawMap();
  }

  // ---------------------------------------------------------------- data
  async function load(slug) {
    C.slug = slug;
    C.visible.clear();
    clearInterval(C.poll);
    try {
      C.turns = (await h.api(`/dossiers/${encodeURIComponent(slug)}/chat`)).turns;
    } catch (err) { C.turns = []; log.innerHTML = `<p class="warn">${h.esc(err.message)}</p>`; return; }
    const last = [...C.turns].reverse().find((t) => t.status === "done");
    for (const v of last?.visuals || []) if (!v.error) C.visible.add(`${last.id}:${v.id}`);
    render();
    watchPending();
  }

  function watchPending() {
    clearInterval(C.poll);
    if (!C.turns.some((t) => t.status === "pending")) return;
    C.poll = setInterval(async () => {
      const slug = C.slug;
      const turns = (await h.api(`/dossiers/${encodeURIComponent(slug)}/chat`)).turns;
      if (slug !== C.slug) return;
      const was = C.turns.filter((t) => t.status === "pending").length;
      C.turns = turns;
      if (turns.filter((t) => t.status === "pending").length !== was) {
        const t = turns.findLast?.((x) => x.status === "done");
        for (const v of t?.visuals || []) if (!v.error) C.visible.add(`${t.id}:${v.id}`);
        render(); watchPending();
      }
    }, 8000);
  }

  async function send(question) {
    question = question.trim();
    if (!question || C.busy || !C.slug) return;
    const S = h.state();
    C.busy = question;
    h.$("chat-q").value = "";
    h.$("chat-send").disabled = true;
    render();
    const t0 = Date.now();
    const tick = setInterval(() => { const e = h.$("chat-tick"); if (e) e.textContent = Math.round((Date.now() - t0) / 1000); }, 1000);
    try {
      const t = await h.jpost(`/dossiers/${encodeURIComponent(C.slug)}/chat`,
        { question, inputs: S.inputs, land_key: S.land?.key });
      C.turns.push(t);
      C.visible.clear();
      for (const v of t.visuals || []) if (!v.error) C.visible.add(`${t.id}:${v.id}`);
      if (t.visuals?.some((v) => !v.error)) zoomTo(t.visuals.find((v) => !v.error));
    } catch (err) {
      C.turns.push({ id: `e${Date.now()}`, question, status: "error", error: err.message });
    } finally {
      clearInterval(tick);
      C.busy = false;
      h.$("chat-send").disabled = false;
      render();
      watchPending();
    }
  }

  async function status() {
    try {
      const s = await h.api("/chat/status");
      C.status = s;
      h.$("chat-prov").textContent = s.provider === "claude_cli"
        ? (s.available ? "Responde Claude en este equipo (su suscripción, sin costo extra)" : "Claude Code no encontrado")
        : s.provider === "inbox" ? "Modo asistido: las preguntas quedan en inbox/ para Claude Code"
        : "Chat apagado";
    } catch { h.$("chat-prov").textContent = ""; }
  }

  // ---------------------------------------------------------------- events
  h.$("chat-form").addEventListener("submit", (e) => { e.preventDefault(); send(h.$("chat-q").value); });
  h.$("chat-q").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(h.$("chat-q").value); }
  });
  h.$("chat-new").addEventListener("click", async () => {
    if (!C.slug || !C.turns.length || !confirm("¿Empezar una conversación nueva? La actual queda archivada.")) return;
    await h.api(`/dossiers/${encodeURIComponent(C.slug)}/chat`, { method: "DELETE" });
    await load(C.slug);
  });
  log.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.ask) send(b.dataset.ask);
    if (b.dataset.zoom) zoomTo(visualById(b.dataset.zoom));
    if (b.dataset.apply) {
      const [tid, i] = b.dataset.apply.split(":");
      const w = C.turns.find((t) => t.id === tid)?.what_if?.[Number(i)];
      if (w) h.applyInputs(w.changes);
    }
  });
  log.addEventListener("change", (e) => {
    const id = e.target.dataset.vis;
    if (!id) return;
    if (e.target.checked) C.visible.add(id); else C.visible.delete(id);
    drawMap();
  });
  status();

  return { load, mapReady };
}
