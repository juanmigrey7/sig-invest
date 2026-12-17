# SOURCES — Source registry (Manizales pilot)

Evidence: research reports in project files `/research/R1..R4` (2026-12-09). "Verified" means seen by the research chat (live or indexed); nothing here has yet been fetched by our own code. Column `Owner decision` records the owner's call on how aggressive to be (CLAUDE.md §3.3).

| id | Name | URL / endpoint | Route | Reliability | Effort | Terms / robots | Risk | Status | Owner decision |
|---|---|---|---|---|---|---|---|---|---|
| mzl_pot_urbano | POT urban (Acuerdo 0958/2017) | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer | ArcGIS REST /query | Medium | Low | No licence declared; robots UNVERIFIED | Low | Verified 2026-12-12 from Colombia (layers, query, GeoJSON 200); `sigmzl.` host returns 404 | — |
| mzl_pot_rural | POT rural | …/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer | ArcGIS REST | Medium | Low | idem | Low | idem | — |
| mzl_parcels | Municipal parcel layers (urban layer 10, rural 2022 layer 1, CODIGO_POSTAL 3–4) | …/wadmzl/rest/services/… | ArcGIS REST, owner fields excluded | Medium | Low | idem; contains personal data upstream | Medium | idem | — |
| mzl_hub | Alcaldía ArcGIS Hub | https://geodata-manizales-sigalcmzl.opendata.arcgis.com/ | download | Medium | Low | "No License Provided" | Low | metadata verified | — |
| corpocaldas | EEP 2026 + POMCAS | https://swappweb.corpocaldas.gov.co/waserver/rest/services/ | ArcGIS REST | Medium | Low | none declared | Low | indexed only | — |
| dane_mgn | DANE MGN 2025 (blocks) | https://geoportal.dane.gov.co/ | file download | High | Low | UNVERIFIED | Low | indexed | — |
| basemap | Protomaps PMTiles extract / OpenFreeMap | https://maps.protomaps.com/builds , https://tiles.openfreemap.org/styles/liberty | local file / style URL | High | Low | ODbL attribution | Low | indexed | — |
| lp_edictos | La Patria edictos (auctions) | https://www.lapatria.com/edictos (index, `?page=n`) → `/edictos/informacion-legal-{id}` | weekly HTML + rule/regex extractor (`adapters/co_manizales/auctions`) | High | Low | robots.txt checked 2026-12-13: `/edictos` allowed (only admin/search/user paths disallowed); footer reserves reproduction rights → only facts extracted, pages cached privately, never republished | Medium | **in production locally** since 2026-12-13: 13 Sunday issues (2026-09-20 … 12-13), 80 notices | weekly automatic, low rate, no personal data (2026-12-09) |
| rj_pubproc | Rama Judicial Publicaciones Procesales (auctions, official) | https://publicacionesprocesales.ramajudicial.gov.co/web/publicaciones-procesales/inicio (portlet `filterStructures`, `idStructure=6098997` Remates, `idDepto=17`) → detail `articleId` → PDFs; OECM notices on `etbcsj-my.sharepoint.com` anonymous links | HTML list + PDF text (`pypdf`), `adapters/co_manizales/auctions/rama_judicial.py` | High | Medium | robots.txt (2026-12-14): portal `Disallow:` empty (all allowed); SharePoint has no robots.txt (404). Official public notices | Low | **built 2026-12-14**, tested with a mocked portal; first live run pending on the Lenovo (cloud cannot reach the hosts). Caldas: 504 Remates publications since 2024-05-14, Manizales 167 | primary auction source (owner, 2026-12-14) |
| sae_cisa_dian | SAE, CISA, DIAN remates, El Martillo, Alcaldía EBE sales | see R2 | later | Low–Med | Med–High | UNVERIFIED | Low | partial | — |
| fincaraiz | Fincaraíz | https://www.fincaraiz.com.co/venta/{type}/manizales/caldas | SSR HTML/JSON-LD (not built) | High | Low | robots.txt (read 2026-12-13): `/venta/...` allowed for generic agents; **Terms (`/informacion#terminos-y-condiciones`, read 2026-12-13) forbid scraping, bots, crawlers and mass data extraction** | High if automated | **automation blocked by site terms; permission request pending; manual import active** (2026-12-13) | no automated crawler until Fincaraíz gives written permission; manual CSV import is the route |
| oecm_expedientes | Oficina de Ejecución Civil Municipal de Manizales — case files for auction | https://manizales.ramajudicial.gov.co/publicaciones/ (was http://190.217.24.112/publicaciones/) | — | — | — | login with a user issued by the office on request | Medium (personal data in case files) | verified 2026-12-14: redirects to login | not automated; owner may request a user and consult manually |
| listing_bookmarklet | "Copiar anuncio a SIG" bookmarklet | `viewer/tools/bookmarklet.html` | owner-triggered, one page he opened → `manual.csv` row | Medium | Low | manual consultation by a person; reads only the open page | Low | built 2026-12-14 | — |
| email_alerts | Fincaraíz / Properati / Metrocuadrado saved searches | IMAP on a dedicated free mailbox | email parsing | Medium | Low | user-initiated alerts | Low | features seen | proposed |
| properati_dump | Properati historical (co_properties, 2020–21) | Kaggle / BigQuery public dataset | one-off import | High | Low | open dataset (licence UNVERIFIED) | Low | indexed | proposed |
| ciencuadras | Ciencuadras | https://www.ciencuadras.com | manual only | — | — | ToS forbids scraping | High if automated | verified ToS | manual |
| secop2 | SECOP II contracts / processes | https://www.datos.gov.co/resource/jbjy-vk9h.json , p6dx-8zbt | Socrata SoQL | High | Low | open data | Low | IDs verified, columns UNVERIFIED | — |
| curadurias | Curaduría 1 & 2 Manizales | https://curadorunomanizales.com/ , https://www.curaduria2manizales.com/ | HTML + PDF | Medium | Medium | UNVERIFIED | Low | Cur. 2 verified | — |
| alcaldia_news | Centro de Información Alcaldía | https://centrodeinformacion.manizales.gov.co/ | RSS (UNVERIFIED) / HTML | Medium | Low | UNVERIFIED | Low | verified site | — |
| press | La Patria, Eje21, Google News RSS | see R4 | RSS / HTML | Medium | Low | UNVERIFIED | Low | partial | — |
| dane_ipvn / icoced / elic | DANE indices | dane.gov.co | XLSX download | High | Low | DANE terms UNVERIFIED | Low | verified | — |
| igac_tx | IGAC registry transactions 2015–2023 | https://www.datos.gov.co/…/7y2j-43cv | Socrata | Medium | Low | UNVERIFIED | Low | Manizales rows UNVERIFIED | — |
| mzl_cad_addresses | Catastro MASORA table 6 (address `direccion`, `barrio` code) | …/2022_WEB/2022_consulta_catas_urbano_web_NEW/MapServer/6 | ArcGIS REST, non-personal fields only | Medium | Low | idem municipal ArcGIS | Low | ingested 2026-12-13: 183,533 rows, 170,529 joined to parcels; `barrio` is a numeric code, not a name | — |
| dane_divipola | DANE DIVIPOLA municipal seat points (Caldas) | https://www.datos.gov.co/resource/gdxc-w37w.json?cod_dpto=17 | Socrata JSON, one-off, shipped as `adapters/co_manizales/reference/caldas_municipalities.json` | High | Low | open data | Low | verified 2026-12-13 (27 municipalities) | — |
| manual_listings | Listings copied by the owner from portals | `data/listings/manual.csv` (template `adapters/co_manizales/listings/manual_template.csv`) | manual CSV import | High | Low (owner's time) | manual consultation by a person | Low | **active** 2026-12-13 (empty until the owner fills it) | — |
| coordenada_urbana | Camacol Coordenada Urbana / Analítika | — | Excel file-drop (stub) | — | — | paid | — | stub only | last phase |

## Manizales municipal ArcGIS layer catalogue (ingested 2026-12-12)

Root: https://sig.manizales.gov.co/wadmzl/rest/services (ArcGIS Server 11.4, maxRecordCount 2000, slow: ~1-60 s per query). Route: polite sequential REST queries with outSR=4326, explicit non-personal field allow-lists (`adapters/co_manizales/layers.yaml`), local cache in `data/raw/arcgis`. Owner fields exist upstream and are never requested. Regenerate with `python scripts/layer_report.py`.

| key | title | plan | layer URL | geometry | records | loaded | retrieved (COT) |
|---|---|---|---|---|---|---|---|
| `mzl.r.municipal_boundary` | Límite municipal | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/26 | Polygon | 1 | 1 | 2026-12-12 18:42 |
| `mzl.u.perimeter` | Perímetro urbano | U-2 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/5 | Polygon | 3 | 3 | 2026-12-12 18:41 |
| `mzl.r.expansion_aurora` | Sector La Aurora (plan parcial, Decreto 0289 de 2015) | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/31 | Polygon | 1 | 1 | 2026-12-12 18:42 |
| `mzl.r.expansion_km41` | Suelo de expansión Km 41 | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/30 | Polygon | 1 | 1 | 2026-12-12 18:42 |
| `mzl.r.expansion_occidental` | Suelo de expansión occidental (La Palma) | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/32 | Polygon | 1 | 1 | 2026-12-12 18:42 |
| `mzl.r.expansion_rosario` | Suelo de expansión El Rosario | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/33 | Polygon | 1 | 1 | 2026-12-12 18:42 |
| `mzl.r.suburban` | Suelo suburbano propuesto | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/35 | Polygon | 2 | 2 | 2026-12-12 18:42 |
| `mzl.r.suburban_centralities` | Centralidades suburbanas La Manuela y Tres Puertas | G-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/34 | Polygon | 2 | 2 | 2026-12-12 18:42 |
| `mzl.r.stream_protection_30m` | Faja mínima de protección de corrientes (30 m) | R-2 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/64 | Polygon | 8497 | 8497 | 2026-12-12 18:48 |
| `mzl.u.hydraulic_protection` | Zona de protección hidráulica (zonas) | U-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/20 | Polygon | 123 | 123 | 2026-12-12 18:41 |
| `mzl.u.hydraulic_protection_buffer` | Zona de protección hidráulica (franjas) | U-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/19 | Polygon | 123 | 123 | 2026-12-12 18:42 |
| `mzl.r.flood_high` | Amenaza alta por inundación rural | R-14 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/137 | Polygon | 4 | 4 | 2026-12-12 19:01 |
| `mzl.r.flood_medium` | Amenaza media por inundación rural | R-14 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/138 | Polygon | 12 | 12 | 2026-12-12 19:01 |
| `mzl.r.landslide_risk` | Riesgo por deslizamiento rural (indicativo) | R-12 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/126 | Polygon | 53154 | 53154 | 2026-12-12 18:56 |
| `mzl.r.landslide_susceptibility` | Susceptibilidad por deslizamiento rural | R-9 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/114 | Polygon | 53154 | 53154 | 2026-12-12 19:00 |
| `mzl.r.rosario_landslide_hazard` | Amenaza por deslizamiento – suelo de expansión El Rosario | U4-A | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_rural_web_v10_2/MapServer/160 | Polygon | 8 | 8 | 2026-12-12 19:01 |
| `mzl.u.atg` | Áreas con tratamiento geotécnico (ATG) | D-1 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/15 | Polygon | 959 | 959 | 2026-12-12 18:41 |
| `mzl.u.flood_geologic_setback` | Inundación – retiro geológico (afectación factible) | U-8 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/54 | Polygon | 111 | 111 | 2026-12-12 18:42 |
| `mzl.u.flood_hydrologic_setback` | Inundación – retiro hidrológico TR100 (área virtualmente afectada) | U-8 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/53 | Polygon | 16 | 16 | 2026-12-12 18:42 |
| `mzl.u.landslide_hazard` | Amenaza por deslizamiento urbano (raster) | U-4 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/36 |  |  | catalogued only |  |
| `mzl.u.landslide_risk` | Riesgo por deslizamiento urbano indicativo (raster) | U-5 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/37 |  |  | catalogued only |  |
| `mzl.u.risk_treatment_adjustments` | Ajustes tratamientos de zonas de alto riesgo (estudios detallados) | U-6 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/39 | Polygon | 364 | 364 | 2026-12-12 18:42 |
| `mzl.u.road_plan` | Red vial arterial urbana | U-13 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/88 | Polyline | 3607 | 3607 | 2026-12-12 18:42 |
| `mzl.u.value_capture_areas` | Participación en plusvalía – áreas para desarrollo | U-33-A | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/198 | Polygon | 15 | 15 | 2026-12-12 18:42 |
| `mzl.u.zoning` | Áreas de actividad, ámbito normativo y tratamiento | U-28 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/190 | Polygon | 313 | 313 | 2026-12-12 18:41 |
| `mzl.u.zoning_u29` | Ámbitos normativos (duplicate of U-28 polygons) | U-29 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/192 |  |  | catalogued only |  |
| `mzl.u.zoning_u30` | Tratamientos urbanísticos (duplicate of U-28 polygons) | U-30 | https://sig.manizales.gov.co/wadmzl/rest/services/20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/194 |  |  | catalogued only |  |
| `parcels` | Límite predial urbano + tabla MASORA | — | 2022_WEB | Polygon | | 82860 | 2026-12-12 19:03 |

Notes: U-4/U-5 urban landslide hazard/risk are rasters (UNVERIFIED as vectors). `TIPOVIAPOT` codes 0-4 of U-13 have no published legend (UNVERIFIED). 83,133 parcel features upstream -> 82,860 unique NPNs stored (33 without NPN/geometry skipped; duplicate-NPN pieces upserted). Matrícula is not published per parcel; it is attached manually as an alias.

## La Patria auction notices: how it works (2026-12-13)

- Route: the index page lists one page per publication day; auction notices are mainly in the **Sunday** issue, section REMATES. Each notice ends with a publication code (`13-XII-26-H133914`) used to cut the section into notices.
- Politeness: `core/harvest/web.py` `PoliteFetcher` — robots.txt checked, ≥ 10 s between requests, honest User-Agent, every page cached in `data/raw/web/` (gitignored), stops on 403/429/captcha. A weekly run is 2 index pages + 1 issue page.
- Extraction: rule-based (`extract.py`). Base % and base value are taken from the notice; a value computed from % × appraisal is stored as `estimated`. Notices with missing/doubtful fields go to `sig.review_item` and to `inbox/auctions/*.json` (assisted extraction).
- Personal data: names/IDs of natural persons are never stored; plaintiff and sequestration agent are kept only when they are legal entities; stored notice text is redacted (IDs, phones, personal e-mails, name runs, boundary descriptions with neighbours' names).
- Measured accuracy (2026-12-13): 10 held-out notices, 121 fields checked by reading the original text: 117 correct (96.7 %); 7/10 notices fully correct. Small sample, checked by the assistant, not by a person.
- Location: matrícula → parcel (only manual aliases exist), cadastral code → parcel, address → cadastral address (exact, then same block face), else municipal seat point (confidence 0.2).

## Fincaraíz: robots.txt and terms check (2026-12-13)

- robots.txt (`https://www.fincaraiz.com.co/robots.txt`, 3,902 lines): a long list of named bad bots is fully blocked; for `User-agent: *` only admin/app paths and listing URLs containing `-y-` are disallowed, so `/venta/{type}/manizales/caldas` is allowed by robots.txt.
- Terms and conditions (served from the page `https://www.fincaraiz.com.co/informacion`, section "Términos y Condiciones"; text is in the page's JS bundle): among the user obligations, "Abstenerse de realizar actividades de scraping, bots, crawlers, extracción masiva de datos…", and section 14 says the portal's databases may not be reproduced or exploited without written authorisation.
- Status (2026-12-13): **automation blocked by site terms; permission request pending; manual import active.** No automated crawler will be built or run, whatever option is chosen, until Fincaraíz gives written permission.
- Background: per the brief and CLAUDE.md §3.3, the automated connector was **not built**. Options for the owner: (a) keep Fincaraíz manual only (he copies facts of listings he finds into `data/listings/manual.csv`, imported by `python -m core.listings.cli import --market co_manizales`); (b) e-mail alerts from saved searches (user-initiated, later step); (c) ask Fincaraíz for written permission / a data agreement; (d) accept the risk and run a very low-rate crawler (not recommended).
- Raw copies kept privately in `data/raw/fincaraiz_terms/` (gitignored).

## Context layers for zone scoring (catalogued 2026-12-14, first ingest pending on the owner's machine)

Same server and rules as the catalogue above. Only the object id (and, for land values, the zone code and value per year) is requested; geometry is used for counts and distances. Field lists are minimal and must be confirmed against each layer's `?f=json` before the first ingest (UNVERIFIED until then).

| key | what | path | used for |
|---|---|---|---|
| `mzl.ctx.land_value_zones` | Zonas homogéneas económicas, valor catastral del suelo por m² 2022-2026 (MASORA) | `PLANEACION/AEPE_MASORA_m2_ZonasHomogeneasEconomicas/MapServer/0` | Market level (2026) and momentum (2022→2026). Fiscal value, not market value |
| `mzl.ctx.licensing_2023` | Actuaciones de curadurías (reporte 8-ago-2023) | `Hosted/REPORTE_ACTUACIONES_CURADURIAS_08ago2023/FeatureServer/0` | Developer activity within 500 m |
| `mzl.ctx.public_works_2025` | Proyectos de la Alcaldía (15-may-2025) | `Hosted/PROYECTOS_ALCALDIA_DE_MANIZALES_15may2025/FeatureServer/0` | Public works within 1 km |
| `mzl.ctx.equipment` | Equipamientos colectivos existentes (POT) | `20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/84` | Services within 500 m |
| `mzl.ctx.equipment_proposed` | Equipamientos propuestos (POT) | `20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/85` | Planned services within 1 km |
| `mzl.ctx.cable` | Cable aéreo | `20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/131` | Distance to the cable |

Paths come from the live queries of the validation-lot analysis (2026-12-12/13, `lotes/METODO_ANALISIS_LOTE.md`).

## Area analysis: live context queries (2026-12-13)

`adapters/co_manizales/site_context.yaml` lists the municipal ArcGIS layers queried for a drawn area (polygon simplified to ≤ 150 vertices, `returnCountOnly` except the land-value zone): cadastral land value (`PLANEACION/AEPE_MASORA_m2_ZonasHomogeneasEconomicas/MapServer/0`, fields `codigo_zona_geoeconomica`, `valor_metro_2026`), value capture 2022, Alcaldía projects (May 2025) and curaduría actions (Aug 2023) within 1 km, POT equipment (84/85), water/sewer networks (140/145) within 80 m, cable (131) within 500 m. Paths come from the manual analysis of 2026-12-12/13; they are reachable only from Colombia (owner's machine). Same polite client as the harvester (cache, ≥ 1 s, stop on 403/429). Slope raster D-2B (`20_WEB/2020_consulta_POT_urbano_web_v10_2/MapServer/230`) is sampled like U-4/U-5. Orthophoto 2021 tiles (`Ortofotomapas/2020_ORTOFOLIDAR_2021/MapServer/export`) are requested by the owner's browser only while the layer is switched on.

## Rama Judicial Publicaciones Procesales: route check (2026-12-14)

- Explored from the owner's Chrome in Colombia (the cloud sandbox gets a proxy refusal for this host; `190.217.24.112` did not load).
- List: Liferay portlet, server-rendered `div.efecto` cards; a plain GET with portlet parameters returns them (`action=filterStructures`, `idStructure=6098997`, `idDepto`, `idMuni`, `cur`, `delta=50`). `action=busqueda` with `idDespacho` also works for one court.
- Detail: `jspPage=/META-INF/resources/detail.jsp&articleId=<id>`; documents at `/documents/<group>/<folder>/<name>.pdf/<uuid>` and `/c/document_library/get_file?uuid=..&groupId=..`.
- OECM (despacho 170014303000) keeps one rolling "REMATES" publication (articleId 187162765 on 2026-12-02) whose PDF (`1202-Remates.pdf`, Word, text layer) lists auction date + radicado and links each notice on OneDrive (`ofejcmma_cendoj_ramajudicial_gov_co`, files `MMDD-<radicado>.pdf`). On 2026-12-14 it listed December 2026 and January 2027 auctions (houses and two vehicles).
- Other courts attach their own notice PDFs; at least one (Juzgado 5 Civil del Circuito) looked image-based → manual queue until OCR is added.
- Verified 2026-12-14 (first live run): `etbcsj-my.sharepoint.com/robots.txt` is `User-Agent: * / Disallow: /`. The OneDrive notices are therefore never downloaded by code. Each one is listed in `inbox/auctions/unreadable_rj_pubproc_<date>.json` with radicado, auction date and `save_as` (`MMDD-<radicado>.pdf`); the owner downloads it in a browser into `data/avisos_manual/` and runs `--source avisos_manual` (source id `rj_avisos_manual`: local PDF parsing only, files moved to `procesados/` after storage). Some portal PDFs are AES-encrypted (`cryptography` needed by `pypdf`). Portal guide PDFs ("ABC del Ciudadano") are attached to many publications: documents with no auction wording and no radicado/appraisal/date are skipped (`skipped_not_notice`).
- Personal data: notices name natural-person parties with ID numbers and the sequestration agent's phone/e-mail. Raw PDFs stay in the local cache (`data/raw/web/`, gitignored); records keep only company plaintiffs/agents and redacted text.

## Topographic survey of the Speletia lot (owner-provided, 2026-12-14)

- File: `SPELETTIA TOPOGRAFIA COMPLETA 2018.dwg` (AutoCAD 2000, 3.2 MB) given by the owner; private copy in `data/spelettia/` (gitignored). Title block: "Lote El Trébol", Av. Alberto Mendoza Hoyos, planimetric + altimetric survey, March 2010, updates July and October 2018, scale 1:500.
- Converted with LibreDWG `dwg2dxf` (2,674 objects fixed by ezdxf's recover, 0 errors). Content used: TIN lines (`SRF-VIEW`, 3,123 unique 3D points, z 2,088–2,154 m), contours every 1 m (`CURVA1/2 OCTUBRE 1-2018`, 146 polylines), hatched lot `ACHURADO LOTE` (7,763.4 m²), labels. Civil 3D point objects (proxy entities) are not readable and not needed.
- CRS EPSG:6256 (Manizales urban grid). Surveyed lot vs cadastral parcel 0430-0001 (13,003 m²): overlap ≈ 7,138 m²; the drawing places the boundary further west. **Which boundary is legal is UNVERIFIED** (owner asked; needs deed / certificado de tradición).
- Market evidence for the evaluator: `data/spelettia/market_evidence.yaml` (asking prices from public portal pages and national sector news, each with URL and date; manual web search, no scraping).
