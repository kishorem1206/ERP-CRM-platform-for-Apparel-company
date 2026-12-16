"""Production QA fixes D-128..D-136: material issue returns, list paging, dashboard variance.

The return scenario runs in one transaction and is rolled back. Run one at a time:
python -m pytest tests/test_production_lists_qa.py::<test> -q
"""
import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.db.session import AsyncSessionLocal
from app.schemas.production import MaterialIssueCreate, MISItemCreate, MISItemReturnUpdate, ProductionLotCreate
from app.services.production import ProductionService, QuantityValidationError
from tests.test_fabric_lifecycle import _grn, _left, _setup
from tests.test_tenant_rls import API, _run

D = Decimal


async def _scenario_returns():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            batch = await _grn(db, s, s.fabric, D("20"), D("150"), date.today())
            svc = ProductionService(db)
            lot = await svc.create_lot(ProductionLotCreate(planned_qty=10, order_ref="QA returns"), s.company, s.user)
            mis = await svc.create_mis(MaterialIssueCreate(
                production_lot_id=lot.id, warehouse_id=s.wh, issue_date=date.today(),
                items=[MISItemCreate(product_id=s.fabric, unit_id=s.kg, issued_qty=D("10"))],
            ), s.company, s.user)
            item = mis.items[0]
            assert await _left(db, batch) == D("10")

            # Returning 3 puts 3 back; lowering it to 1 takes 2 out again; 0 takes the rest.
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(used_qty=D("5"), returned_qty=D("3"), wastage_qty=D("1")), s.company, s.user)
            assert await _left(db, batch) == D("13")
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=D("1")), s.company, s.user)
            assert await _left(db, batch) == D("11")
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=D("0")), s.company, s.user)
            assert await _left(db, batch) == D("10")

            # A field sent empty clears it; one left out keeps its value.
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(wastage_qty=None), s.company, s.user)
            assert item.wastage_qty is None and item.used_qty == D("5")

            # The total still can't pass what was issued.
            try:
                await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=D("6")), s.company, s.user)
                raise AssertionError("used + returned above issued should fail")
            except QuantityValidationError:
                pass

            # Once the returned stock is used elsewhere, the return can't be lowered.
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=D("4")), s.company, s.user)
            assert await _left(db, batch) == D("14")
            await svc.create_mis(MaterialIssueCreate(
                production_lot_id=lot.id, warehouse_id=s.wh, issue_date=date.today(),
                items=[MISItemCreate(product_id=s.fabric, unit_id=s.kg, issued_qty=D("14"))],
            ), s.company, s.user)
            assert await _left(db, batch) == D("0")
            try:
                await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=D("1")), s.company, s.user)
                raise AssertionError("lowering a return whose stock is gone should fail")
            except QuantityValidationError as e:
                assert "already been used" in str(e)
            assert await _left(db, batch) == D("0") and item.returned_qty == D("4")
        finally:
            await db.rollback()


def test_lowering_a_return_takes_the_stock_back_out():
    asyncio.run(_scenario_returns())


def test_list_paging_and_dashboard_variance():
    async def check(c, conn, w):
        for path in ("lots", "mis", "outputs"):
            for q in ("page=0", "page_size=0", "page_size=-5", "page_size=201"):
                r = await c.get(f"{API}/production/{path}?{q}", headers=w.B)
                assert r.status_code == 422, (path, q, r.status_code)
            r = await c.get(f"{API}/production/{path}?page_size=200", headers=w.B)
            assert r.status_code == 200, (path, r.text[:200])

        # A lot with a planned cost and no actual cost has no variance yet.
        r = await c.post(f"{API}/production/lots", json={
            "planned_qty": 10, "order_ref": "QA variance",
            "additional_costs": [{"description": "QA freight", "basis": "lumpsum", "rate": 500}],
        }, headers=w.B)
        assert r.status_code == 201, r.text
        lot_id = r.json()["data"]["id"]
        d = (await c.get(f"{API}/production/dashboard", headers=w.B)).json()["data"]
        row = next(x for x in d["rows"] if x["lot_id"] == lot_id)
        assert Decimal(row["cost_planned"]) > 0 and Decimal(row["cost_actual"]) == 0
        assert row["cost_variance_amount"] is None
        costed = [x for x in d["rows"] if x["cost_variance_amount"] is not None]
        assert Decimal(d["totals"]["cost_variance_amount"]) == sum((Decimal(x["cost_variance_amount"]) for x in costed), Decimal("0"))

        # Another company never sees this lot on its dashboard.
        dA = (await c.get(f"{API}/production/dashboard", headers=w.A)).json()["data"]
        assert all(x["lot_id"] != lot_id for x in dA["rows"])
        n = (await conn.execute(text("SELECT COUNT(*) FROM production_lots WHERE id = :i"), {"i": lot_id})).scalar()
        assert n == 1
    _run(check, http=True)
