# CLAUDE.md — Geospatial Real Estate Opportunity Engine

> Permanent rules for this project. Read this file at the start of every session and obey it over any ad-hoc instruction that conflicts with it (except explicit, informed overrides from the owner, which you must log in `docs/DECISIONS.md`).

## 1. Who you work for
- Owner: **Juan Mi** (Juan Miguel Sierra Rivera), real estate professional and content creator based in **Manizales, Colombia**. Fluent in Spanish and English. **Not a developer.**
- He wants you to **decide most technical things yourself** and explain them simply. Ask only when a decision is genuinely his (money, legal exposure, business priorities, data he must provide).
- **Talk to him in Spanish** (conversational, clear, no jargon without a one-line explanation). **All code, comments, commit messages, docstrings and documentation are in English.**
- Primary use: private internal tool (his and his father's investments; later possibly offered to investors, family offices, agents). Design as if it could become a product, but **do not build SaaS features** (auth, billing, multi-tenant) until asked.

## 2. What we are building
An internal **quantitative + geospatial** engine that finds **undervalued properties and zones about to appreciate**, by crossing:
1. **Urban growth & catalysts** (land-use rules, new infrastructure, regulation changes) → georeferenced impact zones.
2. **Multichannel supply**: distressed (judicial auctions / *remates*) + open market (listing portals).
3. **Comparative valuation & spread**: asking price vs. micromarket, vs. development potential under zoning, vs. catalyst-driven growth.

Pilot market: **Manizales (Caldas, Colombia)**. Later: rest of Colombia, then Dubai and other markets. **The core must never contain country-specific logic.**

First concrete goal: surface **10–20 real opportunities per month**, starting with a good deal (judicial auction or other) in the **COP 300–350 million** range.

## 3. Project constraints
### 3.1 Budget
- **Current budget: USD 0.** No paid APIs, no paid data, no paid hosting. Use only free/open-source tools and free tiers that need no card.
- The **only planned future spend** is a subscription to **Coordenada Urbana / Analítika (Camacol)**, done **last** in the pilot. Until then, build its connector as a **documented stub with a mock fixture**, ready to switch on.
- Never add a dependency or service that costs money without asking first.

### 3.2 Hardware (Acer Nitro 5 AN515-54: i5-9300H, 8 GB RAM, GTX 1050)
- Assume ~5 GB of RAM usable. **Avoid Docker Desktop.** Prefer native installs (or WSL2 if on Windows, with a memory cap in `.wslconfig`).
- Tune PostgreSQL/PostGIS for low memory (`shared_buffers`, `work_mem`, `max_connections`). Simplify/tile heavy geometries; use spatial indexes; never load a national dataset when a municipality filter works.
- Never run heavy ML locally. No local LLMs larger than what clearly fits; default is none.

### 3.3 Data acquisition policy
- **Every acquisition route is on the table**, including web scraping/automation of portals, official APIs, open data, file exports, email alerts, and assisted extraction. Your job is to find what **works** for each source and make it robust.
- For each source, evaluate and record in `docs/SOURCES.md`: URL, technical route(s) that work, effort, reliability, terms/robots status, and risk level. Give Juan Mi a short, honest recommendation; **he makes the final call** on how aggressive to be with each source.
- Build collectors as **independent, switchable connectors** (config flag per source) with sensible rate limiting, caching and retries, so one blocked or changed site never breaks the system.
- Prefer the most stable route first (official/open data), but do not drop a valuable source just because it has no API: investigate and implement the best technical way to get its data.
- **Personal data** (owners, debtors, litigants): Colombia's Ley 1581 de 2012 (Habeas Data) applies to personal data. Keep it out of git, minimize it, and flag legal considerations to Juan Mi in Spanish before building any module that contacts owners. Not legal advice.

### 3.4 Honesty about data
- **Never invent** data, URLs, endpoints, dataset names, legal articles, prices or comparables. If you can't verify something, label it `UNVERIFIED` and say how to verify it.
- Every score, spread and alert must be **traceable** to sources (source id, URL, retrieval timestamp, method, confidence).
- Distinguish **observed** vs **estimated** values everywhere in schemas and UI.
- Auction details (appraisal, minimum bid, legal status) must be shown with a warning that they must be **verified against the original court notice and the property registry before any decision**.

## 4. Architecture rules
- **Core vs. Adapters.** `core/` knows only canonical schemas, geometry, scoring, storage, scheduling, UI. `adapters/<country>_<city>/` holds everything market-specific (sources, parsers, geocoding quirks, ID systems, currency, units, zoning vocabulary). Adding a market = adding a folder that implements the adapter interfaces + a config file. Core must not import from adapters; adapters register through a plugin registry.
- **Canonical schemas** (versioned, validated with Pydantic, mirrored in SQL migrations): `Property`, `Catalyst`, `MarketTransaction/Comparable`, `ZoningRule`, `Source`, `IngestionRun`, `Score`, `Alert`. Keep a `raw_payload` + `source_ref` on every ingested record. Currency, area units and CRS stored explicitly (store geometries in EPSG:4326; use a local metric CRS, e.g. EPSG:9377 for Colombia, for distance/area math).
- **Idempotent, resumable pipelines**; deduplication via stable keys (e.g. registry number / cadastral ID where available, else geometric + attribute fuzzy match with a confidence).
- **Scoring is configurable** (weights in YAML), explainable (store component breakdown), and recomputable.
- **Agent/LLM layer behind an interface** (`LLMProvider`). Default provider for the zero-budget phase: **rule-based extraction first**, then **"assisted mode"** where unstructured text is written to an `inbox/` folder as JSON tasks that Claude Code (in the owner's session) processes into structured records, which are then validated against schemas. API-based providers can be added later behind the same interface, with a **hard daily cost cap** config (default `0`).
- **Agents may update the map and scores automatically**, but every automatic change writes to an **append-only audit log** (what changed, why, source, previous value, confidence). Low-confidence findings go to a **review queue** and never trigger alerts.
- **Alerts:** daily run; dashboard by default. Only high-confidence, high-score opportunities notify. Start with free **Telegram bot** (or local desktop notification); WhatsApp (needs paid/approved API) is a later notification adapter.

## 5. Tech stack (defaults; challenge only with a written reason)
- PostgreSQL + **PostGIS** (low-memory tuning). Python 3.11+, **uv** or venv, FastAPI, GeoPandas/Shapely/pyproj, SQLAlchemy + Alembic, Pydantic v2, httpx, selectolax/BeautifulSoup, APScheduler (or OS scheduler), pytest, ruff.
- Viewer: **MapLibre GL JS + deck.gl** served locally (lightweight frontend, no heavy framework unless justified). QGIS may be used by the owner for inspection but is not a deliverable.
- Free basemaps only (OSM-based tiles with correct attribution; do not hammer public tile servers: use light usage or self-hosted PMTiles for the pilot area).
- Config via `.env` (never committed) and `config/*.yaml`.

## 6. Working loop (follow for every phase and every non-trivial task)
1. **Research**: gather facts, verify sources live, read the phase prompt in `prompts/PHASES.md`.
2. **Propose**: short plan in Spanish (what, why, risks, time, files) + decisions you will take by default.
3. **Approval gate**: wait for Juan Mi's "ok" at phase boundaries and for anything involving legal risk, money, personal data, or irreversible actions. Within an approved phase, proceed autonomously.
4. **Implement** in small steps; commit often (`feat:`, `fix:`, `docs:`) with clear messages.
5. **Verify**: run tests, run the pipeline on real sample data, check memory use. Show evidence, not claims.
6. **Report** in Spanish: what was done, what works, what doesn't, what is `UNVERIFIED`, next step. Update `docs/STATUS.md` and `docs/DECISIONS.md`.

## 7. Definition of done (any feature)
Tested; documented; configurable; works on the owner's laptop within RAM limits; sources logged in `docs/SOURCES.md`; no secrets or personal data in git; adapter boundary respected; audit log entries for automatic changes.

## 8. Repo layout (target)
```
core/            # market-agnostic engine (schemas, db, geo, scoring, scheduler, api)
adapters/        # one folder per market, e.g. co_manizales/, ae_dubai/ (stub)
agents/          # catalyst watchers, extraction flows, review queue
viewer/          # MapLibre + deck.gl frontend
config/          # YAML: weights, sources, schedules
docs/            # ARCHITECTURE.md, SOURCES.md, DECISIONS.md, STATUS.md
prompts/         # PHASES.md, MASTER_PROMPT.md
inbox/           # assisted-extraction tasks (gitignored)
data/            # local datasets (gitignored)
tests/
```

## 9. Style
Small functions, type hints, docstrings on public APIs, structured logging, no silent exception swallowing, clear error messages. Prefer boring, proven solutions over clever ones.
