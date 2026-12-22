"""Document numbers are the next after the highest used (MAX + 1). Two
documents of the same kind saved at the same moment would both read the same
highest number, and the second would fail on the unique index with a server
error (audit D-341: two order forms, or a material issue sent twice, at once).

`hold_numbering` takes a transaction-scoped lock for one company and one kind
of document before the number is worked out, so the second waits for the
first to commit and then gets the next number. Other companies and other
kinds of document are not held up. The lock goes when the transaction ends.
"""
from uuid import UUID

from sqlalchemy import text


async def hold_numbering(db, company_id: UUID, kind: str) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"numbering:{company_id}:{kind}"},
    )
