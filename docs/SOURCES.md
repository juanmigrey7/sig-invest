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
| lp_edictos | La Patria edictos (auctions) | https://www.lapatria.com/edictos/informacion-legal-{id} | weekly HTML + regex | High | Low | meta robots index,follow; robots.txt & ToS UNVERIFIED | Medium | content verified | weekly automatic, low rate, no personal data (2026-12-09) |
| rj_pubproc | Rama Judicial Publicaciones Procesales | https://publicacionesprocesales.ramajudicial.gov.co/ | PDF by uuid | Medium | Medium | UNVERIFIED | Low | partially verified | — |
| sae_cisa_dian | SAE, CISA, DIAN remates, El Martillo, Alcaldía EBE sales | see R2 | later | Low–Med | Med–High | UNVERIFIED | Low | partial | — |
| fincaraiz | Fincaraíz | https://www.fincaraiz.com.co/venta/{type}/manizales/caldas | SSR HTML/JSON-LD, ≤1 req/10 s, daily | High | Low | UNVERIFIED | Medium | verified (listing pages) | proposed, not objected |
| email_alerts | Fincaraíz / Properati / Metrocuadrado saved searches | IMAP on a dedicated free mailbox | email parsing | Medium | Low | user-initiated alerts | Low | features seen | proposed |
| properati_dump | Properati historical (co_properties, 2020–21) | Kaggle / BigQuery public dataset | one-off import | High | Low | open dataset (licence UNVERIFIED) | Low | indexed | proposed |
| ciencuadras | Ciencuadras | https://www.ciencuadras.com | manual only | — | — | ToS forbids scraping | High if automated | verified ToS | manual |
| secop2 | SECOP II contracts / processes | https://www.datos.gov.co/resource/jbjy-vk9h.json , p6dx-8zbt | Socrata SoQL | High | Low | open data | Low | IDs verified, columns UNVERIFIED | — |
| curadurias | Curaduría 1 & 2 Manizales | https://curadorunomanizales.com/ , https://www.curaduria2manizales.com/ | HTML + PDF | Medium | Medium | UNVERIFIED | Low | Cur. 2 verified | — |
| alcaldia_news | Centro de Información Alcaldía | https://centrodeinformacion.manizales.gov.co/ | RSS (UNVERIFIED) / HTML | Medium | Low | UNVERIFIED | Low | verified site | — |
| press | La Patria, Eje21, Google News RSS | see R4 | RSS / HTML | Medium | Low | UNVERIFIED | Low | partial | — |
| dane_ipvn / icoced / elic | DANE indices | dane.gov.co | XLSX download | High | Low | DANE terms UNVERIFIED | Low | verified | — |
| igac_tx | IGAC registry transactions 2015–2023 | https://www.datos.gov.co/…/7y2j-43cv | Socrata | Medium | Low | UNVERIFIED | Low | Manizales rows UNVERIFIED | — |
| coordenada_urbana | Camacol Coordenada Urbana / Analítika | — | Excel file-drop (stub) | — | — | paid | — | stub only | last phase |
