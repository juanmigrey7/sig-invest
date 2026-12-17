# Project evaluator and lot dossiers

Open the map (`http://127.0.0.1:8000/`) and click **Abrir el evaluador** in the "Proyectos" box, or go to `/proyecto.html?p=<slug>`.

## Dossier = one folder per lot

```
data/dossiers/<slug>/          (gitignored: documents are private)
  dossier.yaml                 name, market, summary, linked map areas (site ids), main report,
                               land options, facts, open questions, default inputs, saved scenarios
  docs/                        files uploaded from the page
  <anything>                   files copied by hand are listed too (e.g. planos/, informe/)
  _derived/<file>/             outputs computed from a plan: drawing.dxf, summary.json,
                               boundaries.geojson, slope_classes.geojson, contours_5m.geojson
```

## How a new lot gets evaluated

1. **＋ Nuevo proyecto** (or create the folder by hand).
2. Upload or copy the documents (DWG/DXF, PDF, KML, photos, a Markdown report).
3. Give the dossier a boundary: link an area already analysed on the map, or create one from a
   closed shape of a processed plan or from a KML. The standard area analysis (zoning,
   restrictions, free land) runs on it.
4. **Procesar plano** on the DWG: converted with LibreDWG, CRS detected, slopes measured inside
   the lot and its free land. The resulting usable/steep shares feed the land option.
5. Move the variables; save scenarios by name.

## Model (core/dossier/model.py)

useful = free × usable share × (1 − cesion); built = useful × IC (or occupancy × floors);
sellable = built × ratio; sales = sellable × price; land = sales − direct cost × (1 + steep
premium × steep share) − site works − indirect − finance − developer profit, capped at
alpha × sales; present value = land / (1 + rate)^years. All outputs are estimates.

API: `GET/POST /dossiers`, `GET/PATCH /dossiers/{slug}`, `POST /dossiers/{slug}/files?filename=`,
`GET /dossiers/{slug}/files/{path}`, `POST /dossiers/{slug}/plans/{path}`,
`GET /dossiers/{slug}/plans/{path}/boundary/{i}`, `POST /dossiers/{slug}/evaluate`,
`POST|DELETE /dossiers/{slug}/scenarios[/{name}]`.

## Chat IA (core/chat, core/api/chat.py, viewer/chat.js)

The first tab of the side panel. Ask anything about the open project; the answer uses the
dossier, the linked map areas, the plans, the report and **the variables on screen**.

* **Who answers**: the owner's own Claude Code on this computer (`claude -p`), with his Claude
  subscription. No paid API: API-key variables are removed before it starts, and it runs with
  no tools in an empty folder. If `claude` is not found, the question is written to
  `inbox/chat_<project>_<id>.json` (assisted mode): open Claude Code in the project folder and
  say "procesa las tareas de inbox"; the page shows the answer by itself.
  Settings (`.env`): `SIG_CHAT_PROVIDER` (auto | claude_cli | inbox | off),
  `SIG_CHAT_CLAUDE_BIN` (path to `claude.exe` if not on PATH), `SIG_CHAT_MODEL`,
  `SIG_CHAT_TIMEOUT_S`. `GET /chat/status` says which one is active.
* **Reasoning**: every answer has "Cómo lo razoné" (steps, evidence with its status,
  assumptions, items to verify) and a confidence level.
* **Drawings**: the model sends recipes, the server computes them (`core/chat/visuals.py`):
  layer refs `lot`, `free`, `restricted` (first map area; `area2.lot`… for others) and
  `plan:<plan file>:slope_classes|contours_5m|boundaries`, filtered with `where`; operations
  buffer (negative = setback), union, intersection, difference, grid (`angle_deg: "auto"`
  follows the lot), largest, min_area, centroid, rect, circle, point, line, polygon. Areas are
  measured in the market's metric CRS. A recipe that fails is shown with its error.
* **What-ifs**: run by the real model on the inputs on screen; "Aplicar" copies them to the
  variables (not saved until you save a scenario).
* **Charts**: simple bar/line charts drawn in the answer.
* The conversation is stored in `data/dossiers/<slug>/_chat/conversation.json`; "Nueva
  conversación" archives it next to it. The chat never changes the dossier.

API: `GET /chat/status`, `GET|POST|DELETE /dossiers/{slug}/chat`.
