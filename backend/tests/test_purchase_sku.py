"""A purchase line shows its product's SKU (the product code) on the PO page
and on the printed PO, so the vendor can match it.

Run one test at a time: python -m pytest tests/test_purchase_sku.py::<test> -q
"""
from sqlalchemy import text

from app.api.v1.endpoints import documents
from tests.test_tenant_rls import API, _run


def test_po_lines_carry_the_sku(monkeypatch):
    printed = {}

    def capture(company, doc, *a, **k):
        printed["lines"] = doc["lines"]
        from fastapi import Response
        return Response(b"%PDF", media_type="application/pdf")
    monkeypatch.setattr(documents, "_pdf", capture)

    async def check(c, conn, w):
        code = (await conn.execute(text(
            "SELECT p.code FROM purchase_order_items i JOIN products p ON p.id = i.product_id "
            "WHERE i.purchase_order_id = :po"), {"po": w.po.id})).scalar_one()
        r = await c.get(f"{API}/purchase/orders/{w.po.id}", headers=w.B)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["items"][0]["product_code"] == code

        r = await c.get(f"{API}/documents/purchase-orders/{w.po.id}/pdf", headers=w.B)
        assert r.status_code == 200, r.text
        assert printed["lines"][0]["sub"] == f"SKU {code}"
    _run(check, http=True)
