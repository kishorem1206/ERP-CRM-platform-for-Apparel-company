"""The document behind each stock movement: its number and its page in the app.

A movement stores only reference_type + reference_id; this turns them into
"GRN00001" with a link, for the Transaction Log and its exports."""
from uuid import UUID

from sqlalchemy import text

# reference_type -> (SQL giving id, number for the ids, app link pattern or None)
_LOOKUPS: dict[str, tuple[str, str | None]] = {
    "purchase_entry": ("SELECT id, entry_number FROM purchase_entries WHERE id = ANY(:ids)", "/purchase/grn/{id}"),
    "delivery": ("SELECT id, delivery_number FROM deliveries WHERE id = ANY(:ids)", "/sales/deliveries/{id}"),
    "sales_return": ("SELECT id, return_number FROM sales_returns WHERE id = ANY(:ids)", "/sales/returns/{id}"),
    "lot": ("SELECT id, lot_number FROM inventory_lots WHERE id = ANY(:ids)", "/inventory/lots/{id}"),
    "fabric_dyeing": ("SELECT id, dyeing_number FROM fabric_dyeings WHERE id = ANY(:ids)", "/inventory/dyeing"),
    "fabric_production": ("SELECT id, production_number FROM fabric_productions WHERE id = ANY(:ids)", "/production/fabric-production/{id}"),
    "fabric_production_return": ("SELECT id, production_number FROM fabric_productions WHERE id = ANY(:ids)", "/production/fabric-production/{id}"),
    "material_issue": ("SELECT id, issue_number FROM material_issues WHERE id = ANY(:ids)", "/production/mis/{id}"),
    # A return is booked against the issue line; link to its issue.
    "mis_return": ("SELECT i.id, m.issue_number, m.id FROM material_issue_items i "
                   "JOIN material_issues m ON m.id = i.material_issue_id WHERE i.id = ANY(:ids)", "/production/mis/{id}"),
    "production_output": ("SELECT id, output_number FROM production_outputs WHERE id = ANY(:ids)", "/production/outputs/{id}"),
    "retail_invoice": ("SELECT id, invoice_number FROM retail_invoices WHERE id = ANY(:ids)", "/sales/retail/invoices/{id}"),
    "retail_invoice_cancel": ("SELECT id, invoice_number FROM retail_invoices WHERE id = ANY(:ids)", "/sales/retail/invoices/{id}"),
    "retail_return": ("SELECT id, return_number FROM retail_returns WHERE id = ANY(:ids)", "/sales/retail/returns/{id}"),
}


async def attach_references(db, rows) -> None:
    """Fill reference_number / reference_link on TransactionOut rows."""
    wanted: dict[str, set[UUID]] = {}
    for r in rows:
        if r.reference_id and r.reference_type in _LOOKUPS:
            wanted.setdefault(r.reference_type, set()).add(r.reference_id)
    found: dict[tuple[str, UUID], tuple[str, str | None]] = {}
    for kind, ids in wanted.items():
        sql, link = _LOOKUPS[kind]
        for row in (await db.execute(text(sql), {"ids": list(ids)})).all():
            target = row[2] if len(row) > 2 else row[0]
            found[(kind, row[0])] = (row[1], link.format(id=target) if link else None)
    for r in rows:
        hit = found.get((r.reference_type, r.reference_id)) if r.reference_id else None
        if hit:
            r.reference_number, r.reference_link = hit
