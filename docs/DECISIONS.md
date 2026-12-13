# DECISIONS log

| Date | Decision | Reason | By |
|---|---|---|---|
| 2026-12-09 | Collectors run on the owner's laptop, not in the cloud | Municipal SIG, Corpocaldas and La Patria unreachable from outside Colombia during research | Claude (technical) |
| 2026-12-09 | Never request owner/ID fields from municipal parcel layers; redact party names in auction notices at parse time | Ley 1581/2012 minimisation | Claude (technical) |
| 2026-12-09 | Zoning stored with versions (`valid_from/valid_to/legal_act`) | POT exceptional adjustment under DL 1422/2026 in progress | Claude (technical) |
| 2026-12-09 | Auction primary source = La Patria Sunday edictos; geolocation by address + matrícula | Mandatory publication channel; cadastral code rare in urban notices | Claude (technical); automation level pending owner |
| 2026-12-09 | Listing order: Fincaraíz HTML → email alerts → Properati dump; no automation for Ciencuadras/ML/Facebook | Viability and ToS (R3) | Claude (technical) |
| 2026-12-09 | Coordenada Urbana connector = Excel/CSV file-drop | No public API (R4) | Claude (technical) |
| 2026-12-09 | Micromarkets = H3 res 8 with barrio/comuna fallback; earthquake (2026-08-10) as structural break | Data density + market shock (R4) | Claude (technical) |
| 2026-12-09 | La Patria edictos: weekly automatic read, low rate, party names/IDs not stored | Owner choice on decision card | Owner |
| 2026-12-09 | Auction parties: store plaintiff only when it is a company (e.g. bank, useful signal); never store natural persons' names or ID numbers | Owner left it to Claude ("what you consider necessary"); Ley 1581 minimisation | Claude |
| 2026-12-09 | Email alerts will use the owner's Gmail via connector, enabled only after scoring works | Owner instruction | Owner |
| 2026-12-11 | Validation case: owner's father's lot in Alto del Perro (Speletia), Manizales. Phase 1 must show its parcel + zoning; Phase 4 must produce a full "lot report" (zoning, risk, residual value, comparables, catalysts) with verdict and suggestions | Owner instruction | Owner |
| 2026-12-11 | GeoPandas/Shapely/pyproj deferred to Phase 1 dependencies | Not needed for Phase 0; keeps install light | Claude |
| 2026-12-11 | Dev machine is a Lenovo (owner), not the Acer assumed in CLAUDE.md §3.2; RAM limits to be re-set after audit | Owner statement | Owner |
| 2026-12-12 | Hardware baseline is the owner's **Lenovo 82HU (Ryzen 7 5700U, 15.3 GB RAM)**, not the 8 GB Acer of CLAUDE.md §3.2. PostgreSQL shared_buffers 960 MB; keep the app + DB under ~1.5 GB resident | Audit of the real machine (docs/STATUS.md) | Claude (technical) |
| 2026-12-12 | All HTTP collectors use the OS trust store (`truststore`); uv uses `--system-certs` | Avast Web Shield re-signs HTTPS; certifi rejects it. Disabling the antivirus was ruled out | Claude (technical) |
| 2026-12-12 | Municipal ArcGIS host is `sig.manizales.gov.co` (the `sigmzl.` host in the research reports returns 404) | Live probe from Colombia | Claude (technical) |
| 2026-12-12 | Phase 1 started on the owner's "vamos avanzando en todo lo que necesitamos" | Owner instruction in the project thread | Owner |
| 2026-12-12 | U-28/U-29/U-30 are the same 313 polygons on the server: ingest layer 190 once (área de actividad + tratamiento + ámbito + subámbito); 192/194 catalogued only | Avoid triple storage; same attributes | Claude (technical) |
| 2026-12-12 | Urban landslide hazard/risk (U-4, U-5) and rural R-11 are raster layers: not ingested, marked UNVERIFIED; candidate route is ArcGIS /identify per parcel | No vector geometry on the server | Claude (technical) |
| 2026-12-12 | Parcel attributes come from the MASORA table without owner fields (layer 6), joined to `LIMITE PREDIAL` by `id_ph2`; matrícula is not published per parcel, so it is attached as a manual alias (`python -m core.pipeline alias`) | Ley 1581 minimisation; matrícula unavailable in open layers | Claude (technical) |
| 2026-12-12 | Map tiles are served by PostGIS (`ST_AsMVT`) from FastAPI; viewer uses MapLibre + deck.gl MVTLayer; basemap OpenFreeMap online for now | Zero cost, no tile server to install, low RAM | Claude (technical) |
| 2026-12-12 | Vector tiles use a stored, generated EPSG:3857 column (migration 0004); layers with > 5,000 features are only tiled from zoom 12 | On-the-fly reprojection took 7-16 s per tile for rural landslide layers | Claude (technical) |
| 2026-12-12 | Line overlays (road plan) are reported as nearest segment distance per class, not area | Lines have no area; avoids 15 duplicate rows per parcel | Claude (technical) |
| 2026-12-12 | Phase 1 viewer kept as baseline: local annotated tag `v0.1.0-phase1-baseline`; later features build on top without changing the existing data panel | Owner: "Me gusta esto primero que veo, quisiera que lo guardaras como base de partida" | Owner |
| 2026-12-12 | Semáforo bands for Manizales: restricted share < 20 % verde, 20–50 % amarillo, ≥ 50 % rojo; non-mitigable risk forces rojo. Editable in `interpretation.yaml` | Simple, explainable first cut; owner can tune | Claude (technical, owner may change) |
| 2026-12-13 | Landslide rasters U-4/U-5 are sampled on demand per parcel (≤ 20 grid points, ArcGIS /identify) and cached in `sig.raster_sample`; pixel value → class mapping (1–2 bajo, 3 medio, 4–5 alto) is **UNVERIFIED**, inferred from the order of the server legend | Raster has no vector form; sampling only when asked keeps server load low | Claude (technical) |
| 2026-12-13 | Push to GitHub approved by the owner ("Aprobado todo lo que consideres…"), plain push only, never force | Owner reply to the push question | Owner |
| 2026-12-13 | Auctions: dedup key = radicado + first matrícula (fallbacks: municipality + matrícula/address; else the notice itself). Lifecycle new → updated (date or price changed) → closed (auction date passed). Each notice adds price observations (appraisal, base) | Same property is re-announced when an auction is declared void | Claude (technical) |
| 2026-12-13 | Base value is never inferred from the process type; when only the % is printed, value = % × appraisal and is stored as `estimated` | CLAUDE.md §3.4 observed vs estimated | Claude (technical) |
| 2026-12-13 | Stored auction text is redacted with a vocabulary rule (runs of ≥ 2 capitalised words absent from a common-word list built from the notices) on top of label rules; may over-redact place names, never stores person names on purpose | Ley 1581 minimisation; extraction runs on the unredacted text in memory | Claude (technical) |
| 2026-12-13 | Vehicles and other movable goods in auction notices are counted but not stored as properties | Out of scope (real estate) | Claude (technical) |
| 2026-12-13 | Municipalities other than Manizales are placed at the DANE municipal seat point with confidence 0.2 and flagged for review | No free parcel data loaded for them yet | Claude (technical) |
