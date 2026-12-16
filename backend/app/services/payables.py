"""What is still owed on a GRN: its total, less what's been paid, less debit
notes raised against it. Worked out wherever it's read — the stored
`balance_amount` on older GRNs was never kept up to date (D-194)."""
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance import DebitNote
from app.models.purchase import PurchaseEntry

ZERO = Decimal("0")

# For raw SQL where purchase_entries is aliased `pe`.
DEBITED_SQL = ("COALESCE((SELECT SUM(dn.total_amount) FROM debit_notes dn "
               "WHERE dn.purchase_entry_id = pe.id AND dn.status <> 'cancelled'), 0)")
OWED_SQL = f"(pe.total_amount - COALESCE(pe.paid_amount, 0) - {DEBITED_SQL})"


def debited_expr():
    """Debit notes against the GRN in the enclosing query, as a column expression."""
    return (
        select(func.coalesce(func.sum(DebitNote.total_amount), 0))
        .where(DebitNote.purchase_entry_id == PurchaseEntry.id, DebitNote.status != "cancelled")
        .correlate(PurchaseEntry).scalar_subquery()
    )


def owed_expr():
    return PurchaseEntry.total_amount - func.coalesce(PurchaseEntry.paid_amount, 0) - debited_expr()


async def debited_by_entry(db: AsyncSession, ids) -> dict[UUID, Decimal]:
    ids = list({i for i in ids if i})
    if not ids:
        return {}
    rows = (await db.execute(
        select(DebitNote.purchase_entry_id, func.sum(DebitNote.total_amount))
        .where(DebitNote.purchase_entry_id.in_(ids), DebitNote.status != "cancelled")
        .group_by(DebitNote.purchase_entry_id)
    )).all()
    return {r[0]: Decimal(r[1] or 0) for r in rows}


def owed(entry: PurchaseEntry, debited: Decimal = ZERO) -> Decimal:
    return ((entry.total_amount or ZERO) - (entry.paid_amount or ZERO) - debited).quantize(Decimal("0.01"))


def settle(entry: PurchaseEntry, debited: Decimal = ZERO) -> None:
    """Store the balance and payment status after a payment, debit note or edit."""
    entry.balance_amount = owed(entry, debited)
    if entry.balance_amount <= ZERO and ((entry.paid_amount or ZERO) > ZERO or debited > ZERO):
        entry.payment_status = "paid"
    elif (entry.paid_amount or ZERO) > ZERO or debited > ZERO:
        entry.payment_status = "partial"
    else:
        entry.payment_status = "unpaid"
