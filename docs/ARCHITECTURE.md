# ARCHITECTURE — Geospatial Real Estate Opportunity Engine

Status: **DRAFT for owner approval** (2026-12-09). Based on research reports R1–R4 in `/research/` (project files). Every source claim below traces to those reports; anything they marked `UNVERIFIED` stays `UNVERIFIED` here.

---

## 0. Key findings that shaped this design

| # | Finding | Design consequence |
|---|---|---|
| F1 | Manizales POT layers (Acuerdo 0958/2017) are exposed on the municipal ArcGIS Server `sigmzl.manizales.gov.co/wadmzl/rest/services` (JSON/GeoJSON/PBF, pagination, maxRecordCount 1000–2000). | Zoning ingestion = generic ArcGIS REST harvester in core + layer catalogue in the adapter. |
| F2 | The municipal server (and Corpocaldas, La Patria) **time out / are blocked from outside Colombia** (failed from the cloud research tools and from our cloud environment). | **All collectors run on the owner's laptop.** Nothing depends on a cloud host. CI only runs offline tests on fixtures. |
| F3 | Urban POT service uses a **local Transverse Mercator without EPSG** (CM −75.51109472, lat0 5.068153889, FE 1173727.04, FN 1052391.13); rural service is MAGNA-SIRGAS Bogotá (≈ EPSG:3116). | Always request `outSR=4326`. Fallback: register a custom SRID (`990001`) in `spatial_ref_sys` and validate against known control points. |
| F4 | No open, licensed cadastre for Manizales (cadastral manager is MASORA, outside IGAC's public base). Municipal parcel layers exist but **include owner name and ID fields**. | Parcel ingestion uses an explicit `outFields` allow-list; owner fields are never requested. Formal data request (derecho de petición) recommended in parallel. |
| F5 | POT exceptional adjustment (DL 1422/2026, after the 10-Aug-2026 earthquake) is being voted in Dec 2026. Risk maps are also patched by per-parcel resolutions. | Zoning is **versioned** (`valid_from`, `valid_to`, `legal_act`); scores record which zoning version they used. |
| F6 | Auction notices: mandatory Sunday newspaper publication (CGP art. 450). La Patria `/edictos/informacion-legal-{id}` is text HTML with a near-fixed template; 100 % carry *matrícula*, only ~36 % (rural) carry cadastral code; none of the urban Manizales sample did. | Auction geolocation = **address → parcel** via the municipal address layer, *matrícula* as stable key. Regex extractor + assisted inbox fallback. No OCR needed for v1. |
| F7 | Fincaraíz serves server-rendered HTML with JSON-LD, ~1.5k houses for sale in Manizales; Properati/Metrocuadrado block bots but offer saved-search emails; Ciencuadras ToS forbids scraping. | Listing connectors: Fincaraíz HTML (low rate) + **email-alert parser (IMAP)**; Ciencuadras/ML/Facebook manual only. |
| F8 | No current public transaction prices per parcel. Free proxies: DANE IPVN (Manizales AU, new-housing asking index), ICOCED (cost index), IGAC 7y2j-43cv (registry values 2015–2023), Properati historical dump (2020–21, with coordinates). | Valuation built on **own accumulated asking prices**, labelled `asking`; indices only for trend/adjustment. Earthquake treated as structural break. |
| F9 | Coordenada Urbana "Analítika" is a Power BI module of Camacol's paid product; exports are Excel, no public API. | Future `MarketDataSource` = **file-drop ingester** (Excel/CSV), stub + mock fixture now. |
| F10 | SECOP II (Socrata `jbjy-vk9h`, `p6dx-8zbt`), Curaduría 2 resolution PDFs (include *matrícula* + cadastral code), Alcaldía news site, local press are the catalyst backbone. | `CatalystSource` connectors in that order; Curaduría licences are the best-georeferenced catalyst signal. |

---

## 1. Core vs. Adapters

### 1.1 Directory structure
```
core/
  schemas/        # Pydantic v2 canonical models (versioned: schema_version field)
  db/             # SQLAlchemy models, Alembic migrations, session, low-RAM settings
  geo/            # CRS helpers, simplification, spatial joins, address→parcel matcher
  harvest/        # generic transports: ArcGIS REST, Socrata, HTML fetcher, IMAP, file-drop
  extract/        # rule engine + LLMProvider interface + assisted inbox
  scoring/        # spreads, scores, weights loader, explanation builder
  audit/          # append-only audit log, review queue
  registry.py     # plugin registry (entry points + explicit registration)
  pipeline.py     # idempotent run orchestration, IngestionRun bookkeeping
  api/            # FastAPI app (GeoJSON + MVT tiles, parcel lookup, opportunities)
adapters/
  co_manizales/
    adapter.py    # registers providers below
    zoning.py     # ZoningProvider over the municipal ArcGIS services
    parcels.py    # IdentifierResolver (cadastral code, matrícula, address)
    auctions/     # AuctionSource: la_patria.py, rama_publicaciones.py
    listings/     # ListingSource: fincaraiz.py, email_alerts.py, properati_dump.py
    catalysts/    # CatalystSource: secop.py, curadurias.py, alcaldia_news.py, press_rss.py
    market/       # MarketDataSource: dane_ipvn.py, icoced.py, igac_transactions.py, coordenada_urbana_stub.py
    geocoder.py   # Colombian address normaliser (Calle/Carrera/# nomenclature)
    vocab.yaml    # local zoning terms → canonical classes
    config.yaml   # CRS, currency, units, source switches, rate limits
  ae_dubai/       # interface-only stub (README + config) to prove the boundary
agents/           # catalyst watcher flows, review-queue CLI
viewer/           # MapLibre GL JS + deck.gl (static files served by FastAPI)
config/           # weights.yaml, schedules.yaml, sources.yaml (global switches)
docs/  prompts/  inbox/ (gitignored)  data/ (gitignored)  tests/
```
Rule: `core` never imports `adapters`. Adapters register via `core.registry.register(market="co_manizales", kind="zoning", provider=...)`, discovered through Python entry points declared in `pyproject.toml`.

### 1.2 Adapter interfaces (Python `Protocol`s in `core/interfaces.py`)
| Interface | Responsibility | Main method(s) |
|---|---|---|
| `ZoningProvider` | Fetch zoning layers, map local vocabulary → canonical | `list_layers()`, `fetch(layer, bbox) -> Iterable[ZoningRule]` |
| `IdentifierResolver` | Resolve cadastral code / matrícula / address to parcel geometry | `resolve(ids: PropertyIdentifiers) -> Resolution(geom, method, confidence)` |
| `Geocoder` | Address string → point + normalised address | `geocode(text, municipality) -> GeocodeResult` |
| `AuctionSource` | Discover and fetch auction notices, return raw docs | `discover(since)`, `fetch(ref) -> RawDocument` |
| `ListingSource` | Fetch listings (HTML, email, dump) | `fetch_new(since) -> Iterable[RawDocument]` |
| `MarketDataSource` | Indices, transactions, comparables | `fetch(period) -> Iterable[MarketTransaction | IndexPoint]` |
| `CatalystSource` | Fetch candidate catalyst documents | `fetch_new(since) -> Iterable[RawDocument]` |
| `Extractor` | RawDocument → canonical records (rules first, inbox fallback) | `extract(doc) -> ExtractionResult(records, confidence, needs_review)` |
| `Notifier` | Deliver alerts | `send(alert)` (Telegram, desktop; WhatsApp stub) |

Every connector exposes: `enabled` flag, `rate_limit` (min seconds between requests), `cache_ttl`, `max_pages`, `kill_on_status` (403/429/captcha → stop and log), honest User-Agent.

### 1.3 Config model
`config/sources.yaml` (global switches) + `adapters/<market>/config.yaml` (market specifics), validated by Pydantic `Settings`. Secrets (Telegram token, IMAP password) only in `.env`.

### 1.4 Canonical schemas (Pydantic + PostGIS, `schema_version = 1`)
Common to every ingested record: `id (uuid)`, `market`, `source_id`, `source_ref (url/uuid)`, `retrieved_at`, `raw_payload_id`, `ingestion_run_id`, `confidence (0–1)`, `observed_or_estimated` per value where relevant.

| Model | Key fields |
|---|---|
| `Source` | id, name, kind, url, access_method, terms_status, risk, enabled |
| `IngestionRun` | id, source_id, started/finished, status, counts (new/updated/failed), error, peak_rss_mb |
| `RawDocument` | id, source_id, url, fetched_at, content_hash, mime, storage_path (data/raw/…), **redacted** flag |
| `Parcel` | id, market, local_id (cadastral code), normalised_id (e.g. 30-digit NPN when derivable), geom (MultiPolygon 4326), area_m2 (computed in 9377), source |
| `Property` | id, parcel_id?, kind (house/apartment/lot/commercial/…), channel (auction/listing/institutional), identifiers {matricula, cadastral, listing_id, radicado}, address_raw, address_norm, point (4326), geocode_method, geocode_confidence, area_built_m2, area_land_m2, price {amount, currency, type: asking/base/appraisal/transaction}, status lifecycle (new/active/updated/closed), first_seen, last_seen |
| `PriceObservation` | property_id, observed_at, amount, currency, price_type (asking/appraisal/base/transaction) — history for drops |
| `AuctionDetail` | property_id, court, radicado (23 digits), process_type, auction_at, modality, appraisal, base_pct, base_value, deposit_pct, share_fraction (cuota parte), secuestre_entity, notice_url, verification_warning=true |
| `ZoningRule` | id, market, layer_code (e.g. U-28), local_class, canonical_class, treatment, norm_code (e.g. "AN 9"), max_floors?, occupancy_idx?, construction_idx?, risk_level?, geom, legal_act, valid_from, valid_to |
| `Catalyst` | id, type (road/transit/hospital/education/mall/airport/zoning_change/licence/…), status (announced/tendered/contracted/under_construction/done/cancelled), budget, dates, geom (point/line/polygon), impact_profile_id, evidence_urls[], confidence, review_status |
| `MarketTransaction` / `IndexPoint` | geography (municipality/zone/hex), period, value, unit, kind (transaction/asking/index), source |
| `Score` | id, property_id, computed_at, total, components {spread_micro, spread_zoning, spread_catalyst, liquidity, risk_penalty, data_quality}, weights_version, zoning_version, inputs_hash, confidence, explanation (JSON) |
| `Alert` | id, score_id, channel, sent_at, rule matched |
| `AuditLog` (append-only) | ts, actor (pipeline/agent/user), entity, entity_id, field, old, new, reason, source_ref, confidence |
| `ReviewItem` | id, entity, payload, reason, created_at, resolved_by, decision |

### 1.5 How Dubai maps (proof that a market = a folder)
| Canonical | Manizales | Dubai (feasibility only, research prompt 5 pending) |
|---|---|---|
| `Parcel.local_id` | cadastral code (20/30 digits) | DLD plot number / municipality number (UNVERIFIED) |
| `Property.identifiers.matricula` | folio de matrícula (100-xxxxx) | title deed / Makani number (UNVERIFIED) |
| `ZoningProvider` | POT ArcGIS REST | Dubai 2040 master plan layers (UNVERIFIED) |
| `AuctionSource` | La Patria edictos | Emirates Auction (UNVERIFIED) |
| `MarketDataSource` | DANE IPVN, IGAC registry | DLD open transactions (UNVERIFIED) |
| currency / CRS | COP / EPSG:9377 | AED / EPSG:3997 or UTM 40N (to decide) |

---

## 2. Catalyst-detection agent flow
```
schedule (daily, 03:00 COT)
 → collect: SECOP II (Socrata SoQL, whitelist of entity NITs), Curaduría 1/2 PDFs, Alcaldía news, press RSS / Google News RSS, DANE ELIC
 → relevance filter: keyword lists per catalyst type + municipality whitelist + min budget
 → extraction: rules/regex (contract value, object, dates, resolution number, matrícula, cadastral code, address)
       └ hard cases → inbox/<task>.json (assisted mode: processed by Claude Code in the owner's session) → validated against schema
 → place resolution: cadastral/matrícula → parcel; address → geocoder; named place → gazetteer (barrios, landmarks, OSM names)
 → confidence = f(source tier, extraction method, geocode method, corroboration count)
 → PostGIS impact: buffer rings with distance decay per type (config/impact_profiles.yaml), e.g. transit station 0–300 m 1.0 → 300–800 m 0.5 → 800–1500 m 0.2
 → recompute scores for affected properties (status-weighted: announced 0.2, contracted 0.6, under construction 0.9, done 1.0)
 → audit log entry for every changed score
 → confidence < threshold → review queue (never alerts)
 → alert if high confidence AND score above threshold
```
LLM path: `LLMProvider` interface with `RuleBasedProvider` (default), `AssistedInboxProvider` (default fallback), `ApiProvider` (disabled; `daily_cost_cap_usd: 0`).

---

## 3. Source extraction & geocoding matrix (Manizales)
Full per-source detail lives in `docs/SOURCES.md`. Summary:

| Source | Route | Reliability | Effort | Risk | Fallback |
|---|---|---|---|---|---|
| POT urban/rural (ArcGIS REST) | `/query` paginated, `outSR=4326`, GeoJSON | Medium (geo-blocked, no licence) | Low | Low | Derecho de petición for SHP/GDB |
| Municipal parcel layers | same, owner fields excluded | Medium (2021–22 cut) | Low | Medium (personal data present upstream) | MASORA request |
| Corpocaldas EEP/POMCA | ArcGIS REST | Medium | Low | Low | Request |
| DANE MGN 2025 blocks | file download | High | Low | Low | — |
| Basemap | Protomaps PMTiles extract (local) | High | Low | Low | OpenFreeMap online style |
| La Patria edictos (auctions) | weekly HTML fetch + regex | High | Low | Medium (ToS unread; owner decision pending) | Manual paste mode |
| Rama Judicial Publicaciones Procesales | PDF by uuid, text extract | Medium | Medium | Low | — |
| SAE / CISA / DIAN / El Martillo / Alcaldía sales | later; headless or manual | Low–Med | Med–High | Low | Manual |
| Fincaraíz | SSR HTML/JSON-LD, 1 req/10–30 s, daily | High | Low | Medium | Email alerts |
| Properati, Metrocuadrado | saved-search email alerts via IMAP | Medium | Low | Low | — |
| Properati historical dump | one-off CSV/BigQuery import | High (static) | Low | Low | — |
| Ciencuadras, Mercado Libre, Facebook | manual / assisted only | — | — | High if automated | — |
| SECOP II | Socrata API | High | Low | Low | — |
| Curadurías 1 & 2 | HTML + PDF | Medium | Medium | Low | — |
| Alcaldía news, press | RSS (to verify) / HTML | Medium | Low | Low | Google News RSS |
| DANE IPVN, ICOCED, ELIC; IGAC 7y2j-43cv | file/API download | High | Low | Low | — |
| Coordenada Urbana | file-drop stub | — | — | — | (paid, last) |

**Geocoding chain (zero budget):** (1) cadastral code → parcel; (2) normalised Colombian address (`Calle 68 # 23B-11` → canonical tokens) matched against the municipal address/parcel layer (`NOMENCLATURA PREDIAL` has `direccion`); (3) OSM Nominatim (light, cached, 1 req/s) as last resort; (4) barrio/vereda centroid with low confidence. Every step stores `geocode_method` + `geocode_confidence`.

---

## 4. Stack and resource plan (8 GB RAM)
- **OS: pending owner answer.** Default plan if Windows 10/11: native PostgreSQL 16 + PostGIS 3.4 (EDB installer + Stack Builder), Python 3.11+ via `uv`, Git for Windows. WSL2 only if native PostGIS gives trouble (then `.wslconfig` `memory=3GB`).
- PostgreSQL tuning (`postgresql.conf`): `shared_buffers=256MB`, `work_mem=16MB`, `maintenance_work_mem=128MB`, `effective_cache_size=1GB`, `max_connections=20`, `max_parallel_workers_per_gather=1`.
- Geometry: store 4326; compute areas/distances in 9377 via `ST_Transform` (or stored generated column for parcels); GiST indexes everywhere; `ST_SimplifyPreserveTopology` per zoom for tiles.
- Tiles: FastAPI endpoint `/tiles/{layer}/{z}/{x}/{y}.mvt` using `ST_AsMVT` (no tile server process). Basemap: local `.pmtiles` extract of the Manizales/Caldas bbox, read by MapLibre via the `pmtiles` JS protocol.
- Viewer: plain ES modules, MapLibre GL JS + deck.gl (layer toggles, parcel click panel, filters). No React for v1.
- Budget target: Postgres ≤ 600 MB, API ≤ 300 MB, collectors one at a time ≤ 500 MB, browser tab ≤ 700 MB → < 2 GB total during runs, < 1.5 GB idle.

---

## 5. Valuation and scoring model
All monetary values COP; areas m²; every input labelled `observed` or `estimated`.

**Micromarket:** H3 hexagons (resolution 8, ~0.7 km²) with fallback to barrio, then comuna, when a hexagon has < N=8 comparables of the same kind in the last 12 months. Median asking price/m², excluding the subject; pre/post earthquake (10-Aug-2026) handled by using only post-event observations once N is met, otherwise adjusting older ones with the IPVN Manizales AU ratio.

1. **Spread vs micromarket** `S_micro = (median_ppm2_micro − ppm2_subject) / median_ppm2_micro`. For auctions `ppm2_subject` uses the **base** value and separately the appraisal.
2. **Spread vs zoning potential (residual land value)**
   `RLV = buildable_m2 × sale_ppm2 × (1 − sales_costs) − buildable_m2 × build_cost_ppm2 × (1 + soft_costs) − developer_margin`
   `buildable_m2 = land_m2 × construction_index (from ficha normativa)`; `build_cost_ppm2 = base_cost × ICOCED_t / ICOCED_base` (base cost is an **editable assumption** in `config/valuation.yaml`, no free verified level exists).
   `S_zoning = (RLV − price) / price` (only for lots / tear-down candidates).
3. **Spread vs catalyst uplift** `S_cat = Σ_i decay(d_i, type_i) × status_weight_i × uplift_i` (uplift_i defaults in config; 0 until Phase 5).

**Score** = Σ w_k × normalised component − risk penalties (risk zone, cuota parte, rural abandonment, missing data). Default `config/weights.yaml`:
```yaml
spread_micro: 0.40
spread_zoning: 0.20
spread_catalyst: 0.15
liquidity: 0.10        # comparable count, days on market
data_quality: 0.15     # geocode + extraction confidence
penalties: {high_risk_zone: -0.30, share_fraction: -0.20, missing_area: -0.10}
```
Missing component → weight redistributed and `confidence` reduced; score never computed when price or location is missing (goes to review). Every `Score` stores its component breakdown, weights version, zoning version and input hash → recomputable and explainable in the viewer.

**Zone index (2026-12-14).** Before property-level scores, cells of a hexagonal grid are graded on five pillars (normative potential, usable land, market, catalysts, safety) from generic indicator kinds declared per market in `adapters/<market>/zones.yaml`; see `core/zones` and docs/DECISIONS.md. A property's opportunity (later step) = zone index × its own price spread.

---

## 6. Incremental plan (aligned with PHASES.md)
Changes vs. PHASES.md, with reasons:
1. **Phase 0 adds** a "geo-reachability check" script run on the laptop (F2).
2. **Phase 1** cadastral parcels come from municipal layers with owner-field exclusion (F4); zoning versioning built in from day one (F5); urban `NORMATIVA`/`TRATAMIENT` dictionary seeded from the distinct values of layers 189/192; fichas normativas (A-3) digitised to `vocab.yaml` progressively.
3. **Phase 2** primary source = La Patria, not Rama Judicial (F6); geolocation by address, not cadastral code.
4. **Phase 3** order: Fincaraíz → email alerts → Properati dump → agreements with local agencies (F7).
5. **Phase 4** micromarkets seeded with the Properati 2020–21 dump + own data; IPVN/ICOCED for adjustments (F8).
6. **Phase 7** connector = Excel/CSV file-drop (F9).

---

## 7. Risks, legal notes, open questions
**Top risks**
1. Municipal SIG server unreachable or changed → cache full layer snapshots locally; formal data request in parallel.
2. Personal data (owners in parcel layer; party names in auction notices; private sellers) → allow-list fields, redact at parse time, never commit raw notices.
3. Portal ToS / blocking → low rate, stop on block, email-alert fallback; no evasion.
4. Valuation based on asking prices only → labelled everywhere; Coordenada Urbana later if needed.
5. Zoning in flux (POT adjustment Dec 2026) → versioning + re-harvest after the Concejo decision.

**Legal notes (not legal advice):** Ley 1581/2012 minimisation; auction decisions require checking the court file and the certificado de tradición (COP 23.000 online); CGP arts. 448–457 summarised in R2; consult a lawyer before bidding and before any owner-contact module.

**Open questions for the owner:** see the Spanish executive summary.

## 8. Parcel interpretation (rule-based, no LLM)

`core/interpret/engine.py` turns the `/parcels/{code}` properties into flat **facts** (`parcel.*`, `zoning.*`, `overlay.<canonical_class>.*`, `line.<theme>.distance_m`, `restrictions.*`), each with value, `observed`/`estimated` and source layer. It then evaluates the market's `interpretation.yaml` (path given by the adapter's `MarketInfo.interpretation_file`):

- `semaforo`: colour bands on one fact (Manizales: % of the lot under the union of risk/protection polygons: < 20 verde, < 50 amarillo, else rojo) plus overrides that can only make the colour worse (e.g. non-mitigable risk).
- `rules`: each rule has a list (`puntos_a_favor`, `puntos_en_contra`, `que_falta_verificar`, `siguientes_analisis`), an optional condition (`fact` + `eq|ne|in|gte|gt|lte|lt|exists|missing`, `all`/`any`) and a Spanish text template. **A rule whose condition or text needs a missing fact is not emitted**, so no statement exists without a supporting fact; each emitted statement lists its facts. Rules flagged `lowers_confidence` reduce `confianza` (alta → media → baja).
- `glossary`: "¿Qué significa?" entries shown only when the term applies.
- `headline` per colour and a standing `disclaimer`.

The core holds no wording or thresholds; adding a market means adding its YAML. The viewer legend works the same way (`legend.yaml`, served at `/legend`; the viewer draws with those colours). Endpoints: `GET /parcels/{code}/interpretation`, `GET /legend`.

## 9. Area analysis ("Analizar un área")

Any polygon (drawn in the viewer, imported from a Google Earth KML/KMZ, or the union of cadastral parcels) is stored in `sig.site` and analysed by `core/site/analysis.py::SiteAnalyzer`. The core stays market-agnostic: the adapter provides the metric CRS, the raster sampler (`RASTER_SAMPLER`), the live context provider (`SITE_CONTEXT`, a `SiteContextProvider` that never raises), `interpretation.yaml` (rules, including `site.*`, `slope.*`, `context.*`, `comparables.*`, `valuation.*` facts) and `valuation.yaml` (residual model inputs, comparables radius). Reports are stored in `sig.site_analysis` and every creation/analysis writes `sig.audit_log`. Without `live=true` the analysis uses only the local database (no network). AI suggestions go through the assisted-mode inbox (`inbox/site_<id>.json` → `inbox/done/site_<id>.json`).
