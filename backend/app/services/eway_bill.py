"""E-way bills for invoices (GST rule 138).

`build_payload` turns an invoice into the request of the NIC e-way bill API's
"generate e-way bill" call (API version 1.02, action GENEWAYBILL): outward
supply against a tax invoice, from the company's GSTIN and address to the
customer (its GSTIN, or "URP" when unregistered) at the ship-to address, the
invoice's totals, its goods by HSN, and Part B (transport mode, distance,
vehicle or transport document, transporter).

What is wrong with the invoice or the transport details comes back as
`problems` (nothing is filed while there are any); what is worth knowing but
allowed (e.g. under the ₹50,000 limit) comes back as `notices`.

Two providers:
- `SampleEwbProvider` (the default): makes the number itself (12 digits,
  from 99…, per company) and works out the validity as the portal does. Every
  screen and print of it says "SAMPLE - not valid for transport".
- `NicEwbProvider`: the government portal, with its login and the payload
  encrypted with the session key. Used only for GSTINs listed in
  NIC_EWB_GSTINS with all NIC_EWB_* settings present; credentials come from
  the environment only. Not yet tried against the portal's sandbox.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.domain.business_rules import BusinessRulesError

IST = ZoneInfo("Asia/Kolkata")
THRESHOLD = Decimal("50000")
TRANS_MODES = {"road": "1", "rail": "2", "air": "3", "ship": "4"}
VEHICLE_TYPES = {"regular": "R", "odc": "O"}
CANCEL_REASONS = {"duplicate": 1, "order_cancelled": 2, "data_entry_mistake": 3, "others": 4}
CANCEL_LABELS = {"duplicate": "Duplicate", "order_cancelled": "Order cancelled",
                 "data_entry_mistake": "Data entry mistake", "others": "Others"}
MODE_LABELS = {"road": "Road", "rail": "Rail", "air": "Air", "ship": "Ship"}
# Our units to the GST unit codes (UQC) the portal takes; anything else is OTH.
UQC = {
    "pcs": "PCS", "pc": "PCS", "nos": "NOS", "no": "NOS", "kg": "KGS", "kgs": "KGS", "g": "GMS", "gm": "GMS",
    "m": "MTR", "mtr": "MTR", "cm": "CMS", "dzn": "DOZ", "doz": "DOZ", "grs": "GRS", "roll": "ROL", "rol": "ROL",
    "set": "SET", "box": "BOX", "pair": "PRS", "prs": "PRS", "l": "LTR", "ltr": "LTR", "bag": "BAG",
    "ctn": "CTN", "bdl": "BDL", "bun": "BUN", "unt": "UNT", "ton": "TON",
}
# GST state codes, as the portal numbers them.
GST_STATES = {
    1: "Jammu and Kashmir", 2: "Himachal Pradesh", 3: "Punjab", 4: "Chandigarh", 5: "Uttarakhand", 6: "Haryana",
    7: "Delhi", 8: "Rajasthan", 9: "Uttar Pradesh", 10: "Bihar", 11: "Sikkim", 12: "Arunachal Pradesh",
    13: "Nagaland", 14: "Manipur", 15: "Mizoram", 16: "Tripura", 17: "Meghalaya", 18: "Assam", 19: "West Bengal",
    20: "Jharkhand", 21: "Odisha", 22: "Chhattisgarh", 23: "Madhya Pradesh", 24: "Gujarat",
    26: "Dadra and Nagar Haveli and Daman and Diu", 27: "Maharashtra", 29: "Karnataka", 30: "Goa",
    31: "Lakshadweep", 32: "Kerala", 33: "Tamil Nadu", 34: "Puducherry", 35: "Andaman and Nicobar Islands",
    36: "Telangana", 37: "Andhra Pradesh", 38: "Ladakh", 97: "Other Territory",
}
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PIN_RE = re.compile(r"^[1-9][0-9]{5}$")
DOC_NO_RE = re.compile(r"^[A-Za-z1-9][A-Za-z0-9/-]{0,15}$")
# Registered (AB12CD1234, AB121234, ABC1234), temporary (TR…/TM…), defence (DF…), Bhutan / Nepal (BP…/NP…).
VEHICLE_RE = re.compile(r"^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[A-Z]{3}[0-9]{4}|(TR|TM|DF|BP|NP)[0-9A-Z]{4,13})$")
HSN_RE = re.compile(r"^[0-9]{4,8}$")


def clean_vehicle(v: str | None) -> str | None:
    return re.sub(r"[\s-]", "", v or "").upper() or None


def validity(generated_at: datetime, distance_km: int, vehicle_type: str = "regular") -> datetime:
    """Valid for one day per 200 km (per 20 km for over-dimensional cargo),
    at least one. Each day runs to midnight of the day after the e-way bill
    is made (rule 138(10)), so N days end at 23:59:59 on the Nth day after."""
    per_day = 20 if vehicle_type == "odc" else 200
    days = max(1, math.ceil(distance_km / per_day))
    end = generated_at.astimezone(IST).date() + timedelta(days=days)
    return datetime.combine(end, time(23, 59, 59), IST)


def _money(v: Any) -> float:
    return float(Decimal(str(v or 0)).quantize(Decimal("0.01")))


def _date(d: date | None) -> str | None:
    return d.strftime("%d/%m/%Y") if d else None


def _split_address(text: str | None) -> tuple[str, str]:
    """The portal takes two address lines of up to 120 characters."""
    t = re.sub(r"\s+", " ", (text or "").replace("\n", ", ")).strip(" ,")
    if len(t) <= 120:
        return t, ""
    cut = t.rfind(",", 0, 120)
    cut = cut if cut > 40 else 120
    return t[:cut].strip(" ,"), t[cut:].strip(" ,")[:120]


def item_list(items: list[dict], intrastate: bool) -> list[dict]:
    """The invoice's lines by product, HSN, GST and unit, with qty and taxable
    value added up (free items too: goods that travel, at no value)."""
    groups: dict[tuple, dict] = {}
    for it in items:
        key = (it["product_name"], it.get("hsn") or "", Decimal(it.get("gst_rate") or 0), it.get("unit") or "")
        g = groups.setdefault(key, {"qty": Decimal("0"), "taxable": Decimal("0"), "desc": {}})
        g["qty"] += Decimal(it["qty"])
        g["taxable"] += Decimal(it.get("taxable") or 0)
        sizes = g["desc"].setdefault(it.get("colour") or "", [])
        if it.get("size") and it["size"] not in sizes:
            sizes.append(it["size"])
    out = []
    for (name, hsn, rate, unit), g in groups.items():
        half = float(rate / 2)
        out.append({
            "productName": (name or "Goods")[:100],
            # "Navy: S, M, L; Red: S" - each colour once, with its sizes.
            "productDesc": ("; ".join(f"{c}: {', '.join(z)}" if c and z else c or ", ".join(z)
                                      for c, z in g["desc"].items() if c or z) or name or "Goods")[:100],
            "hsnCode": int(hsn) if hsn.isdigit() else hsn,
            "quantity": float(g["qty"]),
            "qtyUnit": UQC.get(unit.lower(), "OTH"),
            "cgstRate": half if intrastate else 0, "sgstRate": half if intrastate else 0,
            "igstRate": 0 if intrastate else float(rate),
            "cessRate": 0, "cessNonadvol": 0,
            "taxableAmount": _money(g["taxable"]),
        })
    return out


def build_payload(ctx: dict, part_b: dict, today: date) -> tuple[dict, list[str], list[str]]:
    """The GENEWAYBILL request for an invoice, and what stops or qualifies it.

    `ctx`: company, customer, bill (billing address), ship (where the goods
    go), invoice, items (product_name, colour, size, hsn, gst_rate, unit,
    qty, taxable). `part_b`: distance_km, trans_mode, vehicle_no,
    vehicle_type, transporter_id, transporter_name, trans_doc_no,
    trans_doc_date."""
    problems: list[str] = []
    notices: list[str] = []
    co, cust, inv = ctx["company"], ctx["customer"], ctx["invoice"]
    bill, ship = ctx.get("bill"), ctx.get("ship") or ctx.get("bill")

    if inv["status"] == "cancelled":
        problems.append("The invoice is cancelled.")
    if not ctx["items"]:
        problems.append("This invoice has no lines of its own (it was made the older way, from one challan or a "
                        "whole order form). E-way bills are made for invoices of packing lists.")
    if not DOC_NO_RE.match(inv["invoice_number"] or ""):
        problems.append("The invoice no. must be up to 16 letters, digits, / or -, not starting with 0, / or -.")
    if inv["invoice_date"] > today:
        problems.append("The invoice is dated in the future.")

    gstin = (co.get("gstin") or "").upper()
    if not GSTIN_RE.match(gstin):
        problems.append("Enter the company's GSTIN in Settings → Company.")
    if not co.get("state_code"):
        problems.append("Enter the company's state code in Settings → Company.")
    if not PIN_RE.match(co.get("pincode") or ""):
        problems.append("Enter the company's 6-digit pincode in Settings → Company.")
    if not (co.get("address") or "").strip():
        problems.append("Enter the company's address in Settings → Company.")

    to_gstin = (cust.get("gstin") or "").upper()
    if to_gstin and not GSTIN_RE.match(to_gstin):
        problems.append(f"The customer's GSTIN {to_gstin} is not a valid GSTIN.")
    if ship is None:
        problems.append("The customer has no address. Add one with its pincode and state.")
    else:
        if not PIN_RE.match(ship.get("pincode") or ""):
            problems.append("The delivery address needs a 6-digit pincode.")
        if not ship.get("state_code"):
            problems.append("The delivery address needs its state (with the GST state code).")
    to_state = int(to_gstin[:2]) if GSTIN_RE.match(to_gstin) else (bill or ship or {}).get("state_code")

    no_hsn = sorted({i["product_name"] for i in ctx["items"] if not HSN_RE.match(i.get("hsn") or "")})
    if no_hsn:
        problems.append(f"Every line needs an HSN code of 4 to 8 digits. Missing on: {', '.join(no_hsn)}.")

    # Part B: how the goods travel.
    mode = part_b.get("trans_mode") or "road"
    vehicle = clean_vehicle(part_b.get("vehicle_no"))
    transporter = (part_b.get("transporter_id") or "").upper() or None
    doc_no = (part_b.get("trans_doc_no") or "").strip() or None
    doc_date = part_b.get("trans_doc_date")
    distance = part_b.get("distance_km")
    if not distance or not 1 <= int(distance) <= 4000:
        problems.append("Enter the distance: 1 to 4,000 km.")
    if transporter and not GSTIN_RE.match(transporter) and not re.fullmatch(r"[0-9]{2}[A-Z0-9]{13}", transporter):
        problems.append("The transporter ID must be its 15-character GSTIN or TRANSIN.")
    if mode == "road":
        if vehicle and not VEHICLE_RE.match(vehicle):
            problems.append(f"{vehicle} is not a vehicle no. the portal takes (e.g. TN39AB1234).")
        if not vehicle and not transporter:
            problems.append("Enter the vehicle no., or the transporter's ID to let the transporter fill it in.")
    elif not doc_no or not doc_date:
        problems.append(f"By {MODE_LABELS[mode].lower()}, enter the transport document no. and date.")
    if doc_no and len(doc_no) > 15:
        problems.append("The transport document no. can be at most 15 characters.")
    if doc_date and doc_date < inv["invoice_date"]:
        problems.append("The transport document can't be dated before the invoice.")
    if doc_date and doc_date > today:
        problems.append("The transport document is dated in the future.")

    total = Decimal(str(inv["total_amount"] or 0))
    if total < THRESHOLD:
        notices.append(f"The invoice comes to ₹{total:,.2f}, under ₹50,000: an e-way bill isn't required for it, "
                       "but you can still make one.")

    from_1, from_2 = _split_address(co.get("address"))
    to_1, to_2 = _split_address((ship or {}).get("address"))
    payload = {
        "supplyType": "O", "subSupplyType": "1", "subSupplyDesc": "",
        "docType": "INV", "docNo": inv["invoice_number"], "docDate": _date(inv["invoice_date"]),
        "fromGstin": gstin, "fromTrdName": (co.get("name") or "")[:100],
        "fromAddr1": from_1, "fromAddr2": from_2, "fromPlace": (co.get("city") or "")[:50],
        "fromPincode": int(co["pincode"]) if PIN_RE.match(co.get("pincode") or "") else None,
        "actFromStateCode": co.get("state_code"), "fromStateCode": co.get("state_code"),
        "toGstin": to_gstin if to_gstin else "URP", "toTrdName": (cust.get("name") or "")[:100],
        "toAddr1": to_1, "toAddr2": to_2, "toPlace": ((ship or {}).get("city") or "")[:50],
        "toPincode": int(ship["pincode"]) if ship and PIN_RE.match(ship.get("pincode") or "") else None,
        "actToStateCode": (ship or {}).get("state_code"), "toStateCode": to_state,
        "transactionType": 1,
        "otherValue": _money(inv.get("round_off")),
        "totalValue": _money(inv["taxable_amount"]),
        "cgstValue": _money(inv["cgst_amount"]), "sgstValue": _money(inv["sgst_amount"]),
        "igstValue": _money(inv["igst_amount"]), "cessValue": 0, "cessNonAdvolValue": 0,
        "totInvValue": _money(inv["total_amount"]),
        "transporterId": transporter or "", "transporterName": (part_b.get("transporter_name") or "")[:100],
        "transDocNo": doc_no or "", "transMode": TRANS_MODES.get(mode, "1"),
        "transDistance": str(int(distance)) if distance else "",
        "transDocDate": _date(doc_date) or "",
        "vehicleNo": vehicle or "", "vehicleType": VEHICLE_TYPES.get(part_b.get("vehicle_type") or "regular", "R"),
        "itemList": item_list(ctx["items"], bool(inv.get("intrastate"))),
    }
    return payload, problems, notices


# ── Providers ────────────────────────────────────────────────────────────────

def _portal_time(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d/%m/%Y %I:%M:%S %p")


def parse_portal_time(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.strptime(text.strip(), "%d/%m/%Y %I:%M:%S %p").replace(tzinfo=IST)


class SampleEwbProvider:
    """Makes sample e-way bills here, without the portal: a 12-digit number
    from 990000000001 on, per company, and the validity the portal would
    give. Not valid for transport, and said so wherever it is shown."""
    name = "sample"

    def __init__(self, next_number: int):
        self.next_number = next_number

    async def generate(self, payload: dict, now: datetime) -> dict:
        valid = validity(now, int(payload["transDistance"]), "odc" if payload.get("vehicleType") == "O" else "regular")
        return {"ewayBillNo": f"99{self.next_number:010d}", "ewayBillDate": _portal_time(now),
                "validUpto": _portal_time(valid), "alert": "SAMPLE - not valid for transport"}

    async def cancel(self, ewb_no: str, reason: str, remark: str, now: datetime) -> dict:
        return {"ewayBillNo": ewb_no, "cancelDate": _portal_time(now)}


class NicEwbProvider:
    """The government e-way bill portal. Login (ACCESSTOKEN) sends the
    password and a fresh 32-byte app key encrypted with the portal's RSA
    public key; the session key (SEK) comes back encrypted with the app key.
    Each request's JSON is base64-encoded, AES-256-ECB encrypted with the SEK
    and base64-encoded again; the reply's data is decrypted the same way."""
    name = "nic"

    def __init__(self, settings, gstin: str):
        self.s = settings
        self.gstin = gstin

    # Encryption (kept separate so it can be checked without the portal).
    @staticmethod
    def aes_encrypt(key: bytes, data: bytes) -> str:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        padder = padding.PKCS7(128).padder()
        enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        return base64.b64encode(enc.update(padder.update(data) + padder.finalize()) + enc.finalize()).decode()

    @staticmethod
    def aes_decrypt(key: bytes, data_b64: str) -> bytes:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        raw = dec.update(base64.b64decode(data_b64)) + dec.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(raw) + unpadder.finalize()

    def _rsa(self, data: bytes) -> str:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
        key = serialization.load_pem_public_key(self.s.NIC_EWB_PUBLIC_KEY.encode())
        return base64.b64encode(key.encrypt(data, rsa_padding.PKCS1v15())).decode()

    def _headers(self, token: str | None = None) -> dict:
        h = {"client-id": self.s.NIC_EWB_CLIENT_ID, "client-secret": self.s.NIC_EWB_CLIENT_SECRET,
             "gstin": self.gstin, "Content-Type": "application/json"}
        if token:
            h["authtoken"] = token
        return h

    async def _login(self, client) -> tuple[str, bytes]:
        app_key = os.urandom(32)
        r = await client.post(f"{self.s.NIC_EWB_BASE_URL.rstrip('/')}/ewayapi/auth/", headers=self._headers(), json={
            "action": "ACCESSTOKEN", "username": self.s.NIC_EWB_USERNAME,
            "password": self._rsa(self.s.NIC_EWB_PASSWORD.encode()),
            "app_key": self._rsa(base64.b64encode(app_key))})
        body = r.json()
        if str(body.get("status")) != "1":
            raise BusinessRulesError("EWB_PORTAL", f"The e-way bill portal refused the login: {body.get('error') or r.text[:200]}")
        return body["authtoken"], self.aes_decrypt(app_key, body["sek"])

    async def _call(self, action: str, data: dict) -> dict:
        import httpx
        async with httpx.AsyncClient(timeout=60) as client:
            token, sek = await self._login(client)
            enc = self.aes_encrypt(sek, base64.b64encode(json.dumps(data).encode()))
            r = await client.post(f"{self.s.NIC_EWB_BASE_URL.rstrip('/')}/ewayapi/", headers=self._headers(token),
                                  json={"action": action, "data": enc})
        body = r.json()
        if str(body.get("status")) != "1":
            detail = body.get("error")
            try:
                detail = base64.b64decode(detail).decode()
            except Exception:
                pass
            raise BusinessRulesError("EWB_PORTAL", f"The e-way bill portal refused it: {str(detail)[:300]}")
        return json.loads(base64.b64decode(self.aes_decrypt(sek, body["data"])))

    async def generate(self, payload: dict, now: datetime) -> dict:
        return await self._call("GENEWAYBILL", payload)

    async def cancel(self, ewb_no: str, reason: str, remark: str, now: datetime) -> dict:
        return await self._call("CANEWB", {"ewbNo": int(ewb_no), "cancelRsnCode": CANCEL_REASONS[reason],
                                           "cancelRmrk": remark})


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


# ── Service ──────────────────────────────────────────────────────────────────

class EwayBillService:
    """E-way bills of a company's invoices: check, make, cancel, list."""

    CANCEL_HOURS = 24

    def __init__(self, db):
        self.db = db

    async def invoice(self, invoice_id, company_id, lock: bool = False):
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from app.models.sales import Invoice
        q = (select(Invoice).options(selectinload(Invoice.items))
             .where(Invoice.id == invoice_id, Invoice.company_id == company_id))
        if lock:
            q = q.with_for_update(of=Invoice)
        inv = (await self.db.execute(q)).scalar_one_or_none()
        if inv is None:
            raise BusinessRulesError("NOT_FOUND", "Invoice not found")
        return inv

    async def bills(self, invoice_id) -> list:
        from sqlalchemy import select
        from app.models.sales import EwayBill
        return list((await self.db.execute(
            select(EwayBill).where(EwayBill.invoice_id == invoice_id).order_by(EwayBill.created_at.desc()))).scalars())

    async def active(self, invoice_id):
        return next((b for b in await self.bills(invoice_id) if b.status == "generated"), None)

    async def context(self, inv) -> dict:
        """What the e-way bill needs from the invoice, the company and the customer."""
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from app.models.company import Company
        from app.models.master import Colour, Product, ProductVariant, Size, Unit
        from app.models.sales import Customer, SalesOrder
        co = (await self.db.execute(select(Company).where(Company.id == inv.company_id))).scalar_one()
        cust = (await self.db.execute(select(Customer).options(selectinload(Customer.addresses))
                                      .where(Customer.id == inv.customer_id))).scalar_one()
        addrs = list(cust.addresses)
        bill = (next((a for a in addrs if a.address_type == "billing" and a.is_default), None)
                or next((a for a in addrs if a.address_type == "billing"), None)
                or next((a for a in addrs if a.is_default), None) or (addrs[0] if addrs else None))
        ship_id = inv.ship_to_address_id
        if ship_id is None and inv.sales_order_id:
            ship_id = (await self.db.execute(select(SalesOrder.ship_to_address_id)
                                             .where(SalesOrder.id == inv.sales_order_id))).scalar()
        ship = next((a for a in addrs if a.id == ship_id), None) if ship_id else None

        def addr(a):
            if a is None:
                return None
            return {"address": ", ".join(x for x in (a.line1, a.line2) if x), "city": a.city, "pincode": (a.pincode or "").strip(),
                    "state": a.state, "state_code": a.state_code}

        items = []
        if inv.items:
            pids = {i.product_id for i in inv.items}
            vids = {i.variant_id for i in inv.items if i.variant_id}
            uids = {i.unit_id for i in inv.items}
            names = dict((await self.db.execute(select(Product.id, Product.name).where(Product.id.in_(pids)))).all())
            units = dict((await self.db.execute(select(Unit.id, Unit.abbreviation).where(Unit.id.in_(uids)))).all())
            variants = {}
            if vids:
                for vid, colour, size in (await self.db.execute(
                        select(ProductVariant.id, Colour.name, Size.name)
                        .outerjoin(Colour, Colour.id == ProductVariant.colour_id)
                        .outerjoin(Size, Size.id == ProductVariant.size_id)
                        .where(ProductVariant.id.in_(vids)))).all():
                    variants[vid] = (colour, size)
            for i in sorted(inv.items, key=lambda x: x.line_no):
                colour, size = variants.get(i.variant_id, (None, None))
                items.append({"product_name": names.get(i.product_id) or "Goods", "colour": colour, "size": size,
                              "hsn": (i.hsn_code or "").strip(), "gst_rate": i.gst_rate, "unit": units.get(i.unit_id) or "",
                              "qty": i.quantity, "taxable": i.taxable_amount})
        return {
            "company": {"name": co.name, "gstin": co.gstin, "address": co.address, "city": co.city,
                        "pincode": (co.pincode or "").strip(), "state": co.state, "state_code": co.state_code},
            "customer": {"name": cust.legal_name, "gstin": (cust.gstin or "").strip() or None},
            "bill": addr(bill), "ship": addr(ship) or addr(bill),
            "invoice": {"invoice_number": inv.invoice_number, "invoice_date": inv.invoice_date, "status": inv.status,
                        "intrastate": inv.intrastate if inv.intrastate is not None else not inv.igst_amount,
                        "taxable_amount": inv.taxable_amount, "cgst_amount": inv.cgst_amount,
                        "sgst_amount": inv.sgst_amount, "igst_amount": inv.igst_amount,
                        "round_off": inv.round_off, "total_amount": inv.total_amount},
            "items": items,
        }

    @staticmethod
    def defaults(inv) -> dict:
        """Part B filled in from the invoice's own transport details."""
        return {"distance_km": None, "trans_mode": "road", "vehicle_no": clean_vehicle(inv.vehicle_number),
                "vehicle_type": "regular", "transporter_id": None, "transporter_name": inv.transport_name,
                "trans_doc_no": inv.lr_number, "trans_doc_date": inv.lr_date}

    async def provider_for(self, company):
        from sqlalchemy import func, select
        from app.core.config import settings
        from app.models.sales import EwayBill
        if settings.nic_ewb_enabled_for(company["gstin"]):
            return NicEwbProvider(settings, company["gstin"].upper())
        last = (await self.db.execute(select(func.max(EwayBill.ewb_no)).where(
            EwayBill.company_id == company["id"], EwayBill.provider == "sample"))).scalar()
        return SampleEwbProvider(int(last[2:]) + 1 if last else 1)

    async def check(self, invoice_id, company_id, part_b: dict, today: date) -> dict:
        inv = await self.invoice(invoice_id, company_id)
        ctx = await self.context(inv)
        payload, problems, notices = build_payload(ctx, part_b, today)
        live = await self.active(inv.id)
        if live:
            problems.insert(0, f"This invoice already has e-way bill {live.ewb_no}. Cancel it first to make another.")
        from app.core.config import settings
        provider = "nic" if settings.nic_ewb_enabled_for(ctx["company"]["gstin"]) else "sample"
        if provider == "sample":
            notices.append("Sample e-way bill: made here, not on the government portal. Not valid for transport.")
        return {"payload": payload, "problems": problems, "notices": notices, "provider": provider}

    async def generate(self, invoice_id, company_id, part_b: dict, user_id, today: date):
        from app.models.sales import EwayBill
        inv = await self.invoice(invoice_id, company_id, lock=True)
        live = await self.active(inv.id)
        if live:
            raise BusinessRulesError("EWB_EXISTS", f"This invoice already has e-way bill {live.ewb_no}. Cancel it first to make another.")
        ctx = await self.context(inv)
        payload, problems, _notices = build_payload(ctx, part_b, today)
        if problems:
            raise BusinessRulesError("EWB_INVALID", " ".join(problems))
        provider = await self.provider_for({**ctx["company"], "id": company_id})
        now = now_utc()
        resp = await provider.generate(payload, now)
        made = parse_portal_time(resp.get("ewayBillDate")) or now
        bill = EwayBill(
            company_id=company_id, invoice_id=inv.id, ewb_no=str(resp["ewayBillNo"]), ewb_date=made,
            valid_upto=parse_portal_time(resp.get("validUpto")), status="generated", provider=provider.name,
            distance_km=int(part_b["distance_km"]), trans_mode=part_b.get("trans_mode") or "road",
            vehicle_no=clean_vehicle(part_b.get("vehicle_no")), vehicle_type=part_b.get("vehicle_type") or "regular",
            transporter_id=(part_b.get("transporter_id") or "").upper() or None,
            transporter_name=part_b.get("transporter_name") or None,
            trans_doc_no=(part_b.get("trans_doc_no") or "").strip() or None, trans_doc_date=part_b.get("trans_doc_date"),
            request_json=payload, response_json=resp, created_by=user_id, created_at=now, updated_at=now)
        self.db.add(bill)
        # The invoice keeps the vehicle it went on, if it had none.
        if bill.vehicle_no and not inv.vehicle_number:
            inv.vehicle_number = bill.vehicle_no
            inv.updated_at = now
        await self.db.flush()
        return bill

    async def cancel(self, invoice_id, company_id, reason: str, remark: str):
        inv = await self.invoice(invoice_id, company_id, lock=True)
        bill = await self.active(inv.id)
        if bill is None:
            raise BusinessRulesError("EWB_NONE", "This invoice has no e-way bill to cancel.")
        now = now_utc()
        if now - bill.ewb_date > timedelta(hours=self.CANCEL_HOURS):
            raise BusinessRulesError(
                "EWB_CANCEL_WINDOW",
                f"E-way bill {bill.ewb_no} was made on {bill.ewb_date.astimezone(IST):%d %b %Y, %I:%M %p}. "
                "An e-way bill can only be cancelled within 24 hours of making it.")
        if bill.provider == "nic":
            from app.core.config import settings
            company_gstin = (bill.request_json or {}).get("fromGstin", "")
            if not settings.nic_ewb_enabled_for(company_gstin):
                raise BusinessRulesError("EWB_NOT_CONFIGURED", "The e-way bill portal isn't set up any more, so it can't be cancelled here.")
            await NicEwbProvider(settings, company_gstin).cancel(bill.ewb_no, reason, remark, now)
        else:
            await SampleEwbProvider(0).cancel(bill.ewb_no, reason, remark, now)
        bill.status = "cancelled"
        bill.cancelled_at = now
        bill.cancel_reason = reason
        bill.cancel_remark = remark
        bill.updated_at = now
        await self.db.flush()
        return bill

    @classmethod
    def can_cancel(cls, bill) -> bool:
        return bill.status == "generated" and now_utc() - bill.ewb_date <= timedelta(hours=cls.CANCEL_HOURS)


def print_data(bill, payload: dict) -> dict:
    """The printed e-way bill (form EWB-01), from what was sent and received."""
    def state(code):
        return f"{GST_STATES.get(code, '—')} ({code:02d})" if isinstance(code, int) else "—"
    p = payload or {}
    return {
        "sample": bill.provider == "sample", "cancelled": bill.status == "cancelled",
        "ewb_no": " ".join(bill.ewb_no[i:i + 4] for i in range(0, len(bill.ewb_no), 4)),
        "ewb_date": bill.ewb_date.astimezone(IST).strftime("%d/%m/%Y %I:%M %p"),
        "valid_upto": bill.valid_upto.astimezone(IST).strftime("%d/%m/%Y %I:%M %p") if bill.valid_upto else "—",
        "cancelled_at": bill.cancelled_at.astimezone(IST).strftime("%d/%m/%Y %I:%M %p") if bill.cancelled_at else None,
        "cancel_reason": CANCEL_LABELS.get(bill.cancel_reason or "", bill.cancel_reason), "cancel_remark": bill.cancel_remark,
        "generated_by": p.get("fromGstin"), "doc": f"Tax Invoice - {p.get('docNo')} - {p.get('docDate')}",
        "supply": "Outward - Supply", "transaction": "Regular",
        "mode": MODE_LABELS.get(bill.trans_mode, bill.trans_mode), "distance": bill.distance_km,
        "from": {"gstin": p.get("fromGstin"), "name": p.get("fromTrdName"), "state": state(p.get("fromStateCode")),
                 "address": ", ".join(x for x in (p.get("fromAddr1"), p.get("fromAddr2"), p.get("fromPlace")) if x),
                 "pincode": p.get("fromPincode"), "act_state": state(p.get("actFromStateCode"))},
        "to": {"gstin": p.get("toGstin"), "name": p.get("toTrdName"), "state": state(p.get("toStateCode")),
               "address": ", ".join(x for x in (p.get("toAddr1"), p.get("toAddr2"), p.get("toPlace")) if x),
               "pincode": p.get("toPincode"), "act_state": state(p.get("actToStateCode"))},
        "items": [{"hsn": i.get("hsnCode"), "name": i.get("productName"), "desc": i.get("productDesc"),
                   "qty": f"{i.get('quantity'):g} {i.get('qtyUnit')}", "taxable": f"{i.get('taxableAmount'):,.2f}",
                   # C+S+I+Cess+Cess non-advol, every part shown as on the form.
                   "rates": f"{i.get('cgstRate') or 0:g}+{i.get('sgstRate') or 0:g}+{i.get('igstRate') or 0:g}"
                            f"+{i.get('cessRate') or 0:g}+{i.get('cessNonadvol') or 0:g}"} for i in p.get("itemList") or []],
        "totals": [(k, f"{p.get(f, 0):,.2f}") for k, f in (
            ("Taxable amount", "totalValue"), ("CGST", "cgstValue"), ("SGST", "sgstValue"), ("IGST", "igstValue"),
            ("Cess", "cessValue"), ("Other", "otherValue"), ("Total invoice value", "totInvValue"))],
        "transporter": " & ".join(x for x in (bill.transporter_id, bill.transporter_name) if x) or "—",
        "trans_doc": " & ".join(x for x in (bill.trans_doc_no, bill.trans_doc_date.strftime("%d/%m/%Y") if bill.trans_doc_date else None) if x) or "—",
        "vehicle": bill.vehicle_no or "—", "vehicle_type": "Over dimensional cargo" if bill.vehicle_type == "odc" else "Regular",
        "from_place": p.get("fromPlace") or "—",
    }
