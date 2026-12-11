"""Every API route, called by company A with company B's real record ids.

Company B is the local company the other tests use, plus one record in each
audited area made here (PO + line, style, lot + stage, fabric production +
knitting row, attachment). Company A is new and empty. For every route and
method, A sends B's ids in the URL path, the query string and the JSON body.

A call FAILS the test if, after it:
  * A's response contains any id of B's records (or B's company id), or
  * any row A now owns (or any line under A's parents) references a B record, or
  * any of B's rows changed.

Each call runs in a savepoint that is rolled back, inside one outer
transaction that is rolled back too, so nothing is left behind. B makes the
same calls as a control, so a route that is simply broken is reported as such.

Set AUDIT_OUT=/path.json to save every call's result (used for the audit report).
Run on its own: python -m pytest tests/test_cross_tenant_routes.py -q
"""
import asyncio
import json
import os
import re
import uuid
from datetime import date, datetime, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import engine, get_db
from app.main import app
from tests.test_tenant_isolation import _world

# Routes that cannot be called safely from a test (they send email/WhatsApp,
# call an AI model, or are the cron/websocket entry points). Their tenant
# handling is reviewed by reading the code; see the audit report.
EXCLUDED = re.compile(
    r"^POST .*/(send|send-template)$"          # sends an email / WhatsApp message
    r"|^POST /api/v1/crm/emails$"              # sends an email
    r"|/smtp-config/test$"                     # connects to a mail server
    r"|/whatsapp/webhook$"                     # Meta's inbound webhook (no user token)
    r"|/agents/"                               # calls an AI model
    r"|/internal/cron/"                        # cron secret, not a user token
)

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

# How each child table (no company_id) reaches its owning parent `p`.
CHILD_SCOPE = {
    "crm_activity_files": "JOIN crm_activities p ON p.id = x.activity_id",
    "crm_email_attachments": "JOIN crm_emails p ON p.id = x.email_id",
    "crm_lead_products": "JOIN crm_leads p ON p.id = x.lead_id",
    "crm_pipeline_stages": "JOIN crm_pipelines p ON p.id = x.pipeline_id",
    "crm_quote_items": "JOIN crm_quotes p ON p.id = x.quote_id",
    "customer_addresses": "JOIN customers p ON p.id = x.customer_id",
    "customer_contacts": "JOIN customers p ON p.id = x.customer_id",
    "delivery_items": "JOIN deliveries p ON p.id = x.delivery_id",
    "fabric_dyeing_lines": "JOIN fabric_dyeings p ON p.id = x.dyeing_id",
    "fabric_processing_entries": "JOIN production_lots p ON p.id = x.production_lot_id",
    "fabric_production_compacting": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_dyeing_lines": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_fabrics": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_inputs": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_knitting": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_po_yarns": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_processes": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_yarn_plans": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_receipts": "JOIN fabric_productions p ON p.id = x.production_id",
    "lot_additional_costs": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_fabrics": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_materials": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_packing_materials": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_trims": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_yarns": "JOIN production_lots p ON p.id = x.production_lot_id",
    "production_lot_sizes": "JOIN production_lots p ON p.id = x.production_lot_id",
    "material_issue_items": "JOIN material_issues p ON p.id = x.material_issue_id",
    "payment_allocations": "JOIN payments p ON p.id = x.payment_id",
    "price_list_items": "JOIN price_lists p ON p.id = x.price_list_id",
    "product_images": "JOIN products p ON p.id = x.product_id",
    "product_variants": "JOIN products p ON p.id = x.product_id",
    "production_stage_challans": "JOIN production_stages s ON s.id = x.production_stage_id JOIN production_lots p ON p.id = s.production_lot_id",
    "production_stage_entries": "JOIN production_stages s ON s.id = x.stage_id JOIN production_lots p ON p.id = s.production_lot_id",
    "production_stages": "JOIN production_lots p ON p.id = x.production_lot_id",
    "purchase_entry_items": "JOIN purchase_entries p ON p.id = x.purchase_entry_id",
    "purchase_order_items": "JOIN purchase_orders p ON p.id = x.purchase_order_id",
    "quotation_items": "JOIN quotations p ON p.id = x.quotation_id",
    "retail_estimate_items": "JOIN retail_estimates p ON p.id = x.estimate_id",
    "retail_invoice_items": "JOIN retail_invoices p ON p.id = x.invoice_id",
    "sales_order_items": "JOIN sales_orders p ON p.id = x.sales_order_id",
    "sales_return_items": "JOIN sales_returns p ON p.id = x.sales_return_id",
    "size_chart_items": "JOIN size_charts p ON p.id = x.size_chart_id",
    "style_additional_costs": "JOIN styles p ON p.id = x.style_id",
    "style_colours": "JOIN styles p ON p.id = x.style_id",
    "style_fabrics": "JOIN styles p ON p.id = x.style_id",
    "style_packing_materials": "JOIN styles p ON p.id = x.style_id",
    "style_processes": "JOIN styles p ON p.id = x.style_id",
    "style_sizes": "JOIN styles p ON p.id = x.style_id",
    "style_trims": "JOIN styles p ON p.id = x.style_id",
    "style_yarns": "JOIN styles p ON p.id = x.style_id",
    "vendor_bank_details": "JOIN vendors p ON p.id = x.vendor_id",
    "vendor_contacts": "JOIN vendors p ON p.id = x.vendor_id",
    "warehouse_locations": "JOIN warehouses p ON p.id = x.warehouse_id",
}

# URL parameter / body field -> tables holding that kind of record. The test
# keeps its own map (it does not reuse the guard's) so it checks the guard
# rather than agreeing with it.
PARAM_TABLES = {
    "activity_id": ["crm_activities"], "allocation_id": ["lot_material_allocations"], "area_id": ["crm_lead_service_areas"],
    "attachment_id": ["file_attachments"], "brand_id": ["brands"], "category_id": ["categories", "expense_categories"],
    "challan_id": ["production_stage_challans"], "chart_id": ["size_charts"], "cn_id": ["credit_notes"], "colour_id": ["colours"],
    "contact_id": ["customer_contacts", "vendor_contacts"], "cost_id": ["lot_additional_costs"],
    "coupon_id": ["retail_coupons"], "customer_id": ["customers", "retail_customers"], "delivery_id": ["deliveries"],
    "dn_id": ["debit_notes"], "dyeing_id": ["fabric_dyeings"], "expense_id": ["expenses"],
    "entry_id": ["purchase_entries", "production_stage_entries", "fabric_processing_entries"],
    "estimate_id": ["retail_estimates"], "fabric_id": ["fabric_production_fabrics", "lot_fabrics", "style_fabrics"],
    "image_id": ["style_images", "product_images"], "input_id": ["fabric_production_inputs"],
    "invoice_id": ["invoices", "retail_invoices"],
    "item_id": ["purchase_order_items", "sales_order_items", "material_issue_items", "lot_materials", "products"],
    "lead_id": ["crm_leads"], "line_id": ["fabric_production_dyeing_lines", "fabric_dyeing_lines"],
    "link_id": ["crm_lead_products"], "log_id": ["production_mistake_logs"], "lot_id": ["production_lots", "inventory_lots"],
    "material_id": ["lot_materials", "lot_packing_materials"], "member_id": ["crm_lead_assignment_pool"],
    "mis_id": ["material_issues"], "note_id": ["crm_notes"], "notif_id": ["notifications"], "org_id": ["crm_organizations"],
    "output_id": ["production_outputs"], "packing_id": ["lot_packing_materials"], "part_id": ["style_parts"],
    "payment_id": ["payments", "vendor_payments", "retail_payments"], "person_id": ["crm_persons"],
    "pipeline_id": ["crm_pipelines"], "po_id": ["purchase_orders"], "price_list_id": ["price_lists"],
    "process_id": ["process_masters", "fabric_production_processes"], "product_id": ["products"],
    "production_id": ["fabric_productions"], "quotation_id": ["quotations"], "quote_id": ["crm_quotes"],
    "return_id": ["sales_returns", "retail_returns"], "role_id": ["roles"],
    "row_id": ["fabric_production_knitting", "fabric_production_compacting", "fabric_production_po_yarns"],
    "rule_id": ["crm_lead_assignment_rules", "crm_lead_scoring_rules", "whatsapp_automation_rules"],
    "size_id": ["sizes"], "so_id": ["sales_orders"], "source_id": ["crm_lead_sources"], "source_product_id": ["products"],
    "spend_id": ["crm_ad_spend"], "stage_id": ["production_stages", "crm_pipeline_stages"], "style_id": ["styles"],
    "tag_id": ["crm_tags"], "task_id": ["crm_tasks"], "template_id": ["crm_email_templates"],
    "transaction_id": ["inventory_transactions"], "trim_id": ["lot_trims", "style_trims"], "unit_id": ["units"],
    "user_id": ["users"], "variant_id": ["product_variants"], "vendor_id": ["vendors"], "warehouse_id": ["warehouses"],
    "yarn_id": ["lot_yarns", "style_yarns"], "worker_id": ["internal_workers"], "staff_id": ["internal_workers"],
    "po_item_id": ["purchase_order_items"], "so_item_id": ["sales_order_items"], "purchase_order_id": ["purchase_orders"],
    "sales_order_id": ["sales_orders"], "production_lot_id": ["production_lots"], "inventory_lot_id": ["inventory_lots"],
    "location_id": ["warehouse_locations"], "delivery_item_id": ["delivery_items"], "purchase_entry_id": ["purchase_entries"],
    "style_fabric_id": ["style_fabrics"], "production_fabric_id": ["fabric_production_fabrics"],
    "dyeing_line_id": ["fabric_production_dyeing_lines"], "lot_material_id": ["lot_materials"],
    "organization_id": ["crm_organizations"], "process_master_id": ["process_masters"], "sub_category_id": ["sub_categories"],
    "party_vendor_id": ["vendors"], "output_warehouse_id": ["warehouses"], "delivered_to_vendor_id": ["vendors"],
    "from_variant_id": ["product_variants"], "invoice_item_id": ["retail_invoice_items"], "assigned_to": ["users"],
    "entity_id": ["fabric_productions", "styles", "purchase_orders", "production_lots"],
}


async def _tables(conn) -> list[str]:
    return [r[0] for r in await conn.execute(text(
        "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
        "AND column_name = 'company_id' AND table_name <> 'platform_audit_log' ORDER BY 1"))]


async def _working(conn, sqls: dict[str, str], params) -> dict[str, str]:
    """Keep only the queries that run (a table may not exist in every schema)."""
    ok = {}
    for k, q in sqls.items():
        try:
            async with conn.begin_nested():
                await conn.execute(text(q + " LIMIT 0"), params)
            ok[k] = q
        except Exception:
            pass
    return ok


def _owned_sql(company_tables, child_tables) -> dict[str, str]:
    """{table: SELECT row_to_json text of rows owned by :c}."""
    q = {t: f'SELECT row_to_json(x)::text FROM "{t}" x WHERE x.company_id = :c' for t in company_tables}
    for t, join in child_tables.items():
        q[t] = f'SELECT row_to_json(x)::text FROM "{t}" x {join} WHERE p.company_id = :c'
    return q


def _fake(name, schema, comps, ids, depth=0):
    while "$ref" in schema:
        schema = comps[schema["$ref"].split("/")[-1]]
    if "anyOf" in schema:
        opts = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return _fake(name, opts[0], comps, ids, depth) if opts else None
    if "allOf" in schema:
        return _fake(name, schema["allOf"][0], comps, ids, depth)
    if "enum" in schema:
        return schema["enum"][0]
    t, fmt = schema.get("type"), schema.get("format")
    if t == "object" or "properties" in schema:
        if depth > 4:
            return {}
        return {k: _fake(k, v, comps, ids, depth + 1) for k, v in schema.get("properties", {}).items()
                if k in schema.get("required", []) or (k.endswith("_id") and _pick(k, ids))}
    if t == "array":
        return [_fake(name, schema.get("items", {}), comps, ids, depth + 1)]
    if fmt == "uuid" or (name and name.endswith("_id")):
        return str(_pick(name, ids) or uuid.uuid4())
    if fmt == "date":
        return date.today().isoformat()
    if fmt == "date-time":
        return datetime.now(timezone.utc).isoformat()
    if t in ("integer", "number"):
        return 1
    if t == "boolean":
        return False
    if t == "string":
        return ("Audit" + "x" * schema.get("minLength", 0))[: schema.get("maxLength") or 50]
    return None


def _pick(name, ids):
    for t in PARAM_TABLES.get(name, []):
        if ids.get(t):
            return ids[t]
    return None


def _calls(spec, ids):
    """(method, url, json body) for every route, with B's ids filled in."""
    comps = spec.get("components", {}).get("schemas", {})
    out, excluded = [], []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            method = method.upper()
            if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            if EXCLUDED.search(f"{method} {path}"):
                excluded.append(f"{method} {path}")
                continue
            body = None
            content = op.get("requestBody", {}).get("content", {})
            if "application/json" in content:
                body = _fake("", content["application/json"]["schema"], comps, ids)
            elif content:
                body = "multipart"
            query = {p["name"]: str(_pick(p["name"], ids)) for p in op.get("parameters", [])
                     if p.get("in") == "query" and _pick(p["name"], ids)}
            path_params = re.findall(r"{(\w+)}", path)
            combos = [{}]
            for p in path_params:
                choices = [ids[t] for t in PARAM_TABLES.get(p, []) if ids.get(t)] or [uuid.uuid4()]
                combos = [dict(c, **{p: v}) for c in combos for v in choices][:6]
            for combo in combos:
                url = path
                for k, v in combo.items():
                    url = url.replace("{" + k + "}", str(v))
                out.append((method, path, url, query, body))
    return out, excluded


def test_company_a_cannot_reach_company_b_through_any_route():
    async def go():
        conn = await engine.connect()
        outer = await conn.begin()
        results = []
        try:
            w = await _world(conn)
            b, a = str(w.b.company), str(w.a_company)
            company_tables = await _tables(conn)
            owned = await _working(conn, _owned_sql(company_tables, CHILD_SCOPE), {"c": b})

            # One of B's ids per table (for URLs/bodies), and ALL of B's ids (for leak checks).
            ids = {}
            for t in sorted({t for ts in PARAM_TABLES.values() for t in ts}):
                q = (f'SELECT x.id FROM "{t}" x {CHILD_SCOPE[t]} WHERE p.company_id = :c' if t in CHILD_SCOPE
                     else f'SELECT x.id FROM "{t}" x WHERE x.company_id = :c')
                try:
                    async with conn.begin_nested():
                        ids[t] = (await conn.execute(text(q + " ORDER BY x.id LIMIT 1"), {"c": b})).scalar()
                except Exception:
                    ids[t] = None
            b_ids = {b}
            for t, q in owned.items():
                for (row,) in await conn.execute(text(q), {"c": b}):
                    b_ids.update(UUID_RE.findall(row))
            # Global reference rows (shared by all companies) are not B's.
            for (gid,) in await conn.execute(text("SELECT id::text FROM permissions UNION ALL SELECT id::text FROM hsn_codes")):
                b_ids.discard(gid)
            for (uid,) in await conn.execute(text("SELECT id::text FROM users WHERE company_id = :c"), {"c": a}):
                b_ids.discard(uid)

            fingerprint_sql = " UNION ALL ".join(
                f"SELECT '{t}', md5(coalesce(string_agg(r, '' ORDER BY r), '')) FROM ({q}) s(r)" for t, q in owned.items())

            async def fingerprint():
                return dict((await conn.execute(text(fingerprint_sql), {"c": b})).all())

            async def a_rows_referencing_b():
                hits = []
                for t, q in owned.items():
                    for (row,) in await conn.execute(text(q), {"c": a}):
                        found = set(UUID_RE.findall(row)) & b_ids
                        if found:
                            hits.append(f"{t}: {sorted(found)[:3]}")
                return hits

            before = await fingerprint()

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

            calls, excluded = _calls(app.openapi(), ids)
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://audit", timeout=60) as client:
                async def call(headers, method, url, query, body, check):
                    sp = await conn.begin_nested()
                    try:
                        kw = {"params": query, "headers": headers}
                        if body == "multipart":
                            kw["files"] = {"file": ("audit.txt", b"audit", "text/plain")}
                        elif body is not None:
                            kw["json"] = body
                        r = await client.request(method, url, **kw)
                        problems = []
                        if check:
                            leaked = set(UUID_RE.findall(r.text)) & b_ids
                            if leaked and r.status_code < 400:
                                problems.append(f"response has B ids {sorted(leaked)[:3]}")
                            problems += [f"A row references B: {h}" for h in await a_rows_referencing_b()]
                            changed = [t for t, h in (await fingerprint()).items() if before.get(t) != h]
                            if changed:
                                problems.append(f"B rows changed: {changed}")
                        return r.status_code, problems
                    except Exception as e:  # the app itself crashed on this input
                        return 599, [f"{type(e).__name__}: {e}"[:200]] if check else []
                    finally:
                        if sp.is_active:
                            await sp.rollback()

                for method, path, url, query, body in calls:
                    a_status, problems = await call(w.A, method, url, query, body, True)
                    b_status, _ = await call(w.B, method, url, query, body, False)
                    results.append({"method": method, "path": path, "url": url, "A": a_status, "B": b_status,
                                    "problems": problems})
            out = os.environ.get("AUDIT_OUT")
            if out:
                with open(out, "w") as f:
                    json.dump({"calls": results, "excluded": excluded}, f, indent=1)
        finally:
            app.dependency_overrides.clear()
            await outer.rollback()
            await conn.close()

        leaks = [r for r in results if r["problems"]]
        assert results, "no routes were called"
        assert not leaks, "\n".join(f"{r['method']} {r['url']} (A={r['A']}): {r['problems']}" for r in leaks[:40])
    asyncio.run(go())
