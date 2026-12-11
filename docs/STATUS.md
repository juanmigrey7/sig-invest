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

Pending
- Dev machine is a **Lenovo** (not the Acer in CLAUDE.md): audit specs, install tools, run checks there (needs Remote Control on its `Documents\sig-invest` folder).
- GitHub private repo `juanmigrey7/sig-invest`: owner to create it (cannot be created from the assistant's environment) and connect it.
- Validation case: father's lot in Alto del Perro (Speletia); needs matrícula or cadastral code.
- Owner to test the 4 municipal SIG URLs from Colombia (`/research/VERIFICAR_URLS_POT.md`).
