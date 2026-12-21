"""Tenant ownership checks: one company must never reach another's records.

Two tools, both keyed off the company of the signed-in user (from the access
token, never from the request):

- `foreign_ids(db, company_id, refs)` finds which of the given record ids
  belong to a *different* company. The API guard (app/api/v1/tenant_guard.py)
  runs it on every id in a request's path, query string and JSON body before
  the endpoint sees the request.
- `owned` / `owned_child` load one record only if it belongs to the company,
  for services that look records up by id.

An id that is in none of the tables known for its name is left alone (the
endpoint's own lookup decides), so an incomplete map can never block a
legitimate request; it can only miss a check. A record of another company is
reported as "not found", the same as a missing one, so ids can't be probed.
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.tenant_context import tenant_company
from app.domain.business_rules import BusinessRulesError

# How each table reaches its company: "" for tables with their own
# company_id, else the joins up to a parent that has it (aliased p).
OWNER: dict[str, str] = {
    # tables with company_id
    **{t: "" for t in (
        "agent_conversations", "brands", "categories", "colours", "company_bank_accounts", "credit_notes", "crm_activities", "crm_ad_spend",
        "crm_email_templates", "crm_emails", "crm_follow_up_types", "crm_lead_assignment_pool", "crm_lead_assignment_rules",
        "crm_lead_imports", "crm_lead_scoring_rules", "crm_lead_service_areas", "crm_lead_sources", "crm_lead_types",
        "crm_leads", "crm_notes", "crm_organizations", "crm_persons", "crm_pipelines", "crm_products", "crm_quotes",
        "crm_smtp_configs", "crm_tags", "crm_tasks", "customers", "debit_notes", "deliveries", "expense_categories",
        "expenses", "fabric_dyeings", "fabric_production_receipts", "fabric_productions", "fabric_runs",
        "file_attachments", "internal_workers", "eway_bills", "inventory_lots", "inventory_transactions", "invoice_charges", "invoice_items",
        "invoices", "leads",
        "lot_dispatch_lines", "lot_dispatches", "lot_material_allocations", "material_issues", "notifications", "payments", "price_lists", "process_masters",
        "proforma_invoices", "production_lots", "production_mistake_logs", "production_outputs", "production_stage_sub_processes", "products", "purchase_entries",
        "purchase_orders", "quotations", "retail_coupons", "retail_customers", "retail_estimates", "retail_invoices",
        "retail_payments", "retail_returns", "roles", "sales_order_charges", "sales_orders", "sales_returns", "size_charts", "sizes",
        "style_images", "style_parts", "styles", "sub_categories", "units", "users", "vendor_payments", "vendor_types",
        "vendors", "warehouses", "whatsapp_automation_rules", "whatsapp_contacts", "whatsapp_messages",
        "whatsapp_templates",
    )},
    # child tables: joins up to the owning parent (p)
    "agent_messages": "JOIN agent_conversations p ON p.id = x.conversation_id",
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
    "fabric_production_extra_rolls": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_fabrics": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_inputs": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_knitting": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_po_yarns": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_processes": "JOIN fabric_productions p ON p.id = x.production_id",
    "fabric_production_yarn_plans": "JOIN fabric_productions p ON p.id = x.production_id",
    "lot_additional_costs": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_fabrics": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_materials": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_packing_materials": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_part_colours": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_trims": "JOIN production_lots p ON p.id = x.production_lot_id",
    "lot_yarns": "JOIN production_lots p ON p.id = x.production_lot_id",
    "material_issue_items": "JOIN material_issues p ON p.id = x.material_issue_id",
    "payment_allocations": "JOIN payments p ON p.id = x.payment_id",
    "price_list_items": "JOIN price_lists p ON p.id = x.price_list_id",
    "product_images": "JOIN products p ON p.id = x.product_id",
    "product_variants": "JOIN products p ON p.id = x.product_id",
    "production_lot_sizes": "JOIN production_lots p ON p.id = x.production_lot_id",
    "production_stages": "JOIN production_lots p ON p.id = x.production_lot_id",
    "production_stage_challans": "JOIN production_stages s ON s.id = x.production_stage_id JOIN production_lots p ON p.id = s.production_lot_id",
    "production_stage_entries": "JOIN production_stages s ON s.id = x.stage_id JOIN production_lots p ON p.id = s.production_lot_id",
    "production_stage_sizes": "JOIN production_stages s ON s.id = x.production_stage_id JOIN production_lots p ON p.id = s.production_lot_id",
    "purchase_entry_items": "JOIN purchase_entries p ON p.id = x.purchase_entry_id",
    "purchase_order_items": "JOIN purchase_orders p ON p.id = x.purchase_order_id",
    "quotation_items": "JOIN quotations p ON p.id = x.quotation_id",
    "retail_estimate_items": "JOIN retail_estimates p ON p.id = x.estimate_id",
    "retail_invoice_items": "JOIN retail_invoices p ON p.id = x.invoice_id",
    "retail_return_items": "JOIN retail_returns p ON p.id = x.return_id",
    "sales_order_items": "JOIN sales_orders p ON p.id = x.sales_order_id",
    "sales_return_items": "JOIN sales_returns p ON p.id = x.sales_return_id",
    "size_chart_items": "JOIN size_charts p ON p.id = x.size_chart_id",
    "style_additional_costs": "JOIN styles p ON p.id = x.style_id",
    "style_colours": "JOIN styles p ON p.id = x.style_id",
    "style_fabrics": "JOIN styles p ON p.id = x.style_id",
    "style_packing_materials": "JOIN styles p ON p.id = x.style_id",
    "style_part_colours": "JOIN styles p ON p.id = x.style_id",
    "style_processes": "JOIN styles p ON p.id = x.style_id",
    "style_sizes": "JOIN styles p ON p.id = x.style_id",
    "style_sub_processes": "JOIN style_processes s ON s.id = x.style_process_id JOIN styles p ON p.id = s.style_id",
    "style_trims": "JOIN styles p ON p.id = x.style_id",
    "style_yarns": "JOIN styles p ON p.id = x.style_id",
    "vendor_bank_details": "JOIN vendors p ON p.id = x.vendor_id",
    "vendor_contacts": "JOIN vendors p ON p.id = x.vendor_id",
    "warehouse_locations": "JOIN warehouses p ON p.id = x.warehouse_id",
}

_ITEMS = ("purchase_order_items", "sales_order_items", "material_issue_items", "lot_materials", "quotation_items",
          "retail_estimate_items", "retail_invoice_items", "crm_quote_items", "price_list_items", "size_chart_items",
          "delivery_items", "purchase_entry_items", "sales_return_items", "retail_return_items", "lot_packing_materials")
_USERS = ("users",)
_VENDORS = ("vendors",)
_WAREHOUSES = ("warehouses",)

# Field / URL parameter name -> tables an id under that name can live in.
# Names not listed (entity_id, session_id, external ids, global masters such
# as hsn_id, nature_of_business_id, permission ids) are not checked here.
FIELD_TABLES: dict[str, tuple[str, ...]] = {
    "accounts_manager_id": _USERS, "agent_id": _USERS, "assign_to": _USERS, "assigned_to": _USERS,
    "sales_person_id": _USERS, "user_id": _USERS, "member_id": ("crm_lead_assignment_pool",),
    "activity_id": ("crm_activities",), "after_stage_id": ("production_stages", "crm_pipeline_stages"),
    "allocation_id": ("lot_material_allocations",), "area_id": ("crm_lead_service_areas",),
    "account_id": ("company_bank_accounts",),
    "attachment_id": ("file_attachments",), "bank_account_id": ("company_bank_accounts",), "brand_id": ("brands",),
    "bill_id": ("invoices", "purchase_entries"),
    "category_id": ("categories", "expense_categories"), "challan_id": ("production_stage_challans",),
    "chart_id": ("size_charts",), "size_chart_id": ("size_charts",), "cn_id": ("credit_notes",), "colour_id": ("colours",),
    "contact_id": ("customer_contacts", "vendor_contacts", "whatsapp_contacts"), "conversation_id": ("agent_conversations",),
    "cost_id": ("lot_additional_costs", "style_additional_costs"), "coupon_id": ("retail_coupons",),
    "customer_id": ("customers", "retail_customers"), "delivery_id": ("deliveries",), "delivery_item_id": ("delivery_items",),
    "dispatch_id": ("lot_dispatches",), "dn_id": ("debit_notes",), "dyeing_id": ("fabric_dyeings",), "dyeing_line_id": ("fabric_production_dyeing_lines",),
    "email_id": ("crm_emails",),
    "entry_id": ("purchase_entries", "production_stage_entries", "fabric_processing_entries"),
    "erp_product_id": ("products",), "erp_variant_id": ("product_variants",), "estimate_id": ("retail_estimates",),
    "fabric_id": ("fabric_production_fabrics", "lot_fabrics", "style_fabrics"),
    "from_variant_id": ("product_variants",), "from_warehouse_id": _WAREHOUSES, "to_warehouse_id": _WAREHOUSES,
    "output_warehouse_id": _WAREHOUSES, "warehouse_id": _WAREHOUSES,
    "image_id": ("style_images", "product_images"), "input_id": ("fabric_production_inputs",),
    "input_lot_id": ("inventory_lots",), "inventory_lot_id": ("inventory_lots",),
    "invoice_id": ("invoices", "retail_invoices"), "invoice_item_id": ("invoice_items", "retail_invoice_items"),
    "item_id": _ITEMS, "lead_id": ("crm_leads", "leads"),
    "line_id": ("fabric_production_dyeing_lines", "fabric_dyeing_lines", "fabric_production_receipt_lines"),
    "link_id": ("crm_lead_products",), "location_id": ("warehouse_locations",), "log_id": ("production_mistake_logs",),
    "lot_id": ("production_lots", "inventory_lots"), "lot_material_id": ("lot_materials",),
    "material_id": ("lot_materials", "lot_packing_materials"), "mis_id": ("material_issues",), "note_id": ("crm_notes",),
    "notif_id": ("notifications",), "org_id": ("crm_organizations",), "organization_id": ("crm_organizations",),
    "output_id": ("production_outputs",), "packing_id": ("lot_packing_materials",),
    "part_id": ("style_parts",), "style_part_id": ("style_parts",),
    "party_id": ("customers", "vendors"),
    "delivered_to_vendor_id": _VENDORS, "party_vendor_id": _VENDORS, "supplier_id": _VENDORS, "vendor_id": _VENDORS,
    "payment_id": ("payments", "vendor_payments", "retail_payments"), "person_id": ("crm_persons",),
    "pipeline_id": ("crm_pipelines",), "po_id": ("purchase_orders",), "proforma_id": ("proforma_invoices",), "purchase_order_id": ("purchase_orders",),
    "po_item_id": ("purchase_order_items",), "price_list_id": ("price_lists",),
    "process_id": ("process_masters", "fabric_production_processes"), "process_master_id": ("process_masters",),
    "product_id": ("products", "crm_products"), "source_product_id": ("products",), "target_product_id": ("products",),
    "production_fabric_id": ("fabric_production_fabrics",), "production_id": ("fabric_productions",),
    "production_lot_id": ("production_lots",), "purchase_entry_id": ("purchase_entries",),
    "quotation_id": ("quotations",), "quote_id": ("crm_quotes",), "return_id": ("sales_returns", "retail_returns"),
    "role_id": ("roles",),
    "row_id": ("fabric_production_knitting", "fabric_production_compacting", "fabric_production_po_yarns"),
    "rule_id": ("crm_lead_assignment_rules", "crm_lead_scoring_rules", "whatsapp_automation_rules"),
    "sales_order_id": ("sales_orders",), "so_id": ("sales_orders",), "so_item_id": ("sales_order_items",),
    "ship_to_address_id": ("customer_addresses",),
    "size_id": ("sizes",), "source_id": ("crm_lead_sources",), "spend_id": ("crm_ad_spend",),
    "staff_id": ("internal_workers",), "worker_id": ("internal_workers",),
    "stage_id": ("production_stages", "crm_pipeline_stages"), "sub_process_id": ("production_stage_sub_processes",), "style_fabric_id": ("style_fabrics",),
    "style_id": ("styles",), "sub_category_id": ("sub_categories",), "tag_id": ("crm_tags",), "task_id": ("crm_tasks",),
    "template_id": ("crm_email_templates", "whatsapp_templates"), "transaction_id": ("inventory_transactions",),
    "trim_id": ("lot_trims", "style_trims"), "type_id": ("crm_lead_types",), "unit_id": ("units",),
    "variant_id": ("product_variants",), "yarn_id": ("lot_yarns", "style_yarns"),
}
# Plural list fields check like their singular.
PLURALS = {"category_ids": "category_id", "delivery_ids": "delivery_id", "lead_ids": "lead_id", "product_ids": "product_id", "role_ids": "role_id",
           "colour_ids": "colour_id", "size_ids": "size_id",
           "loyalty_excluded_category_ids": "category_id"}
OWNER.setdefault("fabric_production_receipt_lines",
                 "JOIN fabric_production_receipts p ON p.id = x.receipt_id")


def as_uuid(value) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if isinstance(value, str) and len(value) == 36:
        try:
            return uuid.UUID(value)
        except ValueError:
            return None
    return None


async def foreign_ids(db: AsyncSession, company_id: uuid.UUID, refs: Iterable[tuple[str, object]]) -> list[str]:
    """Names of the given (field, id) refs whose record belongs to another
    company. One query for the whole request."""
    by_table: dict[str, set[uuid.UUID]] = {}
    names: dict[uuid.UUID, str] = {}
    for name, value in refs:
        key = PLURALS.get(name, name)
        tables = FIELD_TABLES.get(key)
        uid = as_uuid(value)
        if not tables or uid is None:
            continue
        names.setdefault(uid, key)
        for t in tables:
            if t in OWNER:
                by_table.setdefault(t, set()).add(uid)
    if not by_table:
        return []
    parts, params = [], {}
    for i, (table, ids) in enumerate(sorted(by_table.items())):
        joins = OWNER[table]
        owner = "p.company_id" if joins else "x.company_id"
        parts.append(f"SELECT x.id AS id, {owner} AS company_id FROM {table} x {joins} WHERE x.id = ANY(:ids{i})")
        params[f"ids{i}"] = list(ids)
    rows = (await db.execute(text(" UNION ALL ".join(parts)), params)).all()
    owners: dict[uuid.UUID, set] = {}
    for rid, cid in rows:
        owners.setdefault(rid, set()).add(cid)
    bad = []
    for uid, companies in owners.items():
        if company_id not in companies:
            bad.append(names.get(uid, "record"))
    if tenant_company(db) is not None:
        # Under row-level security another company's rows are invisible, so a
        # foreign id looks exactly like a missing one: neither is ours.
        queried = set().union(*by_table.values())
        bad.extend(names.get(uid, "record") for uid in queried - owners.keys())
    return sorted(set(bad))


async def check_refs(db: AsyncSession, company_id: uuid.UUID, **refs) -> None:
    """Raise NOT_FOUND if any given id (by field name) belongs to another
    company. Lists are allowed: check_refs(db, c, product_id=[...])."""
    flat = []
    for name, value in refs.items():
        for v in (value if isinstance(value, (list, tuple, set)) else [value]):
            if v is not None:
                flat.append((name, v))
    bad = await foreign_ids(db, company_id, flat)
    if bad:
        raise BusinessRulesError("NOT_FOUND", f"{bad[0].replace('_id', '').replace('_', ' ').capitalize()} not found")


async def owned(db: AsyncSession, model, record_id, company_id: uuid.UUID, label: str = "Record", options=()):
    """The record if it belongs to the company, else NOT_FOUND."""
    q = select(model).where(model.id == record_id, model.company_id == company_id)
    for o in options:
        q = q.options(o)
    row = (await db.execute(q)).scalar_one_or_none()
    if row is None:
        raise BusinessRulesError("NOT_FOUND", f"{label} not found")
    return row


async def owned_child(db: AsyncSession, model, record_id, company_id: uuid.UUID, label: str = "Record", options=()):
    """A child-table record (no company_id of its own) if its parent belongs
    to the company, else NOT_FOUND. Uses the OWNER joins above."""
    table = model.__tablename__
    joins = OWNER.get(table)
    if joins is None:
        raise ValueError(f"No owner path known for {table}")
    owner = "p.company_id" if joins else "x.company_id"
    ok = (await db.execute(text(f"SELECT 1 FROM {table} x {joins} WHERE x.id = :i AND {owner} = :c"),
                           {"i": record_id, "c": company_id})).first()
    if not ok:
        raise BusinessRulesError("NOT_FOUND", f"{label} not found")
    q = select(model).where(model.id == record_id)
    for o in options:
        q = q.options(o)
    return (await db.execute(q)).scalar_one()
