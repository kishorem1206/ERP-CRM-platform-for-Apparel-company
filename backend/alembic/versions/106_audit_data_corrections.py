"""Two data corrections the user approved after the ERP dependency audit (2026-12-22).

DI-1 — two credit notes on paid invoices never lowered a balance
    DEMO-CN-001 (₹50,150, INV/26/0010) and DEMO-CN-002 (₹18,880, INV/26/0011)
    were made on invoices already paid in full, before over-crediting was
    refused. `applied_amount` was left empty, which the app reads as "the whole
    note settled its invoice", yet the invoice balance never moved. The user
    chose to adjust them: `applied_amount` becomes 0, so the whole note is the
    customer's credit on account (shown under "credits" on receivables and
    bill-to-bill, and set against later invoices). Only these two notes, and
    only while they are still in that state; nothing else is touched.

DI-3 — Button 12mm White below zero
    27.78 was issued and 5 received in the Trim Store on 2026-10-10, both
    before stock moved in batches, leaving −22.78 with no batch behind it. The
    user approved correcting it with an adjustment. The app's own adjustment
    would open a new batch of 22.78 that isn't really there, so this adds an
    adjustment with no batch, at the issue's cost, by the user who recorded the
    issue, bringing the unbatched movements back to 0. It acts only where the
    balance and the unbatched movements are both still below zero.

Both are insert/update only and safe to run again (a second run finds nothing).

Revision ID: 106_audit_data_corrections
Revises: 105_master_refs_restrict
"""
from alembic import op

revision = "106_audit_data_corrections"
down_revision = "105_master_refs_restrict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE credit_notes cn
           SET applied_amount = 0,
               notes = CONCAT_WS(E'\\n', NULLIF(cn.notes, ''),
                   'Adjusted 2026-12-22: the invoice was already paid, so the whole note is credit on account.')
          FROM invoices i
         WHERE i.id = cn.invoice_id
           AND (cn.credit_note_number, i.invoice_number) IN (('DEMO-CN-001', 'INV/26/0010'), ('DEMO-CN-002', 'INV/26/0011'))
           AND cn.applied_amount IS NULL
           AND cn.status <> 'cancelled'
           AND i.status <> 'cancelled'
           AND i.balance_amount = i.total_amount - i.paid_amount
    """)

    op.execute("""
        WITH bal AS (
            SELECT t.company_id, t.product_id, t.warehouse_id,
                   SUM(t.quantity * t.direction) AS total,
                   SUM(t.quantity * t.direction) FILTER (WHERE t.lot_id IS NULL) AS unbatched
              FROM inventory_transactions t
              JOIN products p ON p.id = t.product_id
             WHERE LOWER(p.name) = 'button 12mm white' AND t.variant_id IS NULL
             GROUP BY t.company_id, t.product_id, t.warehouse_id
        ), src AS (
            SELECT DISTINCT ON (b.company_id, b.product_id, b.warehouse_id)
                   b.company_id, b.product_id, b.warehouse_id, b.total,
                   LEAST(-b.total, -b.unbatched) AS fix,
                   t.unit_id, t.unit_cost, t.material_type, t.created_by
              FROM bal b
              JOIN inventory_transactions t
                ON t.company_id = b.company_id AND t.product_id = b.product_id
               AND t.warehouse_id = b.warehouse_id AND t.variant_id IS NULL
               AND t.lot_id IS NULL AND t.direction = -1
             WHERE b.total < 0 AND b.unbatched < 0
             ORDER BY b.company_id, b.product_id, b.warehouse_id, t.created_at DESC
        )
        INSERT INTO inventory_transactions (
            id, company_id, transaction_type, material_type, product_id, variant_id, warehouse_id, lot_id,
            quantity, unit_id, unit_cost, total_cost, direction, transaction_date,
            reference_type, adjustment_type, previous_balance, new_balance, notes, created_at, created_by)
        SELECT gen_random_uuid(), company_id, 'adjustment', material_type, product_id, NULL, warehouse_id, NULL,
               fix, unit_id, unit_cost, ROUND(fix * unit_cost, 2), 1, CURRENT_DATE,
               'adjustment', 'add', total, total + fix,
               'Correction approved 2026-12-22: stock went below zero from movements made before batches.',
               now(), created_by
          FROM src
         WHERE fix > 0
    """)


def downgrade() -> None:
    # Data corrections are not undone automatically; reverse them by hand if needed.
    pass
