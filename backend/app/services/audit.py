"""Writes the company audit trail (audit_logs): who changed which record, when,
and the fields before and after."""
import json
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text


def _plain(v):
    if isinstance(v, (uuid.UUID, Decimal, date, datetime)):
        return str(v)
    return v


async def record_audit(db, *, company_id, user_id, entity_type: str, entity_id, action: str,
                       old: dict | None = None, new: dict | None = None) -> None:
    old = {k: _plain(v) for k, v in (old or {}).items()}
    new = {k: _plain(v) for k, v in (new or {}).items()}
    changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k)) if old and new else None
    if old and new and not changed:
        return  # nothing actually changed
    await db.execute(text("""
        INSERT INTO audit_logs (company_id, entity_type, entity_id, action, old_value, new_value, changed_fields, user_id)
        VALUES (:c, :t, :e, :a, CAST(:o AS jsonb), CAST(:n AS jsonb), :f, :u)
    """), {
        "c": str(company_id), "t": entity_type, "e": str(entity_id), "a": action,
        "o": json.dumps({k: old.get(k) for k in changed} if changed else old) if old else None,
        "n": json.dumps({k: new.get(k) for k in changed} if changed else new) if new else None,
        "f": changed, "u": str(user_id) if user_id else None,
    })
