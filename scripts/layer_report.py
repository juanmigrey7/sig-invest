"""Print the ingested layer catalogue as a Markdown table (for docs/SOURCES.md).

Usage: .venv\\Scripts\\python scripts\\layer_report.py [market]
"""

from __future__ import annotations

import sys

from sqlalchemy import text

from core.db.session import get_engine

SQL = text(
    """
    SELECT l.key, l.title, l.plan_code, l.service_url, l.geometry_type, l.ingested,
           l.record_count, to_char(l.retrieved_at AT TIME ZONE 'America/Bogota',
           'YYYY-MM-DD HH24:MI') AS retrieved, l.note,
           (SELECT count(*) FROM sig.zoning_rule z WHERE z.layer_key = l.key) AS loaded
    FROM sig.layer l WHERE l.market = :m ORDER BY l.theme, l.key
    """
)


def main() -> int:
    """Print the table."""
    market = sys.argv[1] if len(sys.argv) > 1 else "co_manizales"
    print("| key | title | plan | layer URL | geometry | records | loaded | retrieved (COT) |")
    print("|---|---|---|---|---|---|---|---|")
    with get_engine().connect() as conn:
        for r in conn.execute(SQL, {"m": market}):
            status = r.loaded if r.ingested else "catalogued only"
            print(
                f"| `{r.key}` | {r.title} | {r.plan_code or ''} | {r.service_url} | "
                f"{(r.geometry_type or '').replace('esriGeometry', '')} | "
                f"{r.record_count if r.record_count is not None else ''} | {status} | "
                f"{r.retrieved or ''} |"
            )
        p = conn.execute(
            text(
                "SELECT count(*), to_char(max(retrieved_at) AT TIME ZONE 'America/Bogota', "
                "'YYYY-MM-DD HH24:MI') FROM sig.parcel WHERE market = :m"
            ),
            {"m": market},
        ).one()
    print(
        f"| `parcels` | Límite predial urbano + tabla MASORA | — | 2022_WEB | Polygon | | "
        f"{p[0]} | {p[1] or ''} |"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
