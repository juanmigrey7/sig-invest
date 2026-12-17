# STATUS

**2026-12-11 — Phase 0 in progress (architecture approved by owner).**

Done (verified in a Linux sandbox with PostgreSQL 16.16 + PostGIS 3.4.2):
- Repo layout per CLAUDE.md §8; `pyproject.toml`, ruff, pytest, pre-commit, `.env.example`, `.gitignore`.
- Plugin registry with entry-point discovery; adapter interfaces (Protocols); `co_manizales` and `ae_dubai` (stub) adapters.
- Alembic: `0001` PostGIS + pgcrypto + schema `sig` + append-only `audit_log` (trigger-enforced); `0002` ensures EPSG:9377.
- FastAPI `/health` (reports PostGIS version) and `/registry`.
- `scripts/check.py`: ruff check + format check + pytest → **13 passed** (incl. 3 PostGIS integration tests).
- Sandbox memory at idle: PostgreSQL ≈ 107 MB, API ≈ 82 MB.
- Windows scripts: `scripts/windows/audit.ps1` (read-only), `install.ps1` (winget), `scripts/sql/create_db.sql`, `postgresql.lowram.conf`.

**2026-12-12 — Phase 0 verified on the owner's dev machine (Windows, native, no Docker/WSL).**

Machine (`scripts/windows/audit.ps1`, host `DESKTOP-TB3OOOI`):
- LENOVO 82HU, Windows 11 Home Single Language build 26300 (64-bit).
- AMD Ryzen 7 5700U (8 cores / 16 threads), **15.3 GB RAM** (4.4 GB free at audit time), AMD Radeon integrated GPU.
- Disk C: 455 GB free of 953 GB.
- Resident background load: NordVPN (~770 MB incl. service), Chrome/Edge WebView, Claude app.
- CLAUDE.md §3.2 still describes an 8 GB Acer; RAM budget there is now conservative for this machine.

Installed:
- winget (`--source winget`; the msstore source fails TLS on this machine): uv 0.13.15, Python 3.12.10 (user scope), Git 2.56.1.windows.2.
- PostgreSQL 16.16 (EDB, service `postgresql-x64-16`, port 5432) and PostGIS **3.7.0** (OSGeo bundle `postgis-bundle-pg16x64-setup-3.7.0-2.exe`).
  Both installed by the owner by hand: elevation (UAC) requested from the assistant's process is auto-cancelled on this machine.
- Superuser and `sig` role passwords are random and stored only in the local `.env` (gitignored).

Database:
- Low-RAM settings applied with `ALTER SYSTEM` (from `scripts/sql/postgresql.lowram.conf`, scaled to 15.3 GB):
  shared_buffers 960MB, work_mem 16MB, maintenance_work_mem 128MB, effective_cache_size 3GB, max_connections 20,
  max_parallel_workers_per_gather 1, max_worker_processes 4, max_wal_size 512MB, wal_buffers 8MB.
  Reloadable ones are live; **shared_buffers, max_connections, max_worker_processes, wal_buffers wait for a service restart** (needs admin, or a PC reboot).
- `scripts/sql/create_db.sql` applied (role `sig`, db `sig_invest`, postgis + pgcrypto); `alembic upgrade head` OK.

Checks:
- `scripts/check.py` with `SIG_TEST_DATABASE_URL` set: ruff OK, **13 passed, 0 skipped**.
- Fixed on Windows: `SIG_ACTIVE_MARKETS=co_manizales` from `.env.example` crashed `Settings()` (list fields were JSON-decoded); now comma-separated.
- `GET /health` → `{"version":"0.1.0","markets":["co_manizales"],"database":{"ok":true,"postgis":"3.7 USE_GEOS=1 USE_PROJ=1 USE_STATS=1"}}`.
- Idle RAM (working set): API (uvicorn) ≈ 95 MB; PostgreSQL 8 processes ≈ 125 MB (before restart).
- After the owner rebooted (2026-12-12): all low-RAM settings live (shared_buffers 960MB, max_connections 20,
  max_worker_processes 4, wal_buffers 8MB); PostgreSQL idle ≈ 137 MB working set (7 processes).

Network findings (probe from Colombia, 2026-12-12, responses kept under `data/probe/`, gitignored):
- **Avast Web Shield intercepts TLS** (issuer "Avast Web/Mail Shield Root"). Tools using their own CA bundle (uv, httpx/certifi) fail with `CERTIFICATE_VERIFY_FAILED`;
  uv works with `--system-certs`. Collectors will need the OS trust store (e.g. `truststore`) — to do in Phase 1.
- `sigmzl.manizales.gov.co/wadmzl/...` → **HTTP 404** for every path tested (layers, query, folder listing).
- `sig.manizales.gov.co/wadmzl/...` (same paths) → works:
  - `2020_consulta_POT_urbano_web_v10_2/MapServer/layers?f=pjson` → 200, 2.6 MB (ArcGIS Server 11.4).
  - `.../MapServer/192/query?...&f=json` → 200, 3.3 KB (fields incl. TRATAMIENT, NORMATIVA, NOR_USO_SU).
  - `2020_consulta_POT_rural_web_v10_2/MapServer/35/query?...&outSR=4326&f=geojson` → 200, 256 KB, MultiPolygon in EPSG:4326.
- `https://www.lapatria.com/robots.txt` → 200, 2.1 KB.

Pending
- Switch POT sources to host `sig.manizales.gov.co` (docs/SOURCES.md updated; ARCHITECTURE F1 still says sigmzl).
- GitHub private repo `juanmigrey7/sig-invest`: owner to create it (cannot be created from the assistant's environment) and connect it.
- Validation case: father's lot in Alto del Perro (Speletia); needs matrícula or cadastral code.
- Remaining municipal SIG URLs from `/research/VERIFICAR_URLS_POT.md` (3 POT endpoints above now verified from Colombia).

**2026-12-12 — Phase 1 (POT + cadastre + geo API + viewer) delivered on the owner's machine.**

- Harvester `core/harvest/arcgis.py` (≥1 s between requests, cache, retries, stop on 403/429).
- Canonical schemas v1 (Pydantic + ORM + migration `0003`); migration `0004` adds stored EPSG:3857 geometry for tiles.
- Ingested: 23 POT layers, ≈121,000 polygons/lines (`docs/SOURCES.md` has per-layer counts); 82,860 urban parcels with non-personal MASORA attributes. Overlay run ≈20 min, parcel run ≈25 min (server-bound).
- Review queue: 11 unknown vocabulary terms (risk levels, road codes), now mapped in `vocab.yaml`; road codes UNVERIFIED.
- API: `/layers`, `/parcels/{npn|cadastral code|ficha|matrícula}`, `/geojson/{layer}?bbox=`, `/tiles/{layer}/{z}/{x}/{y}.pbf`. Viewer at `http://localhost:8000/`.
- Validation lot (NPN 170010101000004300001000000000, matrícula 100-202536 added as manual alias): area 13,003 m² (map) / 13,474 m² (cadastral record); **AN 8 · Desarrollo · AA Usos mixtos (100 %)**; ATG 324 (4,406 m², 33.9 %); hydraulic protection zone (4,701 m², 36.1 %); flood geologic setback (4,790 m², 36.8 %). Integration test `tests/integration/test_parcel_lookup.py` with fixture `tests/fixtures/validation_parcel.json` (public ids + POT geometry only).
- Tile timings (local): zoning z14 0.03 s; parcels z16 0.2 s, z14 0.5 s; heavy rural landslide layers (53,154 tiny polygons each) only served from z12 (z13 0.8 s, z14 0.1 s).
- Memory: API ≈ 86 MB working set; PostgreSQL main backend ≈ 0.8 GB working set (mostly the 960 MB shared buffer); 5.2 GB free of 15.3 GB with everything running. DB `zoning_rule` ≈ 190 MB.
- `scripts/check.py`: ruff + format + **47 tests passed**.

Known gaps / next: urban landslide rasters (U-4/U-5) not queryable yet; road-plan legend; frontage estimate from road centrelines is unreliable (±50 m) and is not shown in the UI; basemap is online OpenFreeMap (self-hosted PMTiles later); lot-combination analysis for the validation lot pending owner's neighbour parcel id.

**2026-12-12 — Baseline.** The Phase 1 viewer (map, layer toggles, parcel panel with restriction union/free area) was approved by the owner as the starting point. Tagged locally as `v0.1.0-phase1-baseline` (not pushed).

**2026-12-12 — Interpretation feature (on top of the baseline).** Rule-based "Interpretación" tab (semáforo, a favor / en contra, qué falta verificar, siguientes análisis, glosario) and a "¿Cómo leer el mapa?" legend, both driven by adapter YAML (`adapters/co_manizales/interpretation.yaml`, `legend.yaml`). Validation lot → **rojo** (62 % restricted ≥ 50 % band), confidence *baja* (landslide rasters not crossed; map vs. record area differ 3.5 %). Risk/road layers re-ingested from cache to apply the filled vocabulary. Tests: engine unit tests + fixture test.

**2026-12-13 — Landslide sampling + Phase 2 (judicial auctions) first cut.**

- U-4/U-5 landslide rasters: on-demand per-parcel sampling (`/parcels/{code}/raster-samples`), shown in the viewer and used by the interpretation (legend mapping UNVERIFIED).
- La Patria auctions: 13 Sunday issues (2026-09-20 … 12-13) → 80 notices (73 real estate, 7 vehicles) → 64 distinct properties (9 re-announced). 52 already past, 12 open.
- Extraction accuracy on 10 held-out notices: 117/121 fields (96.7 %); 20 notices routed to review + `inbox/auctions/`.
- Location: Manizales 35 properties — 18 at parcel/block level (cadastral code or address), 17 city-level; 29 in other Caldas municipalities at the municipal seat.
- API `GET /auctions` (GeoJSON, price band + date filters); viewer "Remates judiciales" panel with band highlight (default COP 300–350 M), date filter, mandatory verification warning and link to the original notice.
- Shortlist: `python -m core.auctions.cli shortlist --market co_manizales` → `data/reports/auction_shortlist_YYYYMMDD.{csv,md}` (gitignored). Today: 1 open auction in band.
- Weekly run: `python -m core.auctions.cli ingest --market co_manizales --days 14` (scheduler not yet wired).
- Checks: `scripts/check.py` green (91 tests).
- Known gaps: matrícula → parcel only works for manual aliases (registry numbers are not public per parcel); multi-property notices keep the first appraisal and are flagged; entity names are sometimes truncated (never persons).

**2026-12-13 (later) — Phase 2 leftovers done; Phase 3 started with manual listings.**

- Weekly auction run scheduled (Windows Task Scheduler, current user, Monday 06:00): `scripts/windows/weekly_auctions.ps1`; install/uninstall scripts next to it. Manual test run OK (12 notices, 0 errors); log in `data/logs/`.
- Landslide samples for lot 100-202536 (19 points, ~25 m): hazard 68 % medio / 32 % bajo; risk 32 % bajo / 37 % medio / 32 % alto. Class mapping UNVERIFIED.
- Multi-asset notices: 2 found; per-asset appraisals stored, sum used as appraisal (one sums $332 M, in band, already past).
- Fincaraíz: robots.txt allows listing paths, terms forbid scraping/bots → automated connector not built; owner decision pending (options in SOURCES.md).
- Listings: migration 0007 (`listing_detail`), `core/listings` (store, price history and drops, cross-source match, parser-break check), manual CSV source, `GET /listings`, viewer layer "Anuncios (precio pedido)" with type and price filters, price per m², price history and possible duplicates. No real listings loaded yet.
- Stubs: e-mail alerts (needs a dedicated mailbox) and Properati historical dataset (needs Kaggle/BigQuery access).

**2026-12-14 — "Explorar zonas" (zone scoring, step 1).**

- `core/zones`: hexagon grid (`ST_HexagonGrid`, 150 m edge, EPSG:9377) over the urban perimeter; ten generic indicator kinds (area-weighted category score, numeric mean and growth of a layer attribute, share covered by layers, counts and distance to features, vacant/underused parcel share and count, auctions/listings inside, raster class at a point); percentile scores; five pillars; four profiles; audit log on change.
- `adapters/co_manizales/zones.yaml`: 19 indicators (4 informative); six new context layers in `layers.yaml` (two of them on ArcGIS FeatureServer; harvester now supports it).
- Migration `0009` (`zone_run`, `zone_cell`). CLI: `python -m core.zones.cli build --market co_manizales [--skip-rasters]`.
- API: `GET /zones/config`, `GET /zones`, `GET /zones/{cell}`. Viewer: "Explorar zonas" panel (profile, five weight sliders, minimum confidence and safety, vacant-lot filter, basic/advanced card, Top 10), open directly with `/?zonas=1`.
- Sandbox checks: ruff + 112 tests green (synthetic town fixture), viewer rendered with Playwright on the synthetic run.
- Pending on the owner's machine: ingest the six context layers (fields to verify against each layer's `?f=json`), list `destino_economico` values for the vacant rule, first real run (raster sampling ~1 request per cell).

**2026-12-13 (night) — Area analysis ("Analizar un área"): any lot drawn on the map or imported from Google Earth.**

What the owner asked: "señalar y trazar un predio desde una integración como la de Google Earth, y que nos dé un análisis bien completo". The manual playbook used for the Speletia lot (`lotes/METODO_ANALISIS_LOTE.md` in the project files) is now automatic for any polygon.

- Input: draw on the map (click each corner over the 2021 municipal orthophoto, toggle in "Capas"), import a **KML/KMZ from Google Earth** (Pro or web; polygons and closed paths) or GeoJSON, or assemble cadastral parcels ("Sumar al englobe" / "Análisis completo de este predio").
- Migration 0008: `sig.site`, `sig.site_analysis` (full report stored, every creation/analysis audited).
- `core/site`: inputs (KML/KMZ/GeoJSON parsing, DTD refused), store, analysis, valuation. API `/sites` (parse, create, list, analyze, analysis, kml, assist, archive).
- Report: parcels touched (englobe table, free m² per parcel), non-private share (roads), zoning, restriction union, free area and **aprovechable** (free ∩ private), slope + landslide hazard/risk sampled for the whole area **and for the free part**, live context (cadastral land-value zone, value capture, public works and curaduría activity within 1 km, equipment, water/sewer within 80 m, cable), nearby listings/auctions with "is this very lot advertised?" check, residual land value (3 scenarios, IC × cost sensitivity, present value if contributed as "aporte"), rule-based verdict and suggestions.
- Outputs: sidebar report, printable page `informe.html?area=<id>` (PDF via the browser), **KML export** (area, free part, restrictions) to open in Google Earth.
- "Sugerencias de Claude": assisted mode, writes `inbox/site_<id>.json`; the owner asks Claude Code to process the inbox; the answer is read from `inbox/done/` (no API cost).
- Slope layer D-2B (POT layer 230) added as a sampled raster; its class attribute name is UNVERIFIED (matched as any `*.Clase`).
- Verified in a Linux sandbox (PostGIS 3.4): 114 tests pass; the validation lot drawn as a polygon reproduces the manual numbers (8,088 m² restricted, 4,915 m² free) and the residual model gives 544 k COP/m² gross base / 290 k PV, as in the manual model. Viewer exercised with Playwright (KML import, hand drawing, report, printable page); no JS errors.
- Not yet verified on the Lenovo: live queries (slope attribute, context service paths) against the municipal server, which is unreachable from the sandbox.

**2026-12-14 — Rama Judicial auction source + data roadmap.**

- New auction source `rama_judicial` (`adapters/co_manizales/auctions/rama_judicial.py`): Publicaciones Procesales list (Caldas, Remates) → detail → PDFs → text (`core/extract/pdf.py`, `pypdf`) → existing rule extractor + redaction. OECM rolling index handled (rows + OneDrive notice links). `PoliteFetcher.get_bytes` added for binary files.
- CLI: `python -m core.auctions.cli ingest --market co_manizales --days 14 --source rama_judicial`; unreadable files listed in `inbox/auctions/unreadable_rj_pubproc_<date>.json`. Weekly Windows task script now runs both sources.
- Tests: 7 new (mocked portal end-to-end, personal-data check with fictitious names, PDF text/links, bookmarklet row). **Not yet run live**: hosts unreachable from the cloud; first run on the Lenovo pending (needs `uv pip install pypdf` / `uv sync`).
- Listings: "Copiar anuncio a SIG" bookmarklet (`/tools/bookmarklet.html` on the local viewer).
- `docs/DATA_ROADMAP.md`: data to deepen the potential analysis and portal routes.

**2026-12-14 — Rama Judicial first live run + manual OneDrive route.**

- First live run on the owner's laptop. Fixes: Windows-safe inbox file names, `cryptography` for AES PDFs, robots.txt honoured with CRLF on Windows.
- OneDrive notices (OECM) are never downloaded: manual queue with `save_as` names; new source `avisos_manual` reads `data/avisos_manual/*.pdf` (date + radicado from `MMDD-<radicado>.pdf`) and archives them to `procesados/` after storage.
- Not-a-notice filter (`skipped_not_notice`); 19 empty records removed (audited, backed up).

**2026-12-14 — Speletia validation case with the owner's topographic survey (DWG) + independent evaluator.**

- DWG → DXF with LibreDWG 0.15; new market-agnostic `core/site/survey.py` (read TIN/contours/boundaries/labels, 1 m DEM, slope classes, slope polygons, GeoJSON, OBJ for Blender) and `core/site/survey_cli.py` (creates sites for the surveyed boundary and the cadastral parcel, runs the live area analysis, adds a `survey` block to each report).
- Survey lot "El Trébol" 7,760 m² vs cadastral 13,003 m² (overlap ≈ 7,138 m²). Survey lot: 32.6 % restricted (POT), median slope 60 %, free land below 100 % slope 4,826 m², below 50 % only 1,393 m².
- Evaluator (option A, assisted mode): `agents/evaluator/` (GUIDE.md, rubric.yaml, output_schema.json, dossier.py). Dossier → separate Claude session → `inbox/evaluations/done/evaluation_<id>.json`. The first run caught a mis-derived market price in the evidence file (Milán 170 is 6.2–8.1 M/m², not 6.1–6.8); corrected and re-run.
- Interactive page (map with slopes/restrictions/both boundaries, 3D terrain, slope bars, zoning and risk, live context, market evidence, residual simulator, evaluator verdict): built by `scripts/site/export_lot_page.py` into `data/spelettia/page/` and published as a private artifact.
- Blender: `scripts/blender/import_lot.py` loads `terrain.obj` + boundary outlines.
- Tests: `tests/unit/test_survey.py` (synthetic plane slope, gaps, DXF round trip, OBJ, reprojection).
- Pending: owner to confirm the legal boundary; AN 8 ficha indices; developer price list for Milán 170; soil study.

**2026-12-16 — Project evaluator in the viewer (dossiers per lot).**

- New page `viewer/proyecto.html` (linked from the map sidebar, "Proyectos"): map of the lot (linked analysed areas, free/restricted land, slope classes and 5 m contours from the plans, closed shapes of the drawing), ~25 adjustable variables with live results (land value nominal and present, per m², units, sales split, land funnel, comparison with an asking price, sensitivity grid on any two axes), the main report rendered from Markdown with its images, documents tab (upload/drag-drop, process DWG/DXF, create a map area from a plan shape or a KML), data tab (summary, facts with observed/estimated/unverified/owner tags, land options, open questions), saved scenarios.
- Backend: `core/dossier/` (store, model, cad) + `core/api/dossiers.py`. `core/site/survey.read_dxf` accepts flat plans (`require_terrain=False`).
- Spelettia dossier built from the existing analysis (report, method, data, images, DWG). Processing the DWG in the dossier reproduces the survey numbers (free land below 100 % slope 4,863 m², below 50 % 1,400 m²; CRS EPSG:6256 auto-detected) in ~30 s including the DWG → DXF conversion.
- Guadalajara dossier filled from the owner's files (93 documents in `data/dossiers/guadalajara/planos/`, private, outside git): land options from `capas_guadalajara.geojson` (estate 388,795 m², suburban zone 160,431 m², 67 suburban lots 44,116 m²) and the plan's useful-area polyline (104,978 m²). Its planimetry is drawn on a grid with central meridian 70° W although labelled 73° W (found when georeferencing it over Google Earth); added as an extra CRS candidate. The drawing mixes far-away objects, so CRS detection now uses the median vertex and keeps only objects within 4 km of it. Its contour lines (`C-TOPO-*`) carry elevation 0 with the heights only as text labels, so no slopes are measured yet (UNVERIFIED terrain).
- Guadalajara deep analysis (private dossier): the plan's general sheet is drawn 476.67 m east of its own grid labels and the survey sheet is a copy 2,457.85 m west of it; both were calibrated by hand (grid lines vs. labels, matching boundary vertices) and validated with 12 field GPS points and the 3115-coordinated road design. Contour elevations were rebuilt from their text labels. Automating that calibration (read grid labels, find sheet copies) is a pending improvement of `core/dossier/cad.py`.
- Site analysis: rural landslide susceptibility/risk classes BAJA and MEDIA no longer count as restrictions (`restriction_exempt_classes` in the adapter's interpretation config); before, any rural area came out 100 % restricted.
- Tests: `tests/unit/test_dossier.py` (model vs. manual model, floors mode, alpha cap, steep land, sensitivity, store paths/uploads, CRS detection, API round trip). Full suite: 122 passed, 30 skipped, 3 failing only because `pypdf` is missing from the local venv (unrelated, pre-existing).

**2026-12-17 — AI chat in the project evaluator (reasoning + drawings on the map).**

- New "Chat IA" tab (first tab of `viewer/proyecto.html`, `viewer/chat.js`): questions about the open project; answers show the reasoning steps, where each claim comes from (observed / estimated / owner / unverified), assumptions, items to verify, a confidence level, charts, what-if scenarios and drawings on the project map (toggle, zoom, measured area).
- Answers come from the owner's local Claude Code in print mode (`claude -p`, no tools, empty working folder, API-key variables removed, so it uses his Claude subscription and never a paid API). If Claude Code is not found, questions go to `inbox/` (assisted mode) and the page picks up the answer by itself.
- Map drawings are recipes (layer refs + buffer/setback, union/intersection/difference, grid aligned to the lot, largest parts, rectangles, circles, points, lines) computed server-side with Shapely in the market's metric CRS (`core/chat/visuals.py`), so every area on screen is measured. What-ifs run through the real project model (`core/dossier/model.py`) on the inputs on screen; "Aplicar" copies them into the variables.
- Conversation kept per dossier in `data/dossiers/<slug>/_chat/` (gitignored, not listed as a document; "Nueva conversación" archives it). The chat never changes the dossier.
- Tests: `tests/unit/test_chat.py` (recipes and areas, bad recipes, catalog, lenient answer schema, CLI provider strips API keys, auth errors, API round trip with history, inbox mode, status). Full suite 138 passed, 29 skipped (no DB in the sandbox). Page exercised in a headless browser with a fake `claude` executable: ask, thinking state, answer with chart, 2 drawings + 1 reported error, apply a what-if, reload keeps the conversation; no console errors from the page.
- UNVERIFIED on the owner's laptop: that `claude` is on PATH there (else set `SIG_CHAT_CLAUDE_BIN`) and the answer time with a real dossier (expected 20–90 s).
