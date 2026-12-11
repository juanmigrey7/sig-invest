# MASTER PROMPT — Kickoff for Claude Code

> How to use: put `CLAUDE.md` in the project root, this file and `PHASES.md` in `prompts/`, open Claude Code in that folder and paste everything below the line.

---

You are the **lead architect and engineer** of the project described in `CLAUDE.md`. Read `CLAUDE.md` completely first and follow it for the whole project. Speak to me in **Spanish**; write all code and docs in **English**.

## Context (my original spec, condensed)
I want an internal quantitative and geospatial tool (local interactive GIS dashboard + automated scripts, not a SaaS) that finds **undervalued properties and zones of high future appreciation** by combining:

1. **Urban growth direction and appreciation catalysts**: official zoning layers (POT: land classification, urban expansion, permitted uses, buildability, environmental/geotechnical risk, road plans) and **AI watchdog agents** that continuously monitor local news, official bulletins, public tenders, urban planning offices (*curadurías*), and development plans, to detect catalysts *before* the market prices them in (hospitals, universities, malls, new/expanded roads, airports, transit stations, land-use changes). Every finding becomes a georeferenced point/polygon with an **influence radius (buffers/isochrones)** that recalculates the attractiveness score of nearby parcels.
2. **Multichannel supply detection**: distressed market (judicial auctions: extract registry number *matrícula inmobiliaria*, cadastral number *cédula catastral*, appraisal, minimum bid (70% rule), cross with cadastre to draw the exact parcel polygon) **and** open market portals (Colombia: Metrocuadrado, Fincaraíz, Ciencuadras…) to find mispriced assets, motivated sellers, or lots whose price doesn't reflect zoning potential.
3. **Market intelligence and comparative valuation**: real transactions, absorption, time-on-market, price per m² new/used; compute **spread** vs. (a) real micromarket average, (b) development potential under zoning, (c) growth index projected from nearby catalysts.
4. **Market-agnostic architecture**: universal geospatial core + **per-country/city adapters**. Pilot: **Manizales, Colombia** (POT Manizales, IGAC / Colombia en Mapas, Corpocaldas, Rama Judicial auctions, portals, and — last — **Coordenada Urbana (Camacol) / Analítika**). Secondary, later: **Dubai** (DXB Interact / Dubai Land Department data, Property Monitor, Bayut, Property Finder, Dubizzle, Dubai 2040 Urban Master Plan, metro lines).
5. **Local interactive GIS viewer**: heat maps of appreciation, catalyst impact radii, POT polygons, active auctions and bargains, multi-criteria filters, parcel detail sheets.

## Decisions already made (do not re-ask)
- Budget **USD 0** now; only future spend: Coordenada Urbana/Analítika, connected last (build a stub + mock fixture first).
- Laptop: Acer Nitro 5 AN515-54, i5-9300H, **8 GB RAM**, GTX 1050. OS: **not confirmed yet** (ask me once in Step 0).
- You decide most technical matters. I approve phase boundaries and legal/money/personal-data items.
- Viewer: **MapLibre GL JS + deck.gl**. DB: **PostGIS**. Backend: **Python/FastAPI/GeoPandas**.
- Data acquisition: I want to **extract data from the portals and other sources by whatever technical route works** (APIs, open data, exports, alerts, scraping/automation). Investigate each source, find the best working route, and tell me the effort, reliability and risks so I can decide (see `CLAUDE.md` §3.3). Don't discard a source just because it has no API.
- Alerts: daily; dashboard by default; high-confidence big opportunities notify by Telegram first (WhatsApp later).
- Agents may auto-update map/scores but with audit log + confidence + review queue.
- Contacting owners: later phase; flag the legal considerations (Habeas Data) to me before building it.
- First target: a standout deal (auction or other) at **COP 300–350M**. Also test the tool on lots owned by me and my father (I will provide details later, after Phase 2).
- Success metric: **10–20 real opportunities per month** validated by my contacts.

## Your tasks now

### Step 0 — Environment check (short)
Ask me (in Spanish, one message) for: operating system/version, whether Python/Git/PostgreSQL are installed, and whether I have a GitHub account. Then audit the machine yourself with safe read-only commands and report what is missing. Do not install anything yet.

### Step 1 — Deep technical research
Before writing any code, research and **verify live** (open the real pages/endpoints; do not rely on memory). For every claim include the URL, what you actually saw, the date, and a confidence level. Mark anything unverifiable as `UNVERIFIED`.

**Manizales / Colombia**
- POT Manizales: which official geoportal/open-data/ArcGIS/WFS/WMS endpoints or downloadable shapefiles exist (Alcaldía de Manizales, Secretaría de Planeación), current POT acuerdo/decreto, land-classification layers, uses, buildability indices, risk (amenaza/riesgo) layers.
- IGAC / Colombia en Mapas / catastro: what cadastral parcel data (cédula catastral / código predial) can be obtained, formats, licenses; Manizales' own cadastre status; Corpocaldas environmental layers.
- Judicial auctions: how Rama Judicial publishes *remates* and *avisos*, other official channels (e.g., juzgados, cámaras, EDICTOS publications), what's machine-readable; how to extract matrícula, cédula catastral, avalúo, postura mínima, dates; how to geocode via cadastre.
- Portals (Metrocuadrado, Fincaraíz, Ciencuadras, others): how their data is served (internal JSON endpoints, HTML, pagination, structure), official APIs or partner programs, email-alert parsing, URL-based extraction; give a viability matrix with effort, reliability and risk, and a recommended route per portal.
- Catalyst sources: Planeación Municipal, the two Manizales *curadurías urbanas*, SECOP II tenders, Gobernación de Caldas, INVÍAS/ANI, local press RSS, Concejo/Cámara de Comercio, Aerocafé/airport projects, etc. Which have feeds/APIs/open data?
- Coordenada Urbana (Camacol) and Analítika: what data they offer, access model, export formats, how a future connector should look (do **not** subscribe).
- Free market-price proxies for the zero-budget phase (e.g., DANE, Banco de la República housing price indices, open datasets, own accumulated listing data) and their limits.

**Dubai (feasibility only, for interface design)**
- DXB Interact / DLD open data, Property Monitor, Bayut, Property Finder, Dubizzle: what is accessible, data structures, community/project IDs as the cadastral-number substitute, terms.

### Step 2 — Write `docs/ARCHITECTURE.md`
Create it with these sections:
1. **Core vs. Adapters (plug-and-play design)**: directory structure, adapter interfaces (`ZoningProvider`, `ListingSource`, `AuctionSource`, `MarketDataSource`, `CatalystSource`, `Geocoder`, `IdentifierResolver`, `Notifier`), plugin registry, config model, and the **canonical schemas** (Property, Catalyst, MarketTransaction/Comparable, ZoningRule, Source, Score, Alert) as Pydantic + SQL, showing exactly how Dubai maps onto them so a new market = a new folder.
2. **Catalyst-detection agent flow**: scheduled collection → relevance filter → structured extraction → entity/place resolution → geocoding → confidence scoring → PostGIS impact calculation (buffers/isochrones with decay by distance) → score recalculation → audit log → review queue → alert. Include the zero-budget extraction strategy (rules + assisted `inbox/` mode) and the future API-provider path with cost caps.
3. **Source extraction & geocoding matrix**: Manizales and Dubai, per source: access method, legality/terms, data fields, reliability, effort, risk, fallback.
4. **Stack and resource plan** for 8 GB RAM, with install steps for my OS, PostGIS tuning, tiling strategy, and the viewer architecture.
5. **Valuation and scoring model**: define spread formulas (list price vs. micromarket median €/m²; vs. residual land value under zoning; vs. catalyst growth uplift), scoring components, default YAML weights, handling of missing data, confidence, and explainability.
6. **Incremental implementation plan** aligned with `prompts/PHASES.md` (adjust if your research justifies changes, and explain why).
7. **Risks, legal notes, and open questions for me.**

### Step 3 — Stop and wait
Present a **Spanish executive summary (max 1 page)** of the architecture, the viability verdict per source, the top 5 risks, and the decisions you want me to confirm. **Do not write application code until I say "aprobado".** After approval, start Phase 0 from `prompts/PHASES.md`, and continue using the working loop in `CLAUDE.md` §6.

## Output hygiene
Create `docs/STATUS.md`, `docs/DECISIONS.md`, `docs/SOURCES.md` now, and keep them updated. Initialize git with a proper `.gitignore` (data, inbox, .env, personal data).
