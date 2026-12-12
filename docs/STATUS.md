# STATUS

**2026-12-11 — Phase 0 in progress (architecture approved by owner).**

Done (verified in a Linux sandbox with PostgreSQL 16.16 + PostGIS 3.4.2):
- Repo layout per CLAUDE.md §8; `pyproject.toml`, ruff, pytest, pre-commit, `.env.example`, `.gitignore`.
- Plugin registry with entry-point discovery; adapter interfaces (Protocols); `co_manizales` and `ae_dubai` (stub) adapters.
- Alembic: `0001` PostGIS + pgcrypto + schema `sig` + append-only `audit_log` (trigger-enforced); `0002` ensures EPSG:9377.
- FastAPI `/health` (reports PostGIS version) and `/registry`.
- `scripts/check.py`: ruff check + format check + pytest → **13 passed** (incl. 3 PostGIS integration tests).
- Sandbox memory at idle: PostgreSQL ≈ 107 MB, API ≈ 82 MB.
- Windows scripts: `scripts/windows/audit.ps1` (read-only), `install.ps1` (winget), `scripts/sql/create_db.sql`, `postgresql.lowram.conf`.

**2026-12-12 — Phase 0 verified on the owner's dev machine (Windows, native, no Docker/WSL).**

Machine (`scripts/windows/audit.ps1`, host `DESKTOP-TB3OOOI`):
- LENOVO 82HU, Windows 11 Home Single Language build 26300 (64-bit).
- AMD Ryzen 7 5700U (8 cores / 16 threads), **15.3 GB RAM** (4.4 GB free at audit time), AMD Radeon integrated GPU.
- Disk C: 455 GB free of 953 GB.
- Resident background load: NordVPN (~770 MB incl. service), Chrome/Edge WebView, Claude app.
- CLAUDE.md §3.2 still describes an 8 GB Acer; RAM budget there is now conservative for this machine.

Installed:
- winget (`--source winget`; the msstore source fails TLS on this machine): uv 0.13.15, Python 3.12.10 (user scope), Git 2.56.1.windows.2.
- PostgreSQL 16.16 (EDB, service `postgresql-x64-16`, port 5432) and PostGIS **3.7.0** (OSGeo bundle `postgis-bundle-pg16x64-setup-3.7.0-2.exe`).
  Both installed by the owner by hand: elevation (UAC) requested from the assistant's process is auto-cancelled on this machine.
- Superuser and `sig` role passwords are random and stored only in the local `.env` (gitignored).

Database:
- Low-RAM settings applied with `ALTER SYSTEM` (from `scripts/sql/postgresql.lowram.conf`, scaled to 15.3 GB):
  shared_buffers 960MB, work_mem 16MB, maintenance_work_mem 128MB, effective_cache_size 3GB, max_connections 20,
  max_parallel_workers_per_gather 1, max_worker_processes 4, max_wal_size 512MB, wal_buffers 8MB.
  Reloadable ones are live; **shared_buffers, max_connections, max_worker_processes, wal_buffers wait for a service restart** (needs admin, or a PC reboot).
- `scripts/sql/create_db.sql` applied (role `sig`, db `sig_invest`, postgis + pgcrypto); `alembic upgrade head` OK.

Checks:
- `scripts/check.py` with `SIG_TEST_DATABASE_URL` set: ruff OK, **13 passed, 0 skipped**.
- Fixed on Windows: `SIG_ACTIVE_MARKETS=co_manizales` from `.env.example` crashed `Settings()` (list fields were JSON-decoded); now comma-separated.
- `GET /health` → `{"version":"0.1.0","markets":["co_manizales"],"database":{"ok":true,"postgis":"3.7 USE_GEOS=1 USE_PROJ=1 USE_STATS=1"}}`.
- Idle RAM (working set): API (uvicorn) ≈ 95 MB; PostgreSQL 8 processes ≈ 125 MB (before restart).
- After the owner rebooted (2026-12-12): all low-RAM settings live (shared_buffers 960MB, max_connections 20,
  max_worker_processes 4, wal_buffers 8MB); PostgreSQL idle ≈ 137 MB working set (7 processes).

Network findings (probe from Colombia, 2026-12-12, responses kept under `data/probe/`, gitignored):
- **Avast Web Shield intercepts TLS** (issuer "Avast Web/Mail Shield Root"). Tools using their own CA bundle (uv, httpx/certifi) fail with `CERTIFICATE_VERIFY_FAILED`;
  uv works with `--system-certs`. Collectors will need the OS trust store (e.g. `truststore`) — to do in Phase 1.
- `sigmzl.manizales.gov.co/wadmzl/...` → **HTTP 404** for every path tested (layers, query, folder listing).
- `sig.manizales.gov.co/wadmzl/...` (same paths) → works:
  - `2020_consulta_POT_urbano_web_v10_2/MapServer/layers?f=pjson` → 200, 2.6 MB (ArcGIS Server 11.4).
  - `.../MapServer/192/query?...&f=json` → 200, 3.3 KB (fields incl. TRATAMIENT, NORMATIVA, NOR_USO_SU).
  - `2020_consulta_POT_rural_web_v10_2/MapServer/35/query?...&outSR=4326&f=geojson` → 200, 256 KB, MultiPolygon in EPSG:4326.
- `https://www.lapatria.com/robots.txt` → 200, 2.1 KB.

Pending
- Switch POT sources to host `sig.manizales.gov.co` (docs/SOURCES.md updated; ARCHITECTURE F1 still says sigmzl).
- GitHub private repo `juanmigrey7/sig-invest`: owner to create it (cannot be created from the assistant's environment) and connect it.
- Validation case: father's lot in Alto del Perro (Speletia); needs matrícula or cadastral code.
- Remaining municipal SIG URLs from `/research/VERIFICAR_URLS_POT.md` (3 POT endpoints above now verified from Colombia).
