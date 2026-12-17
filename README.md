# SIG Invest — Geospatial Real Estate Opportunity Engine

Private, local tool that finds undervalued properties and zones likely to appreciate by crossing
zoning (POT), distressed and open-market supply, and infrastructure catalysts.
Pilot market: **Manizales, Colombia**. Architecture: market-agnostic `core/` + one folder per market in `adapters/`.

- Rules for contributors (human or AI): [`CLAUDE.md`](CLAUDE.md)
- Design: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Sources: [`docs/SOURCES.md`](docs/SOURCES.md)
- Decisions: [`docs/DECISIONS.md`](docs/DECISIONS.md) · Status: [`docs/STATUS.md`](docs/STATUS.md)
- Phase plan: [`prompts/PHASES.md`](prompts/PHASES.md)

## Requirements
- Windows 10/11 (native, no Docker), Python 3.11+, Git, PostgreSQL 16 + PostGIS 3.
- Everything is free/open source. Budget: USD 0.

## Developer setup
```powershell
# 1. Check the machine (read-only)
powershell -ExecutionPolicy Bypass -File scripts\windows\audit.ps1

# 2. Install missing tools (Python, Git, PostgreSQL) via winget
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1

# 3. Project environment
uv venv .venv
uv pip install -e ".[dev]"
copy .env.example .env   # then edit SIG_DATABASE_URL

# 4. Database
psql -U postgres -f scripts\sql\create_db.sql
.venv\Scripts\alembic upgrade head

# 5. Checks (lint + tests)
.venv\Scripts\python scripts\check.py
```
PostgreSQL low-memory settings: [`scripts/sql/postgresql.lowram.conf`](scripts/sql/postgresql.lowram.conf).

## Layout
```
core/       market-agnostic engine (registry, interfaces, db, api, ...)
adapters/   co_manizales/ (pilot), ae_dubai/ (stub)
agents/     catalyst watchers, review queue (later phases)
viewer/     MapLibre GL JS + deck.gl (Phase 1)
config/     YAML weights and source switches
migrations/ Alembic
docs/ prompts/ tests/ scripts/
inbox/ data/   local only, never committed
```

---

## Guía rápida (español)

**¿Qué es esto?** Una herramienta privada que cruza la normativa del POT, los remates, los anuncios de portales y las obras públicas para encontrar inmuebles subvalorados en Manizales.

**Cómo arrancarlo (Claude lo hace por ti):**
1. `scripts\windows\audit.ps1` revisa tu equipo sin cambiar nada.
2. `scripts\windows\install.ps1` instala Python, Git y PostgreSQL con PostGIS.
3. `scripts\check.py` verifica que todo esté en verde.
4. `uvicorn core.api.app:create_app --factory` arranca el servidor; abre `http://127.0.0.1:8000/health`.

**Arranque en un clic:** doble clic en `scripts\windows\start_sig.cmd` (o en el acceso directo "SIG Invest" del escritorio). Arranca el servidor en una ventana minimizada y abre el mapa en el navegador; si ya estaba encendido, solo abre el mapa. Para apagarlo, cierre la ventana "SIG Invest servidor". Registro en `data\logs\api.log`.

**Explorar zonas:** abre `http://127.0.0.1:8000/?zonas=1`. El mapa pinta cada zona de unos 6 ha de rojo (poco atractiva) a verde (muy atractiva) según el perfil que elijas (desarrollar, valorización, renta, remates). Mueve los deslizadores para cambiar la importancia de cada pilar y haz clic en una zona para ver su ficha. Para recalcular con datos nuevos: `python -m core.zones.cli build --market co_manizales`.

**Reglas importantes:** el archivo `.env` (contraseñas) y las carpetas `data/` e `inbox/` nunca se suben a GitHub. Los datos personales (propietarios, demandados) no se guardan.
