"""Read-only SKU and style-name health report for one database.

Lists, per company, anything that breaks the rule "every stockable unit has
one SKU, and every style makes one finished good":
  * blank or duplicate product codes / variant SKUs;
  * variant SKUs that no longer match their product, part, size, dia and
    colour (e.g. a size renamed before renames refreshed SKUs);
  * styles with no product, or linked to a product that is not a finished good;
  * finished goods with no style;
  * styles whose name differs from their product's.

Changes nothing: the whole run is one READ ONLY transaction.

Local:      docker compose exec backend python scripts/sku_check.py
Production: DATABASE_URL="$(neonctl connection-string production --project-id …)" \\
            docker compose run --rm --no-deps -T -e DATABASE_URL -e PYTHONPATH=/app \\
            backend python scripts/sku_check.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from collections import defaultdict
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import normalize_database_url  # noqa: E402
from app.services.sku import format_sku  # noqa: E402

CHECKS = {
    "Products with a blank SKU (code)": """
        SELECT c.name, p.name FROM products p JOIN companies c ON c.id = p.company_id
        WHERE p.deleted_at IS NULL AND coalesce(trim(p.code), '') = ''""",
    "Product SKUs (codes) used twice": """
        SELECT c.name, string_agg(p.name, ' / ') || ' — ' || min(p.code) FROM products p JOIN companies c ON c.id = p.company_id
        WHERE p.deleted_at IS NULL GROUP BY c.name, p.company_id, lower(p.code) HAVING count(*) > 1""",
    "Variant SKUs that are blank": """
        SELECT c.name, p.name FROM product_variants v JOIN products p ON p.id = v.product_id
        JOIN companies c ON c.id = p.company_id WHERE coalesce(trim(v.sku), '') = ''""",
    "Variant SKUs used twice": """
        SELECT c.name, min(v.sku) || ' (' || count(*) || ' variants)' FROM product_variants v
        JOIN products p ON p.id = v.product_id JOIN companies c ON c.id = p.company_id
        GROUP BY c.name, p.company_id, lower(v.sku) HAVING count(*) > 1""",
    "Styles with no product": """
        SELECT c.name, coalesce(nullif(s.code, ''), '(no code)') || ' · ' || s.name FROM styles s
        JOIN companies c ON c.id = s.company_id WHERE s.product_id IS NULL""",
    "Styles linked to a product that is not a finished good": """
        SELECT c.name, coalesce(nullif(s.code, ''), '(no code)') || ' · ' || s.name || ' → ' || p.code || ' (' || p.product_type || ')'
        FROM styles s JOIN products p ON p.id = s.product_id JOIN companies c ON c.id = s.company_id
        WHERE p.product_type <> 'finished_good'""",
    "Finished goods with no style": """
        SELECT c.name, p.code || ' · ' || p.name FROM products p JOIN companies c ON c.id = p.company_id
        WHERE p.product_type = 'finished_good' AND p.deleted_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM styles s WHERE s.product_id = p.id)""",
    "Styles whose name differs from their product's": """
        SELECT c.name, s.name || ' ≠ ' || p.name FROM styles s JOIN products p ON p.id = s.product_id
        JOIN companies c ON c.id = s.company_id
        WHERE p.product_type = 'finished_good' AND lower(trim(s.name)) <> lower(trim(p.name))""",
}


async def _drifted_skus(conn: AsyncConnection) -> list[tuple[str, str]]:
    rows = await conn.execute(text("""
        SELECT c.name AS company, p.name AS product, v.sku, sp.name AS part, z.name AS size, v.dia, k.name AS colour
        FROM product_variants v JOIN products p ON p.id = v.product_id JOIN companies c ON c.id = p.company_id
        LEFT JOIN style_parts sp ON sp.id = v.style_part_id LEFT JOIN sizes z ON z.id = v.size_id
        LEFT JOIN colours k ON k.id = v.colour_id"""))
    out = []
    for r in rows:
        expected = format_sku(r.product, part=r.part, size=r.size, dia=r.dia, colour=r.colour)
        if r.sku != expected:
            out.append((r.company, f"{r.sku} → should be {expected}"))
    return out


async def run(conn: AsyncConnection) -> int:
    await conn.execute(text("SET TRANSACTION READ ONLY"))
    problems = 0
    results = {title: [tuple(r) for r in await conn.execute(text(sql))] for title, sql in CHECKS.items()}
    results["Variant SKUs that don't match their product / size / colour"] = await _drifted_skus(conn)
    for title, rows in results.items():
        print(f"\n== {title}: {len(rows)}")
        by_company = defaultdict(list)
        for company, detail in rows:
            by_company[company].append(detail)
        for company, details in sorted(by_company.items()):
            for d in sorted(details):
                print(f"   [{company}] {d}")
        problems += len(rows)
    counts = (await conn.execute(text(
        "SELECT (SELECT count(*) FROM products WHERE deleted_at IS NULL), (SELECT count(*) FROM product_variants), "
        "(SELECT count(*) FROM styles)"))).one()
    print(f"\n{counts[0]} products, {counts[1]} variants, {counts[2]} styles; {problems} findings. Nothing was changed.")
    return problems


async def main() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        sys.exit("DATABASE_URL is not set")
    url = normalize_database_url(url)
    print("Database host:", urlsplit(url.replace("+asyncpg", "")).hostname)
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            async with conn.begin():
                await run(conn)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
