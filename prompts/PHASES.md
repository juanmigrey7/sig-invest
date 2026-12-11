# PHASES — Incremental implementation plan

Each phase ends with an **approval gate**: report in Spanish, show evidence, wait for "aprobado". Inside an approved phase, work autonomously following `CLAUDE.md`. Adjust scope only with a written reason in `docs/DECISIONS.md`.

---

## Phase 0 — Environment and skeleton
**Goal:** a working, low-memory local dev environment and project skeleton.
**Do:**
- Install/verify Python, Git, PostgreSQL + PostGIS (native or WSL2; no Docker Desktop), with low-RAM tuning documented.
- Create repo layout (see `CLAUDE.md` §8), `pyproject.toml`, ruff, pytest, pre-commit, `.env.example`, `.gitignore`.
- Alembic migrations baseline; DB created with PostGIS enabled.
- Plugin registry + empty adapter interfaces; `docs/` files created.
**Acceptance:** `make check` (or equivalent) runs lint + tests green; PostGIS query `SELECT PostGIS_Version()` works; RAM use idle < 1.5 GB total for the stack; README in English with Spanish quickstart for me.

## Phase 1 — Geospatial core + Manizales zoning + minimal viewer
**Goal:** see Manizales' zoning on a map, stored in the canonical schema.
**Do:**
- Implement canonical schemas (`Property`, `Catalyst`, `MarketTransaction`, `ZoningRule`, `Source`, `Score`, `Alert`, `IngestionRun`, audit log) in Pydantic + SQL, versioned.
- Manizales adapter: ingest verified POT layers (land class, urban expansion, uses, buildability, risk, road plans) and cadastral parcels for the urban area (verified open sources only). Normalize to EPSG:4326 + metric CRS (EPSG:9377).
- Zoning-vocabulary mapping (Manizales terms → canonical classes) in adapter config.
- FastAPI endpoints serving vector tiles/GeoJSON (simplified geometry, bbox filters).
- Minimal MapLibre + deck.gl viewer: basemap, toggle layers, click-parcel info panel.
**Acceptance:** parcel lookup by cadastral code returns geometry + zoning attributes; viewer loads Manizales layers smoothly on the laptop; every layer traceable in `docs/SOURCES.md`; tests for schema validation and spatial joins.

## Phase 2 — Distressed market ingestion (judicial auctions)
**Goal:** a pipeline that turns auction notices into mapped, scored candidate properties.
**Do:**
- `AuctionSource` for verified official channels. Fetch notices reliably; store raw text/PDF.
- Extraction: rules/regex first (matrícula, cédula catastral, avalúo, postura mínima/70%, juzgado, fecha, dirección). For hard cases, write tasks to `inbox/` (assisted mode) and validate returned JSON against schema.
- Resolve to cadastral parcel and draw polygon; mark `geocode_confidence` and fall back to address geocoding with flagged uncertainty.
- Dedup and lifecycle (new/updated/closed).
- Show auctions in viewer with required verification warning.
- Produce first **auction shortlist report** (CSV + viewer filter), highlighting items in the **COP 300–350M** band.
**Acceptance:** ≥ 90% of notices parsed without manual fix on a sample of real notices (report measured accuracy); each record links to original notice; unresolved ones are in a review queue, not silently dropped.

## Phase 3 — Open-market ingestion
**Goal:** a stream of listings into the same canonical `Property` table.
**Do:**
- Implement the best working acquisition route per portal as decided in ARCHITECTURE.md: scraping/automation connectors, internal or official APIs, email-alert parsers, URL-based extractors, or exports. Each one is a switchable connector with rate limiting, caching, retries, change detection and a kill switch in config.
- Normalize price, currency, area, type; geocode (address → point, then snap to parcel where possible).
- Cross-source dedup (distressed vs. open market vs. repeated listings) with confidence.
- Price history tracking for each listing (to detect drops and motivated sellers).
**Acceptance:** documented viability and risk per portal; at least one working ingestion path per major portal; dedup precision measured on a sample; connectors resilient to site changes (alerts when a parser breaks).

## Phase 4 — Valuation and spread engine
**Goal:** explainable "undervaluation" signal using only free data + own accumulated data.
**Do:**
- Build micromarket definitions (grid/hex or neighborhoods) and rolling median price/m² from accumulated listings + free indices (verified sources). Clearly separate **asking prices** from **transaction prices**.
- Implement the three spreads from ARCHITECTURE.md: vs. micromarket, vs. zoning potential (residual land value with explicit, editable assumptions: buildability, cost/m², sale price/m²), vs. catalyst uplift (placeholder = 0 until Phase 5).
- Scoring module with YAML weights, component breakdown, confidence, and missing-data rules.
- Backtest/sanity checks on known cases (the lots owned by me and my father when I provide them).
**Acceptance:** every score has a viewable breakdown; tests for formulas with fixtures; sensitivity analysis report; limits documented honestly (asking ≠ transaction).

## Phase 5 — Catalyst watchdog agents
**Goal:** automatic detection of appreciation catalysts, georeferenced, affecting scores.
**Do:**
- `CatalystSource` collectors for verified feeds: Planeación Municipal, both *curadurías urbanas*, SECOP II, Gobernación/Alcaldía bulletins, local press RSS, infrastructure agencies.
- Relevance filter (keywords + simple classifier) → extraction (rules + assisted `inbox/` mode) → place resolution/geocoding → catalyst schema (type, status, budget, dates, source, confidence).
- Impact model: buffers/isochrones with distance decay per catalyst type (configurable); recalc scores for parcels in range; write audit log; low-confidence → review queue.
- Viewer: catalyst layer, influence radii, timeline, "why did this score change?" panel.
**Acceptance:** demonstrate end-to-end on ≥ 5 real catalysts found by the system; no alert from unverified low-confidence items; each score change explainable from the audit log.

## Phase 6 — Daily automation, dashboard, alerts
**Goal:** the system runs by itself every day and tells me what matters.
**Do:**
- Daily scheduler (OS scheduler/APScheduler) with run logs, retries, health checks, memory safeguards.
- Dashboard: top opportunities, new today, price drops, auctions closing soon, catalyst feed, review queue, filters (type, price band, zone, score, confidence).
- Notifier adapter: **Telegram** (free) for high-confidence, high-score opportunities; desktop/dashboard fallback. WhatsApp stub only.
- Weekly "opportunity report" export (PDF/Markdown) I can use for content and to share with my contacts.
**Acceptance:** 7 consecutive daily runs without manual intervention; ≥ 10 reviewed opportunities documented; false-alert rate measured and reported.

## Phase 7 — Coordenada Urbana / Analítika connector (last step; requires my subscription)
**Goal:** plug in paid market intelligence without changing the core.
**Do:** (only after I confirm I subscribed and give access) implement `MarketDataSource` using the access model verified in research (export files/API); map to `MarketTransaction`; replace/augment asking-price medians with real transaction, absorption and time-on-market data; update spread formulas and confidence.
**Acceptance:** side-by-side comparison of scores before/after; documented terms of use; connector can be disabled.

## Later (do not start without my explicit go-ahead)
- Owner-contact module (flag Habeas Data considerations to me first).
- Expansion to other Colombian cities (new adapter folders).
- Dubai adapter (DXB Interact / Property Monitor / Bayut / Property Finder).
- Notification via WhatsApp, multi-user access, hosted version.
