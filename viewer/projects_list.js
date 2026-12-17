// Main map sidebar: list of project dossiers with a link to the evaluator page.

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

async function loadProjects() {
  const ul = document.getElementById("project-list");
  try {
    const r = await fetch("/dossiers");
    if (!r.ok) throw new Error(r.status);
    const list = await r.json();
    ul.innerHTML = list.map((d) => `<li><a href="proyecto.html?p=${encodeURIComponent(d.slug)}">
      ${esc(d.name)}</a> <span class="muted">${d.files} documentos · ${d.plans} planos</span></li>`).join("")
      || '<li class="muted">Todavía no hay proyectos.</li>';
  } catch (err) {
    ul.innerHTML = `<li class="muted">No se pudo cargar la lista (${esc(err.message)}).</li>`;
  }
}

loadProjects();
