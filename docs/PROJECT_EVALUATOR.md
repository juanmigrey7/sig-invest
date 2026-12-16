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
