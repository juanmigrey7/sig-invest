# DATA_ROADMAP — data for deeper potential analysis, and how to get each one

Written 2026-12-14 in answer to the owner's questions: (1) which other data would allow a deeper
analysis of a property's / zone's potential, and which can be gathered by independent agents;
(2) how to get listing data from portals that do not allow bots; (3) Rama Judicial auction
notices as the primary auction source (built, see `docs/SOURCES.md` → `rj_pubproc`).

Legend for "Route": **auto** = scheduled collector, no human; **semi** = collector + a person
checks or triggers it; **manual** = a person provides it (file, request, form); **paid** = costs
money (needs the owner's OK, CLAUDE.md §3.1). Everything marked UNVERIFIED must be checked live
from the owner's machine before it is built.

## 1. Data that would deepen the potential analysis

Ordered by impact on the verdict for a lot or a zone (the residual-value model and the zone
score are the consumers).

| # | Data | Why it matters | Source (candidate) | Route | Status |
|---|---|---|---|---|---|
| 1 | **Buildability per normative area** (índice de construcción/ocupación, heights, cesiones, minimum lot) | The single biggest unknown in the residual value (lot 100-202536 analysis) | POT Acuerdo 0958/2017 "fichas normativas" (PDF tables per ámbito normativo) | semi (one-off PDF table extraction, reviewed by a person) | UNVERIFIED location of the official PDFs |
| 2 | **Terrain model** (slope, aspect) everywhere, not only where we traced | Hillside city: slope decides what is buildable and the cost | Copernicus GLO-30 DEM (30 m, free, open licence) via its public cloud bucket; municipal SIG has no LiDAR DEM | auto (one-off tile download for Manizales, then raster sampling as for U-4/U-5) | UNVERIFIED host reachability from the Lenovo |
| 3 | **Real transaction prices** (not asking prices) | Spread = asking vs. what actually sells | IGAC/SNR registry transactions on datos.gov.co (`7y2j-43cv`, 2015–2023); later Camacol Coordenada Urbana | auto (Socrata API) / paid later | dataset id verified in research; Manizales rows UNVERIFIED |
| 4 | **Cadastral value history** (ZHE 2022–2026) | Momentum of a zone; floor for valuation | Municipal ArcGIS (already reachable) | auto | partly ingested |
| 5 | **New construction pipeline** (building licences) | Shows where developers are betting; competing supply | Curaduría 1 and 2 Manizales (lists / PDFs) | semi | UNVERIFIED format |
| 6 | **Public works and contracts near a parcel** | Catalysts that move prices (roads, cable, parks, utilities) | SECOP II open data (Socrata), Alcaldía news, Infimanizales, press RSS | auto (SECOP), semi (news → review queue) | SECOP ids verified, columns UNVERIFIED |
| 7 | **Accessibility and amenities** (schools, health, commerce, cable-car and bus stops; walking/driving time) | Demand drivers for housing and commerce | OpenStreetMap (Overpass API, free, ODbL; light use) | auto (monthly extract for the municipality) | not started |
| 8 | **Demographics and socio-economic strata per block** | Target buyer, price ceiling per product | DANE CNPV 2018 block-level results; municipal estrato layer | auto (one-off download) | UNVERIFIED layer for estrato |
| 9 | **Rents** (for yield, not only sale prices) | Rental yield is the investor's second test | Portal listings for rent (same routes as section 2) + Properati 2020–21 history | manual / semi | — |
| 10 | **Utilities availability** (water/sewer connection, power capacity) | A lot without service availability is not developable soon | Aguas de Manizales / CHEC "certificado de disponibilidad" per lot | manual (request per lot) | — |
| 11 | **Legal status of a specific property** (owner, liens, lawsuits, area) | Required before any offer, especially at auction | Certificado de tradición y libertad (SNR) | manual + **paid** (a fee per certificate) | owner decides per deal |
| 12 | **Geotechnical / seismic detail** | Hazard beyond the POT layers (micro-zonation, studies) | Corpocaldas, Alcaldía (UGR), university studies | semi | UNVERIFIED availability |
| 13 | **Land-cover change** (new buildings, earthworks) | Early signal of development before it reaches the press | Sentinel-2 (free, 10 m) change detection | auto, later (heavier; run monthly on the municipality only) | not started |
| 14 | **Crime statistics** | Price discount driver | Policía Nacional open data (municipal level, rarely by neighbourhood) | auto | low resolution |

What "independent agents" can do here: the **auto** rows become scheduled collectors with the
same rules as today (official/open sources first, polite rate, cache, stop on block, every value
traceable). The **semi** rows use the assisted mode: a collector drops the document in `inbox/`,
Claude extracts it in the owner's session, a person confirms before it reaches scores.

Suggested order (most value per effort): 1 fichas normativas → 2 DEM → 3 transactions →
7 OSM accessibility → 6 SECOP catalysts → 5 licences → 8 demographics → the rest.

## 2. Listing data from portals that do not allow bots

The owner asked to "find a way" although portals forbid bots. What is built and recommended
is limited to routes that do **not** defeat a site's rules or protections: no CAPTCHA solving,
no fingerprint spoofing, no proxy/IP rotation, no logged-in scraping. A site's terms are the
site's rule, not ours to waive (decision 2026-12-13, Fincaraíz).

| Route | What it yields | Limits | Status |
|---|---|---|---|
| **A. "Copiar anuncio a SIG" bookmarklet** (`viewer/tools/bookmarklet.html`) | The owner opens a listing himself and clicks the bookmark: price, type, operation, m², rooms, baths, address, lat/lon when the page publishes schema.org JSON-LD, copied as one `manual.csv` row | One click per listing; fields depend on each portal's JSON-LD; the owner completes barrio, admin fee, company advertiser | **built** 2026-12-14 |
| **B. Saved-search e-mail alerts** (Fincaraíz, Properati, Metrocuadrado) | New listings and price drops for the owner's saved searches, delivered to his mailbox; a parser turns them into listings | Only what the e-mail shows (usually price, type, area, link); one alert per search | stub; to build on the owner's Gmail once ranking is ready (owner decision 2026-12-09) |
| **C. Properati historical dataset** (Kaggle `co_properties.csv`, BigQuery `properati-data-public`) | ~1,000,000 Colombian listings 2020-07 … 2021-08 with coordinates: baseline prices per zone | Old (2020–21); licence shown as "Unknown" on Kaggle (earlier CC BY 3.0) | stub; needs a free Kaggle account by the owner |
| **D. Written permission / data agreement** (draft letter `/cartas/solicitud_permiso_fincaraiz.md`) | If granted: a low-rate connector or an export | Depends on the portal's answer | letter drafted, owner sends |
| **E. Agreements with local agencies** (Lonja de Propiedad Raíz de Caldas) | Their full inventory via export or their CRM API (Wasi API needs the agency's own token, Plan Pro) | Needs relationships; each agency decides | proposed |
| **F. Assisted browsing in the owner's browser** (Claude in Chrome / built-in browser, at the owner's request, page by page) | Reading pages the owner asks for, for a specific analysis (as done for the Speletia comparables) | Not a crawler: no scheduled or bulk navigation on portals whose terms forbid bots | available on request |

Not recommended or not possible: Mercado Libre and Facebook Marketplace (closed APIs / terms
require written permission), Ciencuadras automation (terms forbid scraping; route A or manual
only), Habi and La Haus (no relevant Manizales supply).

## 3. Auction notices (Rama Judicial) — built

See the module docstring of `adapters/co_manizales/auctions/rama_judicial.py` and
`docs/SOURCES.md` (`rj_pubproc`). Summary: the portal list (Caldas, type "Remates", 504
publications since 2024-05-14, Manizales 167) → each publication's PDFs → text with `pypdf`;
the Oficina de Ejecución Civil Municipal de Manizales publishes one rolling index whose rows
link to each notice PDF on the office's OneDrive, whose robots.txt disallows bots: those notices are
listed for manual download into `data/avisos_manual/` (read by `--source avisos_manual`). Scanned PDFs
and files that are not PDF go to a manual queue (`inbox/auctions/unreadable_*.json`) instead of being guessed. The
office's case-file viewer requires a personal user and is not automated.
