"""Every record id a route accepts must be checked for company ownership.

Walks every API route's path, query and JSON body (nested models included)
and collects each field that holds a UUID. Each one must either be known to
the tenant guard (app.services.tenant.FIELD_TABLES / PLURALS), so another
company's id is refused before the endpoint runs, or be listed in REVIEWED
below with the reason it is safe.

A new route with an unknown id field fails here instead of becoming a silent
gap. Fix it by adding the field to FIELD_TABLES (preferred), or, if the
service checks it itself, to REVIEWED with where that happens.
"""
import typing
import uuid

from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.main import app
from app.services.tenant import FIELD_TABLES, PLURALS

REVIEWED = {
    "company_id": "Only on /platform/* routes, which accept the Platform Owner's token only (platform_deps.py).",
    "hsn_id": "hsn_codes is a global reference table shared by all companies (no company_id).",
    "nature_of_business_id": "nature_of_business is a global reference table (no company_id).",
    "permission_ids": "permissions is the global list of permission codes (no company_id).",
    "batch_ref": "RetailService.receipt(batch_ref, user.company_id) filters by company (documents.py retail_receipt_pdf).",
    "id": "Only GRN edit lines: matched against the lines of the company's own GRN "
          "(PurchaseService.update_purchase_entry, items_by_id from the company-scoped entry).",
}


def _holds_uuid(ann) -> bool:
    return ann is uuid.UUID or any(_holds_uuid(a) for a in typing.get_args(ann))


def _models(ann) -> list[type[BaseModel]]:
    found = [ann] if isinstance(ann, type) and issubclass(ann, BaseModel) else []
    for a in typing.get_args(ann):
        found += _models(a)
    return found


def _walk(model, seen, out, where):
    if model in seen:
        return
    seen.add(model)
    for name, f in model.model_fields.items():
        if _holds_uuid(f.annotation):
            out.setdefault(name, set()).add(where)
        for m in _models(f.annotation):
            _walk(m, seen, out, where)


def _id_fields() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for r in app.routes:
        if not isinstance(r, APIRoute):
            continue
        where = f"{sorted(r.methods)[0]} {r.path}"
        for p in r.dependant.path_params + r.dependant.query_params:
            if _holds_uuid(p.field_info.annotation):
                out.setdefault(p.name, set()).add(where)
        for p in r.dependant.body_params:
            if _holds_uuid(p.field_info.annotation):  # form fields on uploads
                out.setdefault(p.name, set()).add(where)
            for m in _models(p.field_info.annotation):
                _walk(m, set(), out, where)
    return out


def test_every_id_field_is_checked_for_ownership():
    fields = _id_fields()
    assert len(fields) > 100  # sanity: the walk really found the app's id fields
    unchecked = {name: sorted(where)[:3] for name, where in fields.items()
                 if name not in FIELD_TABLES and name not in PLURALS and name not in REVIEWED}
    assert not unchecked, f"id fields the tenant guard does not check: {unchecked}"


def test_reviewed_fields_are_still_used():
    """Keep REVIEWED honest: drop entries no route uses any more."""
    fields = _id_fields()
    assert not [n for n in REVIEWED if n not in fields]
