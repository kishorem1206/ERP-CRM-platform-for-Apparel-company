"""Staged fabric production QA fixes D-103..D-106: quantities can't run past
what physically exists at each stage.

  PO yarn   no more than the PO line's ordered kg (plus tolerance) across productions
            that weren't cancelled
  Dyeing    kg back <= kg sent (+ extra rolls), never below what went on to compacting,
            and not dated before it was sent
  Compacting only once the dyed fabric is back, no more than came back, and no more
            back than was sent
  GRN       only colours that are back, and no more than is ready

Each scenario runs in one transaction and is rolled back. Run one at a time:
python -m pytest tests/test_fabric_stages_qa.py::<test> -q
"""
import asyncio
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.services.fabric_stages import FabricStageService
from tests.test_fabric_lifecycle import _grn, _setup
from tests.test_fabric_stages import _add, _body, _colour, _po, _style

D = Decimal


async def _fails(code, coro):
    with pytest.raises(BusinessRulesError) as e:
        await coro
    assert e.value.code == code, (e.value.code, e.value.message)
    return e.value.message


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            style = await _style(db, s, "qa18")
            await _grn(db, s, s.yarn, D("50"), D("100"), date.today() - timedelta(days=5))
            svc = FabricStageService(db)

            def new():
                return svc.create_from_style(SimpleNamespace(
                    style_id=style.id, output_warehouse_id=s.wh, notes=None,
                    fabrics=[SimpleNamespace(style_fabric_id=None, product_id=s.fabric, planned_qty=None)]), s.company, s.user)
            prod = await new()
            pid, fab = prod.id, prod.fabrics[0].id
            await svc.issue_yarn(pid, SimpleNamespace(warehouse_id=s.wh, issue_date=None, lines=[
                SimpleNamespace(product_id=s.yarn, variant_id=None, inventory_lot_id=None, quantity=D("20"))]), s.company, s.user)

            # PO yarn: 20 kg ordered.
            po_id, item_id = await _po(db, s, D("20"), D("120"))

            def po_yarn(p, q):
                return svc.add_po_yarn(p, SimpleNamespace(purchase_order_id=po_id, po_item_id=item_id, quantity=q,
                                                          delivered_to_vendor_id=None, delivery_date=None, notes=None), s.company)
            msg = await _fails("OVER_PO", po_yarn(pid, D("25")))
            assert "Only 20 kg" in msg and "ordered 20 kg" in msg
            await po_yarn(pid, D("15"))
            assert "Only 5 kg" in await _fails("OVER_PO", po_yarn(pid, D("6")))
            await po_yarn(pid, D("5"))
            line = next(x for x in await svc.yarn_po_items(s.company) if x["po_item_id"] == item_id)
            assert line["used_in_fabric_qty"] == D("20") and line["left_qty"] == D("0")

            await svc.add_knitting(pid, _add(production_fabric_id=fab, greige_kg=D("30"), rate=D("10")), s.company)
            red, blue = await _colour(db, s, "Red"), await _colour(db, s, "Blue")

            # Dyeing: no more back than was sent, not dated before it was sent.
            await _fails("BAD_QTY", svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=red, input_kg=D("20"), output_kg=D("25")), s.company))
            await _fails("BAD_DATE", svc.add_dyeing_line(pid, _add(
                production_fabric_id=fab, colour_id=red, input_kg=D("20"), output_kg=D("18"),
                sent_date=date.today(), received_date=date.today() - timedelta(days=2)), s.company))
            await svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=red, input_kg=D("20"), rate=D("50")), s.company)
            prod = await svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=blue, input_kg=D("10")), s.company)
            r_line = next(d for d in prod.dyeing_lines if d.colour_id == red)
            b_line = next(d for d in prod.dyeing_lines if d.colour_id == blue)

            def compact(line_id, sent, received=None, **kw):
                return svc.add_compacting(pid, _add(dyeing_line_id=line_id, sent_kg=sent, received_kg=received, **kw), s.company)

            # Compacting waits for the dyed fabric.
            await _fails("NOT_BACK", compact(r_line.id, D("10")))
            await _fails("BAD_QTY", svc.update_dyeing_line(r_line.id, _body(output_kg=D("30")), s.company))
            await svc.update_dyeing_line(r_line.id, _body(output_kg=D("18")), s.company)

            # Compacting: no more than came back, no more back than sent.
            assert "Only 18 kg" in await _fails("BAD_QTY", compact(r_line.id, D("19")))
            await _fails("BAD_QTY", compact(r_line.id, D("10"), D("11")))
            prod = await compact(r_line.id, D("10"), rate=D("5"))
            assert "Only 8 kg" in await _fails("BAD_QTY", compact(r_line.id, D("9")))
            # The dyed kg back can't drop below what's at compacting.
            await _fails("IN_USE", svc.update_dyeing_line(r_line.id, _body(output_kg=D("5")), s.company))
            comp = next(c for c in prod.compacting if c.dyeing_line_id == r_line.id)
            await _fails("BAD_QTY", svc.update_compacting(comp.id, _body(received_kg=D("12")), s.company))
            await _fails("BAD_DATE", svc.update_compacting(comp.id, _body(received_kg=D("9.5"), received_date=date.today() - timedelta(days=3)), s.company))
            prod = await svc.update_compacting(comp.id, _body(received_kg=D("9.5")), s.company)
            assert svc.line_cost(prod, r_line)["ready_kg"] == D("9.5")

            # GRN: only what is back, and no more than is ready.
            def grn(line_id, q):
                return svc.receive(pid, SimpleNamespace(warehouse_id=None, location_id=None, receipt_date=None, notes=None,
                                                        lines=[SimpleNamespace(dyeing_line_id=line_id, received_kg=q)]), s.company, s.user)
            await _fails("NOT_BACK", grn(b_line.id, D("9")))
            assert "Only 9.5 kg" in await _fails("BAD_QTY", grn(r_line.id, D("20")))
            prod = await grn(r_line.id, D("9.5"))
            assert prod.receipts[0].lines[0].received_kg == D("9.5")

            # Another production can't take yarn the first already used...
            other = await new()
            await _fails("OVER_PO", po_yarn(other.id, D("1")))
            # ...but a cancelled production's PO yarn no longer counts against the line.
            po2, item2 = await _po(db, s, D("10"), D("120"))

            def po2_yarn(p, q):
                return svc.add_po_yarn(p, SimpleNamespace(purchase_order_id=po2, po_item_id=item2, quantity=q,
                                                          delivered_to_vendor_id=None, delivery_date=None, notes=None), s.company)
            await po2_yarn(other.id, D("10"))
            third = await new()
            await _fails("OVER_PO", po2_yarn(third.id, D("10")))
            await svc.cancel_staged(other.id, s.company, s.user)
            await po2_yarn(third.id, D("10"))
        finally:
            await db.rollback()


def test_staged_quantities_stay_within_what_exists():
    asyncio.run(_scenario())
