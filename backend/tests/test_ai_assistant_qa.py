"""AI assistant QA fixes (page 147): every tool runs against the real tables and follows the report
rules; each tool needs its page's permission; a failing tool doesn't break the chat; questions reach
the right specialist; the chat API refuses empty or oversized messages and explains a provider failure.
No model is called.

Run: python -m pytest tests/test_ai_assistant_qa.py -q
"""
import datetime as dt
import json
import uuid

from sqlalchemy import text

from app.agents.orchestrator import detect_intent
from app.agents.tools import db_tools as t
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

ALL = ["inventory.view", "sales.view", "finance.view", "purchase.view", "production.view"]


def test_questions_reach_the_right_specialist():
    assert {q: detect_intent(q) for q in (
        "What is the current stock balance?", "Show me open sales orders", "Which production lots are in progress?",
        "What are our outstanding customer invoices?", "Show vendor payables", "What purchase orders are pending?",
        "give me a summary report", "How much do we owe suppliers?",
    )} == {
        "What is the current stock balance?": "inventory", "Show me open sales orders": "sales",
        "Which production lots are in progress?": "production", "What are our outstanding customer invoices?": "finance",
        "Show vendor payables": "finance", "What purchase orders are pending?": "purchase",
        "give me a summary report": "general", "How much do we owe suppliers?": "finance",
    }


def test_tools_follow_the_report_rules_and_permissions():
    async def check(c, conn, w):
        co, tag = str(w.b.company), uuid.uuid4().hex[:6]
        today, old = business_today(), business_today() - dt.timedelta(days=40)
        cust, ven = uuid.uuid4(), uuid.uuid4()
        await conn.execute(text("INSERT INTO customers (id, company_id, code, legal_name) VALUES (:i, :c, :k, :n)"),
                           {"i": cust, "c": co, "k": f"A{tag}", "n": f"QA AI {tag}"})
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name) VALUES (:i, :c, :k, :n)"),
                           {"i": ven, "c": co, "k": f"A{tag}", "n": f"QA AI Ven {tag}"})

        async def run(name, fn, perms=ALL):
            out = await t.run_tool(conn, perms, name, fn, "EMPTY")
            return out if out == "EMPTY" or out.startswith('{"error"') else json.loads(out)

        # Every tool runs on the real tables.
        for name, fn in (
            ("get_stock_balance", lambda: t.query_stock_balance(conn, co)),
            ("get_recent_transactions", lambda: t.query_recent_transactions(conn, co, None, 5)),
            ("get_sales_orders", lambda: t.query_sales_orders(conn, co, "confirmed", "qa", 5)),
            ("get_production_lots", lambda: t.query_production_lots(conn, co, "cutting", 5)),
            ("get_purchase_orders", lambda: t.query_purchase_orders(conn, co, None, 5)),
            ("get_revenue_summary", lambda: t.query_revenue_summary(conn, co, "month")),
            ("get_revenue_summary", lambda: t.query_revenue_summary(conn, co, "customer")),
        ):
            res = await run(name, fn)
            assert not (isinstance(res, str) and res.startswith('{"error"')), (name, res)

        # Outstanding = the open balance, cancelled and settled left out, days overdue from the business date.
        for n, d, st, total, bal in ((1, old, "partial", 1000, 400), (2, today, "cancelled", 500, 500), (3, today, "paid", 300, 0)):
            await conn.execute(text(
                "INSERT INTO invoices (company_id, invoice_number, customer_id, invoice_date, due_date, status, subtotal, "
                "taxable_amount, total_amount, paid_amount, balance_amount) VALUES (:c, :n, :cu, :d, :d, :s, :t, :t, :t, 0, :b)"),
                {"c": co, "n": f"QA{tag}{n}", "cu": cust, "d": d, "s": st, "t": total, "b": bal})
        rows = await run("get_outstanding_invoices", lambda: t.query_outstanding_invoices(conn, co, f"QA AI {tag}"))
        assert [(r["invoice_number"], r["balance_owed"], r["days_overdue"]) for r in rows] == [(f"QA{tag}1", 400.0, 40)], rows

        # Revenue = before GST, less credit notes, cancelled left out.
        await conn.execute(text(
            "INSERT INTO credit_notes (company_id, credit_note_number, customer_id, credit_note_date, taxable_amount, total_amount, status) "
            "VALUES (:c, :n, :cu, :d, 100, 105, 'issued'), (:c, :n2, :cu, :d, 70, 70, 'cancelled')"),
            {"c": co, "n": f"QC{tag}1", "n2": f"QC{tag}2", "cu": cust, "d": today})
        rows = await run("get_revenue_summary", lambda: t.query_revenue_summary(conn, co, "customer"))
        mine = next(r for r in rows if r["customer_name"] == f"QA AI {tag}")
        assert (mine["invoiced_before_gst"], mine["credit_notes_before_gst"], mine["net_revenue"], mine["invoice_count"]) == (1300, 100, 1200, 2), mine

        # Vendor payables = what confirmed GRNs still owe; drafts and overpaid GRNs don't count.
        for n, st, total, paid in ((1, "confirmed", 210, 10), (2, "draft", 500, 0), (3, "confirmed", 100, 150)):
            await conn.execute(text(
                "INSERT INTO purchase_entries (company_id, entry_number, vendor_id, warehouse_id, entry_date, status, "
                "taxable_amount, total_amount, paid_amount) VALUES (:c, :n, :v, :w, :d, :s, :t, :t, :p)"),
                {"c": co, "n": f"QG{tag}{n}", "v": ven, "w": w.b.wh, "d": today, "s": st, "t": total, "p": paid})
        rows = await run("get_vendor_outstanding", lambda: t.query_vendor_outstanding(conn, co))
        mine = next(r for r in rows if r["vendor_name"] == f"QA AI Ven {tag}")
        assert (mine["outstanding"], mine["open_grns"]) == (200, 1), mine

        # A deleted PO isn't listed.
        await conn.execute(text("INSERT INTO purchase_orders (company_id, po_number, vendor_id, warehouse_id, order_date, status, deleted_at) "
                                "VALUES (:c, :n, :v, :w, :d, 'draft', now())"), {"c": co, "n": f"QP{tag}", "v": ven, "w": w.b.wh, "d": today})
        rows = await run("get_purchase_orders", lambda: t.query_purchase_orders(conn, co, "draft", 20))
        assert f"QP{tag}" not in [r["po_number"] for r in (rows if isinstance(rows, list) else [])], rows

        # Each tool needs its page's permission.
        out = await t.run_tool(conn, ["inventory.view", "production.view"], "get_revenue_summary",
                               lambda: t.query_revenue_summary(conn, co), "EMPTY")
        assert "access" in out and "1200" not in out, out
        assert "access" in await t.run_tool(conn, ["finance.view"], "get_stock_balance", lambda: t.query_stock_balance(conn, co), "E")
        assert "access" not in await t.run_tool(conn, ["sales.view"], "get_outstanding_invoices",
                                                lambda: t.query_outstanding_invoices(conn, co), "E")

        # A failing query is reported to the model, and the next query in the same chat still works.
        out = await t.run_tool(conn, ALL, "get_stock_balance", lambda: conn.execute(text("SELECT no_such_column")), "E")
        assert "couldn't be read" in out, out
        assert isinstance(await run("get_outstanding_invoices", lambda: t.query_outstanding_invoices(conn, co, f"QA AI {tag}")), list)
        assert t.limit_of({"limit": "abc"}) == 10 and t.limit_of({"limit": -5}) == 1 and t.limit_of({"limit": 99}) == 20
    _run(check, http=True)


def test_chat_refuses_bad_messages_and_explains_a_failure(monkeypatch):
    import app.api.v1.endpoints.agents as agents

    async def broken(**kw):
        raise RuntimeError("provider down")
    monkeypatch.setattr(agents, "_dispatch", broken)

    async def check(c, conn, w):
        for body in ({"message": ""}, {"message": "   "}, {"message": "x" * 2001},
                     {"message": "hi", "conversation_id": "c" * 65}):
            r = await c.post(f"{API}/agents/chat", headers=w.B, json=body)
            assert r.status_code == 422, (body.get("message", "")[:5], r.status_code)
        r = await c.post(f"{API}/agents/chat", headers=w.B, json={"message": "Show vendor payables"})
        assert r.status_code == 503 and "unavailable right now" in r.text, (r.status_code, r.text)
    _run(check, http=True)
