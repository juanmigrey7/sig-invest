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
