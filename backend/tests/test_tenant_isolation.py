"""Company A must never reach company B's data.

Real HTTP requests go through the app (httpx ASGI transport) with access
tokens for a user of company A and a user of company B. Company B is the
local company the other tests use; company A is created here. Everything runs
in one outer transaction that is rolled back (requests that commit only
release a savepoint), so nothing is left behind.

Run one test at a time: python -m pytest tests/test_tenant_isolation.py::<test> -q
"""
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password
from app.db.session import engine, get_db
from app.domain.business_rules import BusinessRulesError
from app.main import app
from app.models.inventory import FabricProduction
from app.models.master import FileAttachment
from app.models.production import ProductionStage
from app.models.purchase import PurchaseOrder, Vendor
from app.schemas.production import ProductionLotCreate, StageCreate, StageEntryCreate
from app.schemas.purchase import POItemCreate, PurchaseOrderCreate
from app.services.fabric_stages import FabricStageService
from app.services.production import ProductionService
from app.services.purchase import PurchaseService
from app.services.tenant import foreign_ids
from tests.test_fabric_lifecycle import _setup
from tests.test_fabric_stages import _add, _style

D = Decimal
API = "/api/v1"


async def _world(conn):
    """Company B's records (made through the services) and tokens for A and B."""
    db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    s = await _setup(db)
    perms = [r[0] for r in (await db.execute(text("SELECT code FROM permissions"))).all()]

    company_a, user_a = uuid4(), uuid4()
    await db.execute(text("INSERT INTO companies (id, name, currency, created_at, updated_at) VALUES (:i, 'Isolation Test A', 'INR', now(), now())"),
                     {"i": company_a})
    await db.execute(text("INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                          "VALUES (:i, :c, :e, :p, true, true, now(), now())"),
                     {"i": user_a, "c": company_a, "e": f"isolation-{user_a.hex[:8]}@apparel-erp-test.com",
                      "p": hash_password("Isolation-pass-1")})

    po = await PurchaseService(db).create_purchase_order(PurchaseOrderCreate(
        vendor_id=s.vendor, warehouse_id=s.wh, order_date=date.today(),
        items=[POItemCreate(product_id=s.yarn, unit_id=s.kg, ordered_qty=D("10"), unit_price=D("100"))],
    ), s.company, s.user)
    style = await _style(db, s, uuid4().hex[:6])
    psvc = ProductionService(db)
    lot = await psvc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=10), s.company, s.user)
    stage = await psvc.add_stage(lot.id, StageCreate(stage_type="qc", stage_name="Checking"), s.company)
    fsvc = FabricStageService(db)
    prod = await fsvc.create_from_style(SimpleNamespace(style_id=style.id, output_warehouse_id=s.wh, notes=None,
                                                        fabrics=[SimpleNamespace(style_fabric_id=None, product_id=s.fabric, planned_qty=None)]),
                                        s.company, s.user)
    prod = await fsvc.add_knitting(prod.id, _add(production_fabric_id=prod.fabrics[0].id, greige_kg=D("5")), s.company)
    att = FileAttachment(company_id=s.company, entity_type="fabric_production", entity_id=prod.id, file_name="b.txt",
                         file_url="db", mime_type="text/plain", uploaded_at=datetime.now(timezone.utc), data=b"company B only")
    db.add(att)
    await db.flush()
    await db.commit()  # releases the savepoint; the outer transaction still rolls back

    def token(user, company):
        return create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})

    return SimpleNamespace(
        db=db, b=s, a_company=company_a, po=po, po_item=po.items[0].id, style=style.id, lot=lot.id, stage=stage.id,
        prod=prod.id, knit=prod.knitting[0].id, attachment=att.id,
        A={"Authorization": f"Bearer {token(user_a, company_a)}"},
        B={"Authorization": f"Bearer {token(s.user, s.company)}"},
    )


def _run(check):
    """Set up the two companies, run `check(client, w)`, roll everything back."""
    async def go():
        conn = await engine.connect()
        outer = await conn.begin()
        try:
            w = await _world(conn)

            async def _db():
                s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
                try:
                    yield s
                    await s.commit()
                except Exception:
                    await s.rollback()
                    raise
                finally:
                    await s.close()
            app.dependency_overrides[get_db] = _db
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await check(client, w)
        finally:
            app.dependency_overrides.clear()
            await outer.rollback()
            await conn.close()
    asyncio.run(go())


def test_other_company_records_are_not_found():
    async def check(c, w):
        urls = [f"/production/lots/{w.lot}", f"/purchase/orders/{w.po.id}", f"/production/styles/{w.style}",
                f"/products/{w.b.yarn}", f"/purchase/vendors/{w.b.vendor}", f"/production/fabric-productions/{w.prod}"]
        for u in urls:
            assert (await c.get(API + u, headers=w.B)).status_code == 200, u   # B sees its own
            assert (await c.get(API + u, headers=w.A)).status_code == 404, u   # A doesn't
    _run(check)


def test_lists_show_only_own_records():
    async def check(c, w):
        for u, own in [("/production/lots", w.lot), ("/purchase/orders", w.po.id), ("/purchase/vendors", w.b.vendor),
                       ("/production/fabric-productions", w.prod)]:
            assert str(own) in (await c.get(API + u, headers=w.B)).text, u
            assert str(own) not in (await c.get(API + u, headers=w.A)).text, u
    _run(check)


def test_other_company_records_cannot_be_changed_or_deleted():
    async def check(c, w):
        r = await c.patch(f"{API}/purchase/vendors/{w.b.vendor}", headers=w.A, json={"name": "Taken over"})
        assert r.status_code == 404
        r = await c.patch(f"{API}/products/{w.b.yarn}", headers=w.A, json={"name": "Taken over"})
        assert r.status_code == 404
        assert (await c.delete(f"{API}/production/lots/{w.lot}", headers=w.A)).status_code == 404
        assert (await c.post(f"{API}/purchase/orders/{w.po.id}/cancel", headers=w.A)).status_code == 404
        vendor = (await w.db.execute(select(Vendor.name).where(Vendor.id == w.b.vendor))).scalar_one()
        status = (await w.db.execute(select(PurchaseOrder.status).where(PurchaseOrder.id == w.po.id))).scalar_one()
        assert vendor != "Taken over" and status != "cancelled"
    _run(check)


def test_other_company_child_records_are_guarded():
    async def check(c, w):
        r = await c.post(f"{API}/production/stages/{w.stage}/entries", headers=w.A,
                         json={"entry_date": date.today().isoformat(), "pieces_in": 0, "pieces_out": 1})
        assert r.status_code == 404
        r = await c.patch(f"{API}/production/fabric-productions/knitting/{w.knit}", headers=w.A, json={"greige_kg": 1})
        assert r.status_code == 404
        assert (await c.delete(f"{API}/production/fabric-productions/knitting/{w.knit}", headers=w.A)).status_code == 404
        entries = (await w.db.execute(text("SELECT count(*) FROM production_stage_entries WHERE stage_id = :s"), {"s": w.stage})).scalar()
        knit = (await w.db.execute(text("SELECT greige_kg FROM fabric_production_knitting WHERE id = :k"), {"k": w.knit})).scalar()
        assert entries == 0 and knit == D("5.000")
    _run(check)


def test_cannot_create_records_against_other_company_parents():
    async def check(c, w):
        # A purchase order to B's vendor / warehouse / product.
        r = await c.post(f"{API}/purchase/orders", headers=w.A, json={
            "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "order_date": date.today().isoformat(),
            "items": [{"product_id": str(w.b.yarn), "unit_id": str(w.b.kg), "ordered_qty": 1, "unit_price": 1}]})
        assert r.status_code == 404
        # A goods receipt against B's PO line.
        r = await c.post(f"{API}/purchase/entries", headers=w.A, json={
            "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "entry_date": date.today().isoformat(),
            "purchase_order_id": str(w.po.id),
            "items": [{"po_item_id": str(w.po_item), "product_id": str(w.b.yarn), "unit_id": str(w.b.kg),
                       "received_qty": 1, "accepted_qty": 1, "unit_price": 1}]})
        assert r.status_code == 404
        # A production lot from B's style.
        r = await c.post(f"{API}/production/lots", headers=w.A, json={"style_id": str(w.style), "planned_qty": 5})
        assert r.status_code == 404
        received = (await w.db.execute(text("SELECT received_qty FROM purchase_order_items WHERE id = :i"), {"i": w.po_item})).scalar()
        assert received == 0
    _run(check)


def test_other_company_files_are_not_found():
    async def check(c, w):
        assert (await c.get(f"{API}/attachments/{w.attachment}/file", headers=w.B)).status_code == 200
        assert (await c.get(f"{API}/attachments/{w.attachment}/file", headers=w.A)).status_code == 404
        r = await c.get(f"{API}/attachments", headers=w.A, params={"entity_type": "fabric_production", "entity_id": str(w.prod)})
        assert str(w.attachment) not in r.text
    _run(check)


def test_services_check_the_company_too():
    """Defence in depth: the services refuse another company's records even
    without the API guard in front of them."""
    async def check(c, w):
        try:
            await ProductionService(w.db).add_stage_entry(w.stage, StageEntryCreate(entry_date=date.today(), pieces_out=1),
                                                          w.b.user, company_id=w.a_company)
            raise AssertionError("A stage of another company accepted an entry")
        except BusinessRulesError as e:
            assert e.code == "NOT_FOUND"
        assert await foreign_ids(w.db, w.a_company, [("vendor_id", str(w.b.vendor)), ("po_item_id", str(w.po_item))]) == ["po_item_id", "vendor_id"]
        assert await foreign_ids(w.db, w.b.company, [("vendor_id", str(w.b.vendor)), ("po_item_id", str(w.po_item))]) == []
        # An id the map doesn't know (or that doesn't exist) is left to the endpoint.
        assert await foreign_ids(w.db, w.a_company, [("vendor_id", str(uuid4())), ("entity_id", str(w.prod))]) == []
    _run(check)
