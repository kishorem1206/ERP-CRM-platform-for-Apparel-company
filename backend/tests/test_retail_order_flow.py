"""Retail order flow: Order Form → Packing List → Invoice → Return / cancel.
Rolled back. Run from the backend container:
python -m pytest tests/test_retail_order_flow.py
"""
import asyncio
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.master import Product, Unit
from app.models.retail import RetailOrderAdvance
from app.models.user import User
from app.schemas.inventory import ReceiveParams
from app.schemas.retail import (
    RetailCustomerCreate, RetailInvoiceFromPacking, RetailLineIn, RetailOrderCreate, RetailPackingCreate,
    RetailPackingLineIn, RetailReturnCreate, RetailReturnLineIn, RetailSettingsUpdate,
)
from app.services.inventory import InventoryService
from app.services.retail_orders import RetailOrderService

D = Decimal


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(
                select(User.id, User.company_id).where(User.email == "admin@company.com")
            )).one()
            unit = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            svc = RetailOrderService(db)
            settings = await svc.get_settings(company_id)
            await svc.update_settings(RetailSettingsUpdate(
                min_discount_pct=D("0"), max_discount_pct=D("10"), default_discount_pct=D("0"),
            ), company_id, user_id)
            wh = settings.warehouse_id
            product = Product(company_id=company_id, code=f"RO-{uuid4().hex[:6]}", name="Order Flow Tee",
                              product_type="finished_good", unit_id=unit, mrp=D("1050"))
            db.add(product)
            await db.flush()
            inv = InventoryService(db)
            for qty, cost, days in ((D("6"), D("400"), 2), (D("6"), D("500"), 1)):   # two FIFO layers, oldest first
                await inv.receive(ReceiveParams(
                    company_id=company_id, product_id=product.id, warehouse_id=wh, quantity=qty,
                    unit_id=unit, unit_cost=cost, transaction_date=date.today() - timedelta(days=days),
                ), user_id=user_id)
            stock = lambda: inv.get_balance(company_id, product.id, wh)
            customer = await svc.create_customer(RetailCustomerCreate(name="Order Flow", mobile="9811122233"), company_id, user_id)
            line = lambda q, d="5": RetailLineIn(product_id=product.id, quantity=D(q), item_discount_pct=D(d))
            r = {}

            async def code(coro):
                try:
                    await coro
                except BusinessRulesError as e:
                    return e.code

            # ── Order: priced like a counter bill; no stock moves; advance held ──
            ref = uuid4().hex
            order = await svc.save_order(RetailOrderCreate(
                client_ref=ref, customer_id=customer.id, bill_discount_pct=D("5"), items=[line("6")],
                advance_amount=D("1000"), advance_mode="upi",
            ), company_id, user_id, False)
            counter, ctot = await svc._price([line("6")], D("5"), company_id, user_id, False)
            r["order_like_counter"] = (order.total_amount, order.taxable_amount) == (ctot["total_amount"], ctot["taxable_amount"])
            r["order_number"] = order.order_number.startswith("ROF")
            again = await svc.save_order(RetailOrderCreate(
                client_ref=ref, customer_id=customer.id, items=[line("6")]), company_id, user_id, False)
            r["same_order"] = again.id == order.id
            r["stock_after_order"] = await stock()
            r["advance"] = [(a.receipt_number[:2], a.amount, a.mode) for a in order.advances]
            r["too_high"] = await code(svc.save_order(RetailOrderCreate(
                customer_id=customer.id, items=[line("1", "15")]), company_id, user_id, False))
            order = await svc.save_order(RetailOrderCreate(
                customer_id=customer.id, bill_discount_pct=D("5"), items=[line("8")]), company_id, user_id, False, order_id=order.id)
            r["edited_qty"] = order.items[0].quantity
            r["advance_kept"] = len(order.advances) == 1
            oi = order.items[0]

            # ── Packing ──
            r["over_pack"] = await code(svc.create_packing_list(RetailPackingCreate(
                order_id=order.id, items=[RetailPackingLineIn(order_item_id=oi.id, quantity=D("9"))]), company_id, user_id))
            pl1 = await svc.create_packing_list(RetailPackingCreate(
                order_id=order.id, items=[RetailPackingLineIn(order_item_id=oi.id, quantity=D("3"), boxes=D("1"))],
                box_count=1, transporter="KPN"), company_id, user_id)
            order = await svc.get_order(order.id, company_id)
            r["after_pl1"] = (await stock(), order.status, order.items[0].packed_qty, pl1.items[0].unit_cost)
            from app.services.sales import SalesService
            from app.services.sku_picker import stock_and_committed
            _, held = await stock_and_committed(db, company_id, {product.id})
            r["held"] = (await SalesService(db).get_committed_quantity(company_id, product.id), held.get((product.id, None)))
            from app.services.retail_reports import RetailReports
            k0 = (await RetailReports(db).dashboard(company_id, date.today(), date.today()))["kpis"]
            r["dash"] = (k0["open_orders"], k0["packed_not_invoiced"], k0["advances_held"], k0["to_pack_value"],
                         (order.items[0].net_amount * 5 / 8).quantize(D("0.01")))
            r["edit_after_pack"] = await code(svc.save_order(RetailOrderCreate(
                customer_id=customer.id, items=[line("8")]), company_id, user_id, False, order_id=order.id))
            pl2 = await svc.create_packing_list(RetailPackingCreate(
                order_id=order.id, items=[RetailPackingLineIn(order_item_id=oi.id, quantity=D("5"))]), company_id, user_id)
            order = await svc.get_order(order.id, company_id)
            r["after_pl2"] = (await stock(), order.status, pl2.items[0].unit_cost)
            r["pack_completed"] = await code(svc.create_packing_list(RetailPackingCreate(
                order_id=order.id, items=[RetailPackingLineIn(order_item_id=oi.id, quantity=D("1"))]), company_id, user_id))
            await svc.cancel_packing_list(pl2.id, "Wrong box", company_id, user_id)
            order = await svc.get_order(order.id, company_id)
            r["after_cancel_pl2"] = (await stock(), order.status, order.items[0].packed_qty)
            r["cancel_with_packed"] = await code(svc.cancel_order(order.id, "x reason", "cash", company_id, user_id))
            pl3 = await svc.create_packing_list(RetailPackingCreate(
                order_id=order.id, items=[RetailPackingLineIn(order_item_id=oi.id, quantity=D("5"))]), company_id, user_id)

            # ── Invoice: order prices even after the MRP changes; advance first; no second stock-out ──
            product.mrp = D("2000")
            await db.flush()
            before_inv = await stock()
            body = RetailInvoiceFromPacking(packing_list_ids=[pl1.id, pl3.id], payment_mode="credit", client_ref=uuid4().hex)
            lines, totals, adv = await svc.invoice_from_packing_lists(body, company_id, user_id, preview=True)
            bill = await svc.invoice_from_packing_lists(body, company_id, user_id)
            same, _ = await svc._price([line("8")], D("5"), company_id, user_id, False, agreed=[(D("1050"), D("5"))])
            r["invoice_total"] = (bill.total_amount, totals["total_amount"], adv)
            r["invoice_at_order_price"] = all(i.unit_price == D("1050") for i in bill.items)
            r["invoice_matches_order"] = bill.total_amount == order.total_amount
            r["stock_unchanged_by_invoice"] = await stock() == before_inv
            r["invoice_lines"] = sorted((i.quantity, i.unit_cost, i.packing_item_id is not None) for i in bill.items)
            r["paid_by_advance"] = (bill.amount_paid, bill.payment_status, sorted(p.receipt_number[:2] for p in bill.payments))
            r["again_same"] = (await svc.invoice_from_packing_lists(body, company_id, user_id)).id == bill.id
            r["rebill"] = await code(svc.invoice_from_packing_lists(RetailInvoiceFromPacking(
                packing_list_ids=[pl1.id]), company_id, user_id))
            r["cancel_invoiced_pl"] = await code(svc.cancel_packing_list(pl1.id, "late", company_id, user_id))
            pl1 = await svc.get_packing_list(pl1.id, company_id)
            r["pl_status"] = (pl1.status, pl1.invoice_id == bill.id)

            # ── Return on the invoice: stock back at the packing cost; packed qty unchanged ──
            first = min(bill.items, key=lambda i: i.unit_cost)
            ret = await svc.create_return(bill.id, RetailReturnCreate(
                items=[RetailReturnLineIn(invoice_item_id=first.id, quantity=D("1"))], reason="Size issue", refund_mode=None,
            ), company_id, user_id)
            order = await svc.get_order(order.id, company_id)
            r["return"] = (await stock() - before_inv, ret.items[0].unit_cost, order.items[0].packed_qty)

            # ── Cancel the invoice: goods stay packed; packing lists reopen; advance back on the order ──
            s_before = await stock()
            await svc.cancel_invoice(bill.id, "Wrong bill", company_id, user_id)
            pl1 = await svc.get_packing_list(pl1.id, company_id)
            adv_row = (await db.execute(select(RetailOrderAdvance).where(RetailOrderAdvance.order_id == order.id))).scalar_one()
            r["cancel_invoice"] = (await stock() - s_before, pl1.status, pl1.invoice_id, adv_row.applied_amount)

            # ── A second customer's order: cancel refunds the advance; close short rules ──
            other = await svc.create_customer(RetailCustomerCreate(name="Other", mobile="9811122244"), company_id, user_id)
            o2 = await svc.save_order(RetailOrderCreate(customer_id=other.id, items=[line("1")], advance_amount=D("500")),
                                      company_id, user_id, False)
            r["mixed"] = await code(svc.invoice_from_packing_lists(RetailInvoiceFromPacking(
                packing_list_ids=[pl1.id, (await svc.create_packing_list(RetailPackingCreate(
                    order_id=o2.id, items=[RetailPackingLineIn(order_item_id=o2.items[0].id, quantity=D("1"))]),
                    company_id, user_id)).id]), company_id, user_id))
            o3 = await svc.save_order(RetailOrderCreate(customer_id=other.id, items=[line("1")], advance_amount=D("300")),
                                      company_id, user_id, False)
            r["close_short_unpacked"] = await code(svc.close_short(o3.id, "no stock", company_id))
            r["cancel_needs_refund_mode"] = await code(svc.cancel_order(o3.id, "changed mind", None, company_id, user_id))
            o3 = await svc.cancel_order(o3.id, "changed mind", "cash", company_id, user_id)
            r["cancelled"] = (o3.status, o3.advances[0].refunded_amount, o3.advances[0].refund_mode)
            # Re-bill the first order cash: advance used again, rest paid now.
            bill2 = await svc.invoice_from_packing_lists(RetailInvoiceFromPacking(
                packing_list_ids=[pl1.id, pl3.id], payment_mode="cash"), company_id, user_id)
            r["rebilled_cash"] = (bill2.payment_status, bill2.amount_paid == bill2.total_amount,
                                  sorted((p.receipt_number[:2], p.amount) for p in bill2.payments)[0])
            # Close short the first order (all packed → completed anyway).
            order = await svc.get_order(order.id, company_id)
            r["order_final"] = order.status
            return r
        finally:
            await db.rollback()


def test_retail_order_flow():
    r = asyncio.run(_scenario())
    assert r["order_like_counter"] and r["order_number"] and r["same_order"]
    assert r["stock_after_order"] == D("12")
    assert r["advance"] == [("RA", D("1000.00"), "upi")]
    assert r["too_high"] == "DISCOUNT_TOO_HIGH"
    assert r["edited_qty"] == D("8") and r["advance_kept"]
    assert r["over_pack"] == "OVER_PACKED"
    assert r["after_pl1"] == (D("9"), "partial", D("3"), D("400"))
    assert r["held"] == (D("5"), D("5"))     # 8 ordered, 3 packed
    opn, unbilled, held_adv, to_pack, expect = r["dash"]
    assert opn >= 1 and unbilled >= 1 and held_adv >= D("1000") and to_pack >= expect
    assert r["edit_after_pack"] == "LOCKED"
    assert r["after_pl2"] == (D("4"), "completed", D("440"))     # 3 at 400 + 2 at 500
    assert r["pack_completed"] == "LOCKED"
    assert r["after_cancel_pl2"] == (D("9"), "partial", D("3"))
    assert r["cancel_with_packed"] == "PACKED"
    total, preview_total, adv = r["invoice_total"]
    assert total == preview_total and adv == D("1000.00")
    assert r["invoice_at_order_price"] and r["invoice_matches_order"]
    assert r["stock_unchanged_by_invoice"]
    assert [(q, c) for q, c, _ in r["invoice_lines"]] == [(D("3"), D("400")), (D("5"), D("488"))]   # 4 at 500 + 1 put back at 440
    assert all(linked for *_, linked in r["invoice_lines"])
    assert r["paid_by_advance"] == (D("1000.00"), "partially_paid", ["RA"])
    assert r["again_same"]
    assert r["rebill"] == "NOT_BILLABLE"
    assert r["cancel_invoiced_pl"] == "INVOICED"
    assert r["pl_status"] == ("invoiced", True)
    assert r["return"] == (D("1"), D("400"), D("8"))
    assert r["cancel_invoice"] == (D("0"), "packed", None, D("0.00"))
    assert r["mixed"] == "MIXED_CUSTOMERS"
    assert r["close_short_unpacked"] == "NOTHING_PACKED"
    assert r["cancel_needs_refund_mode"] == "REFUND_MODE"
    assert r["cancelled"] == ("cancelled", D("300.00"), "cash")
    assert r["rebilled_cash"][0] == "paid" and r["rebilled_cash"][1]
    assert r["rebilled_cash"][2] == ("RA", D("1000.00"))
    assert r["order_final"] == "completed"
