"""The starter setup every company gets: units, stores, processes, document
numbering, categories, trim types, colours, sizes, the CRM pipeline and lead
settings, and retail settings.

Only configuration, never business data (no products, styles, vendors,
customers, stock, orders or money). Each list is the one the app already used
(seed.py and the migrations that gave every existing company its defaults:
004, 021, 023, 035, 044, 074, 077, 079), so a new company starts with the same
names as the first one.

initialize_company() is safe to run any number of times: every insert skips
rows that already exist, so a second run adds nothing. It runs inside the
caller's transaction; if anything fails, the caller's rollback removes it all.
"""
from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

UNITS = [
    ("kg", "Kilogram", "weight"), ("g", "Gram", "weight"),
    ("m", "Metre", "length"), ("cm", "Centimetre", "length"),
    ("pcs", "Pieces", "piece"), ("dzn", "Dozen", "piece"), ("grs", "Gross", "piece"),
    ("roll", "Roll", "piece"), ("set", "Set", "piece"),
]

WAREHOUSES = [
    ("Main Warehouse", "WH-MAIN"), ("Yarn Store", "WH-YARN"), ("Fabric Store", "WH-FAB"),
    ("Trim Store", "WH-TRIM"), ("Packing Store", "WH-PACK"),
    ("Finished Goods Store", "WH-FG"), ("Rejection Store", "WH-REJ"),
]

GARMENT_PROCESSES = [
    "Knitting", "Dyeing", "Compacting", "Printing", "Cutting", "Making",
    "Fusing", "Stitching", "Trimming", "Checking", "Ironing", "Packing",
]
# Processes also used on fabric (migration 079's rule).
BOTH_PROCESSES = {"knitting", "dyeing", "compacting", "finishing", "printing", "washing", "raising", "heat setting"}
FABRIC_STEPS = ["Knitting", "Dyeing", "Compacting", "Finishing"]

DOCUMENT_SEQUENCES = [
    ("purchase_order", "PO"), ("purchase_entry", "GRN"), ("purchase_return", "PRN"),
    ("sales_order", "SO"), ("quotation", "QT"), ("invoice", "INV"),
    ("delivery", "DEL"), ("credit_note", "CN"), ("stock_transfer", "STT"),
    ("stock_adjustment", "ADJ"), ("production_lot", "LOT"),
    ("material_issue", "MIS"), ("production_entry", "PE"),
    ("job_work_challan", "JWC"),
]

# The kind each default category belongs to (it is offered as a sub-category
# only under that kind).
CATEGORIES = [("Yarn", "yarn"), ("Fabric", "fabric"), ("Trim", "trim"),
              ("Packing Material", "packing"), ("Finished Goods", "finished_good")]
SUB_CATEGORIES = [
    ("Yarn", "Viscose Lycra Yarn"), ("Yarn", "Ring Lycra Yarn"),
    ("Fabric", "Single Jersey"), ("Fabric", "Double Jersey"), ("Fabric", "Rib Fabric"),
    ("Trim", "Buttons"), ("Trim", "Elastic"), ("Trim", "Zipper"), ("Trim", "Label"),
    ("Packing Material", "Inner Card"), ("Packing Material", "Poly Bag"), ("Packing Material", "Carton"),
]
TRIM_TYPES = [
    "Elastic", "Thread / Cone", "Button", "Zipper", "Label", "Tag", "Tape", "Drawcord",
    "Lace", "Interlining", "Velcro", "Snap / Rivet / Eyelet", "Patch / Badge", "Piping",
]

COLOURS = [
    ("White", "#FFFFFF"), ("Black", "#000000"), ("Pink", "#FFC0CB"),
    ("Navy Blue", "#001F5B"), ("Red", "#CC0000"), ("Grey", "#808080"),
    ("Brown", "#795548"), ("Yellow", "#FFEB3B"), ("Green", "#2E7D32"),
    ("Orange", "#E65100"),
]
SIZES = [("XS", 1), ("S", 2), ("M", 3), ("L", 4), ("XL", 5), ("XXL", 6), ("XXXL", 7),
         ("3M", 10), ("6M", 11), ("9M", 12), ("12M", 13), ("18M", 14), ("24M", 15)]

PIPELINE_NAME = "Sales Pipeline"
PIPELINE_STAGES = [  # name, code, probability, order, is_won, is_lost
    ("New", "new", 20, 1, False, False),
    ("Qualified", "qualified", 40, 2, False, False),
    ("Proposal", "proposal", 60, 3, False, False),
    ("Negotiation", "negotiation", 80, 4, False, False),
    ("Won", "won", 100, 5, True, False),
    ("Lost", "lost", 0, 6, False, True),
]
LEAD_SOURCES = ["Website", "Cold Call", "Email", "Referral", "Social Media", "Trade Show", "Other",
                "WhatsApp", "Instagram", "Facebook", "Google", "Direct"]
LEAD_TYPES = ["New Business", "Existing Business", "Upsell", "Renewal"]
FOLLOW_UP_TYPES = ["Phone Call", "Email", "Meeting", "WhatsApp", "Catalogue Sent", "Quotation Sent",
                   "Sample Sent", "Price Discussion", "Payment Discussion", "Note", "Task", "Other"]
LEAD_SCORING_RULES = [  # category, code, label, weight
    ("requirement", "requirement.quantity_specified", "Specific quantity mentioned", 20),
    ("requirement", "requirement.product_specified", "Specific product/category mentioned", 10),
    ("requirement", "requirement.detailed", "Detailed requirement description", 10),
    ("intent", "intent.direct_enquiry", "Direct enquiry / phone contact", 15),
    ("intent", "intent.quotation_request", "Quotation requested", 15),
    ("intent", "intent.sample_request", "Sample requested", 15),
    ("intent", "intent.catalogue_request", "Generic catalogue request", 5),
    ("contact", "contact.valid_phone", "Valid phone number", 10),
    ("contact", "contact.valid_email", "Valid email address", 5),
    ("contact", "contact.business_email", "Business email domain", 5),
    ("contact", "contact.missing_phone", "Phone number missing", -15),
    ("business", "business.company_identified", "Company name identified", 5),
    ("business", "business.gst_available", "GST number available", 5),
    ("location", "location.preferred", "Preferred service area", 10),
    ("location", "location.secondary", "Secondary service area", 5),
    ("location", "location.non_serviceable", "Outside serviceable area", -10),
    ("repeat", "repeat.previous_enquiry", "Repeat contact — previous enquiry found", 15),
    ("quality", "quality.detailed_message", "Detailed, high-quality message", 10),
    ("quality", "quality.vague_message", "Very vague message", 0),
]


async def _add(db: AsyncSession, sql: str, **params) -> int:
    result = await db.execute(text(sql), params)
    return max(result.rowcount or 0, 0)


ALL_SECTIONS = frozenset({
    "units", "warehouses", "processes", "fabric_processes", "document_numbering",
    "categories", "trim_types", "colours", "sizes", "crm", "retail", "bank_accounts",
})
# What seed.py has always re-applied on every start (the rest reached existing
# companies once, through migrations, and must not reappear after a restart
# if a company deleted them).
SEED_SECTIONS = frozenset({"units", "warehouses", "processes", "document_numbering", "categories", "colours", "sizes"})


async def initialize_company(db: AsyncSession, company_id, sections=ALL_SECTIONS) -> dict[str, int]:
    """Add whatever starter setup the company is missing. Returns how many rows
    were added per item (all zeros when it is already complete)."""
    c = str(company_id)
    added: dict[str, int] = {}
    want = set(sections).__contains__

    def bump(key: str, n: int) -> None:
        added[key] = added.get(key, 0) + n

    for abbr, name, utype in (UNITS if want("units") else []):
        bump("units", await _add(db, """
            INSERT INTO units (id, company_id, name, abbreviation, unit_type)
            VALUES (:id, :c, :name, :abbr, :utype)
            ON CONFLICT (company_id, abbreviation) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, name=name, abbr=abbr, utype=utype))

    for name, code in (WAREHOUSES if want("warehouses") else []):
        bump("warehouses", await _add(db, """
            INSERT INTO warehouses (id, company_id, name, code, is_active)
            VALUES (:id, :c, :name, :code, true)
            ON CONFLICT (company_id, code) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, name=name, code=code))

    for i, name in enumerate(GARMENT_PROCESSES if want("processes") else []):
        bump("processes", await _add(db, """
            INSERT INTO process_masters (id, company_id, name, sort_order, is_active, created_at, used_for)
            SELECT :id, :c, CAST(:name AS varchar), :s, true, now(), :used_for
            WHERE NOT EXISTS (SELECT 1 FROM process_masters
                              WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:name AS varchar)))
        """, id=str(uuid.uuid4()), c=c, name=name, s=i,
            used_for="both" if name.lower() in BOTH_PROCESSES else "garment"))
    for i, name in enumerate(FABRIC_STEPS if want("fabric_processes") else []):
        bump("processes", await _add(db, """
            INSERT INTO process_masters (id, company_id, name, default_unit, sort_order, is_active, created_at, used_for)
            SELECT :id, :c, CAST(:name AS varchar), 'kg', :s, true, now(), 'fabric'
            WHERE NOT EXISTS (SELECT 1 FROM process_masters
                              WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:name AS varchar)))
        """, id=str(uuid.uuid4()), c=c, name=name, s=100 + i))

    for doc_type, prefix in (DOCUMENT_SEQUENCES if want("document_numbering") else []):
        bump("document_numbering", await _add(db, """
            INSERT INTO document_sequences (company_id, document_type, prefix, separator, year_format, next_number, padding)
            VALUES (:c, :dt, :prefix, '/', 'YY', 1, 4)
            ON CONFLICT (company_id, document_type) DO NOTHING
        """, c=c, dt=doc_type, prefix=prefix))

    for name, kind in (CATEGORIES if want("categories") else []):
        bump("categories", await _add(db, """
            INSERT INTO categories (id, company_id, name, product_type)
            SELECT :id, :c, CAST(:n AS varchar), :k
            WHERE NOT EXISTS (SELECT 1 FROM categories
                              WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:n AS varchar)))
        """, id=str(uuid.uuid4()), c=c, n=name, k=kind))
    for cat, sub in (SUB_CATEGORIES if want("categories") else []):
        bump("sub_categories", await _add(db, """
            INSERT INTO sub_categories (id, company_id, category_id, name)
            SELECT :id, :c, cat.id, CAST(:sub AS varchar)
            FROM categories cat
            WHERE cat.company_id = CAST(:c AS uuid) AND cat.name = :cat
              AND NOT EXISTS (SELECT 1 FROM sub_categories s
                              WHERE s.category_id = cat.id AND lower(s.name) = lower(CAST(:sub AS varchar)))
            LIMIT 1
        """, id=str(uuid.uuid4()), c=c, cat=cat, sub=sub))
    for name in (TRIM_TYPES if want("trim_types") else []):
        bump("trim_types", await _add(db, """
            INSERT INTO categories (id, company_id, name, product_type)
            SELECT :id, :c, CAST(:n AS varchar), 'trim'
            WHERE NOT EXISTS (SELECT 1 FROM categories
                              WHERE company_id = CAST(:c AS uuid) AND lower(name) = lower(CAST(:n AS varchar)))
        """, id=str(uuid.uuid4()), c=c, n=name))

    for name, hex_code in (COLOURS if want("colours") else []):
        bump("colours", await _add(db, """
            INSERT INTO colours (id, company_id, name, hex_code) VALUES (:id, :c, :n, :h)
            ON CONFLICT (company_id, name) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, n=name, h=hex_code))
    for name, sort in (SIZES if want("sizes") else []):
        bump("sizes", await _add(db, """
            INSERT INTO sizes (id, company_id, name, sort_order) VALUES (:id, :c, :n, :s)
            ON CONFLICT (company_id, name) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, n=name, s=sort))

    if want("bank_accounts"):
        # A cash account to receive and pay money from (098).
        bump("bank_accounts", await _add(db, """
            INSERT INTO company_bank_accounts (id, company_id, name, kind, show_on_invoice, created_at, updated_at)
            SELECT :id, :c, 'Cash', 'cash', false, now(), now()
            WHERE NOT EXISTS (SELECT 1 FROM company_bank_accounts
                              WHERE company_id = CAST(:c AS uuid) AND lower(name) = 'cash')
        """, id=str(uuid.uuid4()), c=c))

    if want("crm"):
        await _crm(db, c, bump)
    if want("retail"):
        await _retail(db, c, bump)
    await db.flush()
    return added


async def _crm(db: AsyncSession, c: str, bump) -> None:
    bump("crm_pipeline", await _add(db, """
        INSERT INTO crm_pipelines (id, company_id, name, is_default, rotten_days)
        SELECT :id, :c, :name, true, 30
        WHERE NOT EXISTS (SELECT 1 FROM crm_pipelines WHERE company_id = CAST(:c AS uuid))
    """, id=str(uuid.uuid4()), c=c, name=PIPELINE_NAME))
    # Stages are added together, only to a pipeline that has none, so a
    # pipeline the company has already customised is never touched.
    has_stages = (await db.execute(text("""
        SELECT EXISTS (SELECT 1 FROM crm_pipeline_stages s JOIN crm_pipelines p ON p.id = s.pipeline_id
                       WHERE p.company_id = CAST(:c AS uuid) AND p.name = :pipeline)
    """), {"c": c, "pipeline": PIPELINE_NAME})).scalar()
    if not has_stages:
        for name, code, prob, order, is_won, is_lost in PIPELINE_STAGES:
            bump("crm_pipeline_stages", await _add(db, """
                INSERT INTO crm_pipeline_stages (id, pipeline_id, name, code, probability, sort_order, is_won, is_lost)
                SELECT :id, p.id, :name, :code, :prob, :ord, :won, :lost
                FROM crm_pipelines p WHERE p.company_id = CAST(:c AS uuid) AND p.name = :pipeline
                LIMIT 1
            """, id=str(uuid.uuid4()), c=c, name=name, code=code, prob=prob, ord=order,
                won=is_won, lost=is_lost, pipeline=PIPELINE_NAME))
    for name in LEAD_SOURCES:
        bump("crm_lead_sources", await _add(db, """
            INSERT INTO crm_lead_sources (id, company_id, name) VALUES (:id, :c, :n)
            ON CONFLICT (company_id, name) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, n=name))
    for name in LEAD_TYPES:
        bump("crm_lead_types", await _add(db, """
            INSERT INTO crm_lead_types (id, company_id, name)
            SELECT :id, :c, CAST(:n AS varchar)
            WHERE NOT EXISTS (SELECT 1 FROM crm_lead_types WHERE company_id = CAST(:c AS uuid) AND name = CAST(:n AS varchar))
        """, id=str(uuid.uuid4()), c=c, n=name))
    for name in FOLLOW_UP_TYPES:
        bump("crm_follow_up_types", await _add(db, """
            INSERT INTO crm_follow_up_types (id, company_id, name)
            SELECT :id, :c, CAST(:n AS varchar)
            WHERE NOT EXISTS (SELECT 1 FROM crm_follow_up_types WHERE company_id = CAST(:c AS uuid) AND name = CAST(:n AS varchar))
        """, id=str(uuid.uuid4()), c=c, n=name))
    for category, code, label, weight in LEAD_SCORING_RULES:
        bump("crm_lead_scoring_rules", await _add(db, """
            INSERT INTO crm_lead_scoring_rules (id, company_id, category, code, label, weight, created_at, updated_at)
            VALUES (:id, :c, :cat, :code, :label, :w, now(), now())
            ON CONFLICT (company_id, code) DO NOTHING
        """, id=str(uuid.uuid4()), c=c, cat=category, code=code, label=label, w=weight))



async def _retail(db: AsyncSession, c: str, bump) -> None:
    """Counter sales come out of the finished-goods store."""
    bump("retail_settings", await _add(db, """
        INSERT INTO retail_settings (company_id, warehouse_id, updated_at)
        SELECT CAST(:c AS uuid), (
            SELECT w.id FROM warehouses w WHERE w.company_id = CAST(:c AS uuid)
            ORDER BY (w.material_type = 'finished_good') DESC NULLS LAST, (w.code = 'WH-FG') DESC, w.name
            LIMIT 1
        ), now()
        ON CONFLICT DO NOTHING
    """, c=c))
