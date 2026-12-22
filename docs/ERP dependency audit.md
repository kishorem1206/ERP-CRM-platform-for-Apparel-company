# ERP dependency audit

Scope: the ERP without CRM. Runs on the local stack only, in QA Test Co A, with QA Test Co B used for the isolation checks. PERFECT APPAREL and production are only ever read.

Rule: a dependency counts as Passed only when the whole chain is shown working: master record → reference by id → API → screen → transaction → stored row → downstream module. Defects are written down here with their root cause before anything is fixed.

Phase 1 (discovery) is in the approved plan: module inventory, database inventory, dependency matrix, flows, SKU map, metric map, gaps G1–G8 and questions H1–H4.

---

## Phase 2 — master data dependencies (2026-12-22)

**Harness:** `qa-evidence/harness/audit-masters.mjs`. It works through the API and the screens, and checks every result against the database with psql.

**Evidence:** `qa-evidence/audit/audit-masters-<tag>.json`, one row per check.

**Final run (tag 62A23):** 57 PASS, 5 FAIL, 4 INFO. An earlier run (tag 6E25F) gave the same results.

**Runs that don't count:** the first two runs failed because of my own script errors:
- a vendor needs a contact;
- a style already makes its SKUs, so my script got a 409 when it tried to make them again;
- my expected SKU counts were wrong.

These were fixed in the script and are not app defects.

**Test data:** each run makes a tagged set in QA Co A: two colours, two sizes, a brand, a category, a warehouse, a style with its product, a price list, a customer and a vendor. Records start with "Au…". Afterwards:
- order forms are cancelled and lots deleted;
- the customer and product are left switched off;
- the invoice, packing list, stock-in and PO stay as tagged QA records.

### Matrix

| Master | Dependent | Expected | Result | Evidence |
|---|---|---|---|---|
| Colour, size, brand, category, warehouse, price list, customer, vendor | Create API | 201 and a stored row | PASS | ids in JSON; psql |
| Style | Products | A finished-goods product is made for the style | PASS | `products.product_type='finished_good'` |
| Style | SKUs | — | INFO | The style makes **every size × colour SKU** when it is created (4 for 2×2). Phase 1 §E said SKUs were made on demand; that was wrong for styles |
| Product | Brand, category, unit, HSN | Stored by id | PASS | psql |
| SKU | Colour and size | Stored by id; text is Name-size-colour | PASS | `Au-Style-…-AS…-AuRed…` |
| SKU | Same colour + size again | Refused | PASS | 409 |
| Customer | Order form defaults | The customer's price list | PASS | `/sales/orders/form-context` |
| Price list | SKU picker rate | Rate from the customer's list (111) | PASS | `rate_source=price_list` |
| Brand / colour | SKU picker filters | 4 SKUs for the brand; only the 2 blue ones | PASS | |
| Warehouse | Stock-in → balance | Ledger row; balance 20 | PASS | `inventory_transactions` |
| Customer, price list, SKU, HSN | Order form | customer_id, price_list_id, variant_id stored; HSN copied | PASS | psql (HSN 3923) |
| Warehouse | Packing list | Stock leaves the chosen warehouse | PASS | ledger −2 |
| Customer | Invoice from packing list | Invoice for that customer | PASS | psql |
| Vendor, warehouse | Purchase order | vendor_id and warehouse_id stored | PASS | psql |
| Style, customer, size | Production lot | Stored by id | PASS | psql |
| Customer / price list / vendor / warehouse / style | Dropdowns: order form, PO, packing list, lot | New record offered | PASS | UI |
| Customer | Order form after rename | Shows the new name (live link) | PASS | |
| Customer | Issued invoice after rename | — | INFO → **H5** | Shows the new name |
| Price list | Saved order line after a price change | Keeps 111 (copied) | PASS | |
| Price list | New order after a price change | 125 | PASS | |
| Colour | SKU text after rename | — | INFO → **H6** | SKU text changes to the new colour |
| Colour | Old order line after rename | — | INFO → **H6** | Shows the new SKU text |
| Warehouse | Stock after rename | Same rows | PASS | |
| Customer / vendor / warehouse / style | Deactivate | Stored inactive | PASS | psql |
| Customer / vendor / warehouse / style | Dropdowns when inactive | Not offered | PASS | UI |
| Customer | New order form, inactive customer (API) | Refused | **FAIL — D-328** | 201 |
| Vendor | New PO, inactive vendor (API) | Refused | **FAIL — D-329** | 201 |
| Warehouse | Packing list, inactive warehouse (API) | Refused | **FAIL — D-330** | 201 |
| Style | New lot, inactive style (API) | Refused | PASS | 422 |
| Customer | History when inactive | Order form and invoice still open | PASS | 200 |
| Product | SKU picker, product switched off | Not offered | PASS | 0 rows |
| Product | New order line, product switched off (API) | Refused | **FAIL — D-331** | 201 |
| Colour / size / brand | Delete while in use | 409, kept | PASS | 409 |
| Price list | Delete while a customer uses it | 409, kept | PASS | 409 |
| Price list | Delete while only an order form uses it | 409, kept | **FAIL — D-332** | 200, and the order lost its price list |
| All | Another company (B) | Can't see A's product, order or SKU | PASS | 404; picker 0 rows |

### Defects (root cause first, then fixed — see "Phase 2 fixes" below)

**D-328 (High). The order form API accepts an inactive customer.**
- *Seen:* after the customer is switched off, the dropdown hides it, but `POST /sales/orders` still returns 201.
- *Root cause:* `SalesService.create_sales_order` (`backend/app/services/sales.py:685`) loads the customer through `_customer_with_addresses` and never checks `is_active`. Only the customer list filters on it (`sales.py:221`).
- *Impact:* buyer order import and any direct API call can book orders for a customer the business has stopped dealing with.

**D-329 (High). The PO API accepts an inactive vendor.**
- *Seen:* `POST /purchase/orders` returns 201 for a vendor that is switched off.
- *Root cause:* `PurchaseService.create_purchase_order` (`backend/app/services/purchase.py:397`) writes `vendor_id` and `warehouse_id` without loading either record. Only the vendor list filters on `is_active` (`purchase.py:157`).

**D-330 (Medium). The packing list API accepts an inactive warehouse.**
- *Seen:* `POST /sales/deliveries` returns 201 and moves stock out of a warehouse that is switched off.
- *Root cause:* `SalesService.create_delivery` (`sales.py:907`) checks the order, date and lines, but not the warehouse's `is_active`.

**D-331 (High). The order form API accepts a product that has been switched off.**
- *Seen:* `DELETE /products/{id}` switches the product off, and the SKU picker hides it. `POST /sales/orders` with that product still returns 201.
- *Root cause:* order lines are checked for tenant and SKU match, but not for `products.is_active`. The same gap is likely on PO lines (not yet tested).

**D-332 (High, history loss). Deleting a price list that an order form uses succeeds and clears the order's price list without warning.**
- *Seen:* 200 "Price list deleted". The order form `AUPO4-…` now has `price_list_id` NULL.
- *Root cause:* `delete_price_list` (`backend/app/api/v1/endpoints/sales.py:1323`) checks only `customers.price_list_id`. The foreign key `sales_orders.price_list_id` is `ON DELETE SET NULL`, so the database clears the reference instead of refusing.
- *Likely related (not yet tested):* `quotations.price_list_id` is `NO ACTION`. A list used only by a quotation would probably raise an unhandled IntegrityError, a 500 instead of a 409.

### Decisions needed (resolved under "Phase 2 fixes")

- **H5. Issued invoices keep no copy of the buyer's details.** `invoices` has no buyer name, GSTIN or billing address columns; the print reads the customer master. If a customer is renamed or changes GSTIN, every past invoice reprints with the new details. For GST invoices the usual rule is that an invoice keeps the details it was issued with. Should issued invoices, packing lists and credit notes store the buyer details at issue?
- **H6. SKU text follows renames.** Renaming a product, colour or size rewrites `product_variants.sku` (`refresh_skus_using`). Lines store only `variant_id`, so past orders, packing lists and invoices show the new SKU text. Is that intended, or should documents keep the SKU text they were issued with?
- H1–H4 from Phase 1 are still open.

### Coverage tracker (Phase 2)

*As it stood before the Phase 2 fixes. Phase 8 has the final tracker.*

| Master | Create | Dropdowns | Stored ref | Update (live/copy) | Deactivate/delete | Status |
|---|---|---|---|---|---|---|
| Customer | ✓ | ✓ | ✓ | ✓ | ✓ | **Failed** (D-328; H5) |
| Vendor | ✓ | ✓ | ✓ | — | ✓ | **Failed** (D-329) |
| Warehouse | ✓ | ✓ | ✓ | ✓ | ✓ | **Failed** (D-330) |
| Product / SKU | ✓ | picker ✓ | ✓ | ✓ | ✓ | **Failed** (D-331; H6) |
| Style | ✓ | ✓ | ✓ | — | ✓ | Passed |
| Colour | ✓ | picker filter ✓ | ✓ | ✓ | delete blocked ✓ | Passed (H6) |
| Size | ✓ | — | ✓ | — | delete blocked ✓ | Passed |
| Brand | ✓ | picker filter ✓ | ✓ | — | delete blocked ✓ | Passed |
| Price list | ✓ | ✓ | ✓ | ✓ | ✓ | **Failed** (D-332) |
| Category | ✓ | — | ✓ | — | — | In progress |
| HSN | — | — | copied to line ✓ | — | — | In progress |
| Unit | — | — | ✓ | — | — | In progress |
| Sales agent (user) | — | — | — | — | — | Pending |
| Process master | — | — | — | — | — | Pending |
| Sub-category, vendor type | — | — | — | — | — | Pending |
| PO lines with an inactive product | — | — | — | — | — | Pending |
| Quotation using a deleted price list | — | — | — | — | — | Pending |

### Phase 2 fixes (2026-12-22, on the user's instruction to fix everything found and continue)

More defects found while finishing Phase 2:

**D-333 (High, history loss). A brand used only by a style or a batch could be deleted, and the brand was blanked on them.**
- *Root cause:* `styles.brand_id` and `inventory_lots.brand_id` were `ON DELETE SET NULL`. The brand delete endpoint relies on the database refusing (it catches IntegrityError), and with SET NULL the database never refused.
- *Proof:* in a rolled-back transaction on QA Co A, deleting a brand that a style used succeeded and left 0 styles on it.

**D-334 (High, history loss). The same for colours.**
- `style_fabrics`, `style_yarns`, `style_trims`, `lot_fabrics`, `lot_yarns`, `lot_part_colours` and `fabric_production_dyeing_lines` were all `SET NULL` on `colour_id`.
- So a colour no SKU used, but a style, lot or dyeing run did, could be deleted, and the colour disappeared from those records.

**D-335 (Medium). The same for processes.** `fabric_production_processes.process_master_id` was `SET NULL`.

**What changed:**

| Defect | Fix |
|---|---|
| D-328, D-329, D-330, D-331 | New `app/services/active_refs.py` `require_active`. A new quotation, order form, PO, packing list or GRN refuses a switched-off customer, vendor, warehouse, product or SKU with 422 `INACTIVE_*` and a plain message. It is called from `create_quotation`, `create_sales_order`, `create_delivery`, `create_purchase_order`, `update_purchase_order` (a new warehouse) and `create_purchase_entry`. A GRN against an existing PO still accepts a vendor that has since been switched off, because the goods were already ordered. Existing documents still open, and a packing list for an order that is already booked isn't blocked by its customer or product. |
| D-332 | `delete_price_list` also refuses (409) when any order form or quotation was priced from the list. Migration **103** changes `sales_orders.price_list_id` to NO ACTION, so the database backs this up. |
| G1, G2 (Phase 1) | Migration 103 adds the missing `customers.price_list_id` and `quotations.converted_order_id` foreign keys as NOT VALID, so new writes are checked and existing rows are neither re-read nor changed. |
| H5 | Migration **104** adds `invoices.buyer_snapshot`. Both invoice paths (from a packing list or order, and from several packing lists) save the billed-to and shipped-to blocks and the place of supply at issue, and the print uses them. Invoices issued before this change have no copy and print the current details, as before. |
| D-333, D-334, D-335 | Migration **105** changes those 10 references to NO ACTION. The existing delete handlers already return "Cannot delete — … is used" (409). The process message now also mentions fabric runs. |
| H6 | Not changed, kept as intended. When the SKU format was set up (2026-11-27), the user had existing SKUs renamed to the new format rather than kept. So SKU text follows renames by design, and documents link the SKU by id. |

**Tests:**
- `tests/test_master_dependencies.py` has three tests: inactive masters and the price list; invoice buyer as issued; brand in use. All pass.
- 6 of 6 mutations were caught: the customer check, the vendor check, the warehouse check on packing lists, the product check, the price-list guard and the snapshot print.
- **Harness rerun:** `audit-masters.mjs` gives 63 PASS, 0 FAIL. The five failures above now pass, and the invoice check now reads the saved buyer copy.

Coverage now: customer, vendor, warehouse, product/SKU and price list are **Passed**. Category, unit and HSN deletes are refused by their foreign keys (NO ACTION, checked in `pg_constraint`): **Passed**. Sales agent: **Passed**, because the order form only offers active users plus the customer's current agent (`order_form_context`); there is no separate agent master to switch off.

---

## Phase 3 — product, style and SKU (2026-12-22)

**Harness:** `qa-evidence/harness/audit-sku.mjs` (QA Co A; B for isolation). Two clean runs (tags 55D1A and 34854): **31 PASS, 0 FAIL, 3 INFO**. Earlier runs failed only on my script's mistakes: the style PATCH needs the whole style, and the picker reports `stock / committed / free`.

### 3.1 Style and product
A style made through `POST /production/styles` (3 sizes with quantities 10/20/30, 2 colours, a fabric with colour and dias, brand, output unit, target price) stores all of it in `styles`, `style_sizes`, `style_colours` and `style_fabrics`. It also makes a finished-goods product with the style's name and brand. Category and unit saved on that product are kept. **Passed.**

### 3.2 SKU generation
- **Generated:** 6 SKUs (3 × 2), each in the app's own format, Name-size-colour (`Sku-Tee-…-S…-Black…`).
- **Uniqueness:** no SKU text appears twice in the company.
- **Duplicates:** the same size and colour are refused with 409.
- **Availability:** all 6 are offered in the SKU picker under the brand.
- **Editing the style:** adding a colour makes its SKUs, one per remaining size.
- **Colour deactivation:** colours have no switch-off, and a colour in use can't be deleted (409).

**Passed.**

*Observation O-1 (not changed):* a size dropped from a style keeps its SKUs, still active, so they stay pickable on new orders. They may hold stock or sit on open orders; switching them off automatically would be a new rule. Recorded for the user.

### 3.3 One SKU across the ERP
The S-Black SKU went through every step below as **the same `product_variants` record**, checked by id in each table:
- opening stock-in;
- production lot → output (`production_outputs`);
- GRN without a PO;
- transfer WH1 → WH2 (`transfer_out` / `transfer_in` pair);
- adjustment;
- order form line;
- packing list (`delivery_items`);
- invoice from the packing list (`invoice_items`);
- return against the invoice (`sales_return_items`).

Copied rather than linked: the line's rate, GST % and HSN text (by design, see Phase 1 B), and the buyer's details on an invoice (H5, now kept as issued). **Passed.**

A note on returns: "Return against an invoice" offers only invoices made from packing lists (`invoice-return-form.tsx` filters `source = 'packing_lists'`). Invoices from a single packing list or a whole order have no `invoice_items`, so their returns go through the packing-list (challan) return. That is by design (§80), not a defect.

### 3.4 Quantity reconciliation
Opening 50 + production 15 + purchase 10 + returns 3 − dispatch 12 − adjustment 2 = **64** (WH1 59, WH2 5). Each view agrees:

| View | Result |
|---|---|
| Stock ledger (Σ quantity × direction) | 64 = 59 + 5 |
| Stock balance page, per warehouse | 59 / 5 |
| FIFO batches | 64 left; no batch below zero; every movement on a batch |
| Stock summary report (WH1) | 59 |
| SKU picker while the order form was open | stock 73, held 12, free 61 |
| SKU picker after packing | stock 64, held 0, free 64 |
| The style's other SKUs | untouched (0) |
| Company B | can't see the SKU |

**Passed.** The ledger types are `stock_in` (opening, output, GRN, return), `stock_out`, `transfer_out`/`transfer_in` and `adjustment`; `reference_type` tells the sources apart.

No SKU discrepancies were found in Phase 3.

---

## Phase 4 — production, inputs, outputs and finished goods (2026-12-22)

**Harness:** `qa-evidence/harness/audit-production.mjs` (QA Co A; B for isolation). It makes its own yarn and fabric products, so FIFO can't pick older QA stock. Clean run (tag BEA7E): **36 PASS, 0 FAIL, 4 INFO**.

Earlier runs failed only on my script's mistakes:
- the fabric run detail calls its colours `dyeing_lines`, with compacting nested inside each line;
- I put a job-work stage at the end of the lot, after stages with nothing recorded yet, so it had nothing to receive. Refusing that is correct (§3);
- a lumpsum extra cost made with `rate` only is a *planned* amount; the spent amount goes in `actual_amount`;
- I costed the fabric on kg sent instead of the agreed kg out.

### Flow tested
| Step | Record | Checked |
|---|---|---|
| Yarn stock-in 60 kg at ₹200 | `inventory_transactions` stock_in on a batch, yarn warehouse | qty, cost, batch |
| Fabric run from the style | `fabric_productions` + `production_fabrics` (the style fabric's product) | link to style and fabric |
| Yarn issued 40 kg | stock_out at FIFO batch cost ₹8,000; 20 kg left | qty, cost, batch, balance |
| Knitting by the vendor | 40 kg yarn → 38 kg greige at ₹10 | vendor, weights, loss 2 kg |
| Dyeing, Black | 38 kg sent → 36 kg back at ₹50 | colour, vendor, loss 2 kg |
| Compacting | 36 kg sent → 35 kg back at ₹5 | loss 1 kg |
| Fabric receipt | 35 kg into the fabric warehouse; a new batch whose source is the run; 500 kg refused | qty, batch source |
| Fabric cost | (8,000 + 38×10 + 36×50 + 35×5) / 35 = **₹295.86/kg** | the agreed rule, rate × kg out (`services/fabric_stages.py`) |
| Run closed | completed; further entries refused | status lock |
| Lot S 20 / M 20 | `production_lots` + `production_lot_sizes` | style, sizes, 40 |
| Material issue 10 kg fabric | stock_out from *that* fabric batch at ₹2,958.57; 1,000 kg refused, nothing moved | link, cost, over-issue |
| Cutting 40 in / 38 out / 2 rejected | stage entry; Making then plans **38** | output → next input |
| Making by job work | challan 38 out, 36 back, 2 rejected, bill ₹432; a further 5 refused | vendor, over-send |
| Extra cost | ₹500 lumpsum, actual | |
| FG receipt S 18 (+1 rej), M 16 (+1 rej) | `production_outputs` per SKU, stock_in on a batch, FG warehouse | SKU, warehouse, qty |
| Lot cost | fabric 2,958.57 + 3% wastage + 432 + 500 = summary total | cost summary |
| Cost per piece | total / 34 good, the same on both outputs, the FG batches and the summary | |
| Rejects | 2 cutting + 2 job work + 2 FG = 6 | |
| Sales availability | SKU picker: M free 16; stock balance and stock summary list both SKUs | |
| Fabric left | 35 − 10 = 25 kg in the ledger and the stock summary | |
| Company B | can't open the run or the lot (404) | isolation |

**Chain (4.5):** yarn 60 → 40 issued → greige 38 → dyed 36 → compacted 35 → fabric batch 35 → 10 kg to the lot → cut 38 good of 40 → job work 36 back → FG 34 good + 2 rejected → SKU stock S 18 / M 16 → offered for sale. Every hop was checked against the database. **Passed.**

Not in this flow (none of these is on a lot by default): printing and fusing are sub-processes or extra stages on the same stage engine; trims and packing material go through the same material issue as fabric.

### Defect
**D-336 — SKU progress loses the colour when a lot is planned by size only.**
- *Seen:* a lot with no lot colour, sizes S/M; the SKUs are S-Black and M-Black. `GET /production/lots/{id}/sku-progress` rows had `colour_name: null`.
- *Root cause:* `sku_progress` (`services/production.py`) keys the plan by (lot colour, size). With no lot colour the key's colour is `None`; the row took that `None` instead of the colour of the SKU it matched.
- *Fix:* the row falls back to the matched SKU's colour.
- *Test:* `tests/test_production_flow.py::test_size_only_lot_shows_each_skus_colour` passes; with the fix reverted it fails (mutation killed).

### Open question H7 (not changed)
**More finished goods can be received than the lot made.** A further 500 S were accepted on a lot that cut 38; stock and outputs agree (no double counting), and SKU progress shows the over-receipt.
- The receipt form allows this on purpose: "Show all SKUs", no cap.
- No spec sets a limit.
- Capping it at the last stage's output would be a new rule, and it would block lots that don't record their stages.

Do you want a cap, or a warning only?

*INFO:* after the FG receipt the lot's status stays at **cutting**. Status moves only by the explicit status actions (and completion checks every planned SKU is in). That is by design.

### Tests after Phase 2–4 fixes
- Migration 105 applied locally (`alembic_version` = 105_master_refs_restrict).
- `test_master_dependencies.py`: 3/3 pass, including the brand-delete test.
- Full backend suite before 105: 213/213 pass. After 105 and D-336: every master, SKU, style, fabric, dyeing, production and lot test (67) passes.

---

## Phase 5 — commercial, ordering and billing (2026-12-22)

**Harness:** `qa-evidence/harness/audit-commercial.mjs` (QA Co A; B for isolation). Clean run (tag 1611D): **40 PASS, 0 FAIL, 3 INFO**.

Earlier runs failed only on my script's mistakes:
- `apply` takes `lines: [{bill_id, amount}]`;
- ledgers are lists of entries;
- the receivables and payables rows use `party_id` / `outstanding`;
- reports take `from_date` / `to_date`.

### The workflow as built
- **Sales (A):** Customer (price list, agent, credit days) → Order Form (`sales_orders`; prices from the list) → Packing List (`deliveries`; FIFO stock-out, updates `delivered_qty`) → Invoice (from packing lists, or one challan, or the whole order) → Receipt / advance / credit note → Customer ledger → Receivables.
- **"PL" is the Packing List.** There is no separate Delivery Challan record; the challan PDF prints from the packing list.
- **Purchase (B):** Vendor → PO → GRN (`purchase_entries`; it is also the purchase bill and makes the batch and the stock-in) → Payable → Vendor payment → Vendor ledger.
- **Agent (C):** a sales agent is a user on the customer. They and their commission % are copied onto the order, and the agent onto the invoice.

### Results
| Area | Checked | Result |
|---|---|---|
| 5.1 Customer | credit 45 days / ₹5,000 limit, price list, agent 2.5%, billing address saved; the order form offers the price list, agent and commission (`/orders/form-context`) | Passed |
| 5.4 Price list | product ₹300; SKU ₹320 beats it; the customer's ₹280 beats both; 50+ break ₹250; a dated price applies inside its dates and not after; no list → `not_found` ₹0 | Passed |
| 5.4 Price change | the order keeps ₹280; new rates are ₹290 | Passed |
| 5.5 Order form | 20×280 + 10×320 less 10%, less ₹100 trade discount = taxable ₹8,380; CGST 209.50 + SGST 209.50 = ₹8,799; the form's preview equals what is saved; price list, agent and 2.5% copied; intrastate from the address | Passed |
| 5.5 Cancel | an unpacked order cancels; a packed one is refused | Passed |
| 5.6 Packing list | delivered 20 / 5; S stock 100 → 80; packing more than is left is refused (OVER_DELIVERY) | Passed |
| 5.6 Invoice from the packing list | taxable ₹6,956.98 (its share of the order discount), 5% GST, rounded; 2 SKU lines; customer and agent right; the order reached through the packing list; due = date + 45 | Passed |
| 5.6 Duplicates / numbering | the same packing list can't be invoiced twice by either route; numbers unique | Passed |
| 5.6 Receipts | allocating more than the bill refused; ₹3,000 part → partial; credit note ₹420 lowers the balance; the rest → paid; a ₹500 advance applied later | Passed |
| 5.6 Ledger / receivables / reports | the customer ledger's closing = Σ invoice balances; receivables outstanding equal it, net = outstanding − advances − credits; sales summary (2 invoices, taxable, outstanding) and invoice register agree | Passed |
| 5.7 PO → GRN | ₹1,120 PO; GRN of 60 makes one stock-in on a batch at ₹10 and PO received 60 | Passed |
| 5.7 Payable / payment / ledger | payables outstanding = Σ GRN owed; ₹300 against the GRN leaves ₹372; vendor ledger closing = what's owed | Passed |
| 5.3 Agent | on the order and both invoices; changing the customer's agent leaves issued documents as made | Passed |
| Isolation | Company B can't open A's order, invoice or ledger | Passed |

**H3 answered from the code:** a credit note against an invoice lowers that invoice's `balance_amount`; the receivables page shows outstanding, advances and credits separately. Behaviour is consistent; no change.

**B2B invoices have no cancel action.** Corrections go through credit notes and returns (retail bills do cancel). That is how it is built; not a defect.

### Defect
**D-337 — an invoice of one challan, or of a whole order, has no due date unless one is typed.**
- *Seen:* `POST /sales/invoices {delivery_id, invoice_date}` for a customer with 45 credit days saved `due_date = null`. So the invoice was never overdue, and ageing put it under "not due". The same goods invoiced from packing lists got date + 45.
- *Root cause:* `create_invoice_from_delivery` (`services/sales.py`) stored `body.due_date` as given. Only the packing-list path (`plan_invoice_from_packing_lists`) fell back to the customer's credit days. The invoice screen fills the date in itself, so this showed only through the API.
- *Fix:* the same fallback, the customer's credit days, in the challan/order path; a typed date still wins.
- *Test:* `tests/test_master_dependencies.py::test_challan_invoice_due_date_follows_credit_days` passes; with the fallback removed it fails (mutation killed). All 27 invoice, money, credit-note, e-way-bill and order tests pass.

### Open questions (not changed)
- **H8 — the credit limit is stored but never checked.** An ₹8,799 order went through on a ₹5,000 limit with no warning; nothing in the backend or the order form reads `credit_limit`. Should orders over the limit warn, or be blocked?
- **H2 (confirmed)** — the agent's commission % is kept on the order, but nothing works out a commission on invoices or receipts, and there is no agent report outside the CRM. Scenario C stops at "agent on the invoice".
- **GRN beyond the PO** — 60 + 80 on a PO of 100 is accepted and the 40 is recorded as `excess_qty`. That is per the spec's "excess must be recorded, not silently ignored". INFO only.

---

## Phase 6 — metrics, KPIs and financial calculations (2026-12-22)

**Harness:** `qa-evidence/harness/audit-metrics.mjs` (QA Co A). Each dashboard figure is compared with an independent SQL recomputation, before and after a set of controlled transactions, and each change is checked against what it should be. Clean run (tag 97CEE): **36 PASS, 1 FAIL (D-339), 3 INFO**. There is also an SQL file of whole-database checks: `qa-evidence/harness/audit-integrity.sql`.

### 6.1–6.2 Metric lineage (non-CRM)
| Metric | Source tables | Calculation | Filters | Where shown |
|---|---|---|---|---|
| Revenue this month | `invoices`, `credit_notes` | Σ invoice taxable − Σ credit-note taxable | not cancelled; this month (business calendar) | Home dashboard, monthly chart |
| Receivable | `invoices` | Σ `balance_amount` > 0 | not cancelled; any date | Home; equals the Receivables page's outstanding |
| Payable | `purchase_entries`, `debit_notes` | Σ (total − paid − debit notes) > 0 | not draft/cancelled | Home; equals the Payables page |
| Purchases by month | `purchase_entries` | Σ taxable | not draft/cancelled | Home chart, purchase summary |
| Open lots / cutting / in QC or packing | `production_lots` | count by status | cutting, checking, packing | Home |
| Open fabric runs | `fabric_productions` | count | draft, in_process | Home |
| Yarn / fabric lots in stock | `inventory_lots` + ledger | batches with Σ qty × direction > 0 | yarn, fabric | Home |
| Orders to ship | `sales_orders` | count | confirmed, processing, partial | Home |
| Production dashboard: lots, planned, produced, pending, rejected, cost planned/actual | `production_lots`, stages, stage sizes, outputs, cost summary | per lot, summed | not cancelled | Production dashboard |
| Stock value | `inventory_transactions` | Σ qty × direction × unit cost (FIFO cost on stock-outs) | per SKU × warehouse | Stock summary, valuation |
| Sales / purchase summary, GST summary | invoices, credit notes, GRNs | taxable and GST sums; net GST = output − CN − input | date range | Reports |
| Retail dashboard | retail tables | (checked in the retail QA; not repeated) | | Retail |

Not built, so not tested: agent commission (H2), profit & loss (only the per-lot margin in the lot cost summary).

### 6.3 Calculation testing
- **Baseline:** all 9 home-dashboard figures equal the independent SQL. Revenue this month equals the month in the chart.
- **Changes (each as expected):**

| Transaction | Expected change |
|---|---|
| Confirmed order | orders to ship +1; back down once fully packed |
| Invoice | revenue +₹2,000 taxable (not GST); receivable +₹2,100 |
| Receipt | receivable −₹1,000; revenue unchanged |
| Credit note | revenue −₹100; receivable −₹105 |
| GRN | purchases +₹1,000; payable +₹1,120; yarn lots +1 |
| Vendor payment | payable −₹500 |
| Debit note | payable −₹112; purchases unchanged |
| New lot | open lots +1, cutting +1; production dashboard +1 lot, +20 planned |
| FG output 18 good + 2 rejected | produced +18 (rejected: see D-339) |

- **After:** all 9 figures still equal the SQL.
- *INFO:* a receipt not applied to any invoice (an advance) doesn't lower the home receivable. The Receivables page shows it under "advances". Consistent with the page; noted.

### 6.4 Financial reconciliation
`audit-integrity.sql` runs over all local companies (read-only):

| Check | Result |
|---|---|
| Order total = taxable + GST + round-off; order header = Σ its lines; line GST = taxable × rate | 0 breaks |
| Invoice total = taxable + GST + round-off; invoice of packing lists = Σ its lines; line GST = taxable × rate | 0 breaks |
| Invoice paid = Σ receipts allocated | 0 breaks |
| Invoice balance = total − paid − credit notes applied | 4 historical rows (DI-1, DI-2) |
| GRN total = taxable + GST; GRN paid = Σ vendor payments allocated | 0 breaks |
| Stock value: each batch's ledger value = what's left × the batch cost (FIFO) | 0 of 379 batches off |
| Reports: sales summary = Σ invoice taxable; purchase summary = Σ GRN taxable; GST summary output / CN / net | agree |

The Phase 1 figures (22 balance and 104 header mismatches) came from my first queries, which didn't yet count credit notes, or invoice lines on the right invoices. With the app's actual rules, only the historical rows below remain.

### Defect (decision needed)
**D-339 — "Rejected" on the production dashboard and in the lot's cost summary come from different records.**
- *Seen:* the Phase 4 lot rejected 2 at cutting, 2 at job work and 2 at FG receipt. Its cost summary says **6** (and its yield uses 6); the production dashboard says **0**. A new output with 2 rejected left the dashboard at 0.
- *Root cause:* there are two reject records:
  - stage entries and challans add to `production_stages.rejected_qty`, and FG receipts keep `production_outputs.rejected_qty`. The cost summary and yield use these.
  - the optional size grid on a stage (`production_stage_sizes`, `PATCH /production/stages/{id}/sizes/{size_id}`) keeps its own figures, which never roll into the stage's totals. `build_lot_production_summary` (the "Completed (Consolidated)" view) uses only the size grid, and the dashboard takes its rejected and pending from it.
  - So a lot recorded by stage entries shows 0 rejected, and pending stays at the full planned quantity until the packing size grid is filled. The same dashboard row can show a yield below 100% next to 0 rejected.
- *Not fixed:* both records are in use on the lot page, and the same pieces may be entered in both. Adding them could count twice. Choosing one is a business rule. **H9:** should the dashboard's rejected (and pending) follow the stage and FG figures, like the cost summary and yield, or the size grid?

### Historical data (recorded, not repaired)
- **DI-1 (PERFECT APPAREL):** INV/26/0010 and INV/26/0011 (2026-08-30) are paid in full and each has a credit note (₹50,150 and ₹18,880) that didn't lower the balance. Today such a note is refused (OVER_CREDITED); these predate that rule. Do you want them kept on account, or cancelled?
- **DI-2 (QA Co A):** INV00060 / INV00061 have QA credit notes from 2026-12-16 (₹0 and −₹42, made before the amount checks existed). QA data only.

---

## Phase 7 — cross-module regression and failure testing (2026-12-22)

**Harness:** `qa-evidence/harness/audit-crossmodule.mjs` (QA Co A; B for isolation). Requests are sent together (`Promise.all`) to act like a double click or two users. Clean run after the fixes (tag 548B3): **17 PASS, 0 FAIL, 1 INFO**. Database-wide checks: `audit-integrity.sql`.

### 7.1 Cross-module updates
Most of these were covered in earlier phases:

| Change | Result | Where |
|---|---|---|
| Customer address changed | the order form offers the new address; issued invoices keep the old buyer copy | here; Phase 2 (H5) |
| Customer agent changed | issued orders and invoices keep the agent they were made with | Phase 5 |
| Price list updated | orders keep their price; new rates use the new one | Phase 5 |
| Product / colour / size added or renamed | SKUs made per size × colour; names follow (H6) | Phases 2–3 |
| Lot output received | FG ledger, batch, SKU stock, picker | Phase 4 |
| Packing | stock 100 → 96; the picker's free stock follows | here |
| Invoice / receipt / credit note | outstanding, ledger and dashboards | Phases 5–6 |
| An order line's GST | kept as booked | here |

### 7.2 Failure scenarios
| Scenario | Before | After |
|---|---|---|
| Order with one product that doesn't exist | **500** (D-340) | 422 PRODUCT_NOT_FOUND; nothing saved |
| Order for a customer that doesn't exist | 422 | — |
| Packing list with another order's line | 422 BAD_LINE; nothing packed | — |
| Packing list whose 2nd line is too big | refused whole; the 1st line moved nothing | — |
| The same order form sent twice at once | **201 + 500** (D-341) | 201 + 422 DUPLICATE_PO; one order |
| Three packing lists for the same 6 pieces at once | one goes through; delivered 6 = packed 6; stock −6 once | — |
| Three invoices of one packing list at once | one invoice, its lines once | — |
| Two receipts for the whole balance at once | one applied; balance 0, never negative | — |
| Material issue sent twice / retried (same key) | stock once, but **201 + 500** (D-341) | 201 + 201 (the retry gets the first issue) |
| GRN line accepting 9 of 5 received | **201, 9 into stock** (D-342) | 422; no GRN, no stock movement |
| Invoice or pack a cancelled order | 422 / 422 | — |
| A cancelled order stops holding stock | free = stock − what open orders hold | — |
| Company B packing A's order or paying A's invoice | refused | — |
| Completing a lot with nothing received | 200 | INFO, H10 |

### Defects found and fixed
**D-340 — a document naming a product that doesn't exist gave a server error.**
- *Root cause:* order lines and GRN lines were never checked to exist in the company. The insert failed on `sales_order_items_product_id_fkey` as an unhandled IntegrityError (500).
- *Fix:* `services/active_refs.py`:
  - `require_active` (orders, quotations, POs, packing lists) now also refuses product, SKU and warehouse ids the company doesn't have (PRODUCT_NOT_FOUND / SKU_NOT_FOUND / WAREHOUSE_NOT_FOUND);
  - new `require_known` checks existence only for GRNs, where a switched-off product may still be received.

**D-341 — two documents saved at the same moment collided on their number (500).**
- *Root cause:* order, invoice, packing-list, GRN, payment, MIS, output, fabric-run, dyeing, lot-dispatch and retail numbers are the highest used + 1, read without a lock. Two requests read the same highest number, and the second failed on the unique index (`sales_orders_company_id_order_number_key`, `material_issues_company_id_issue_number_key`).
- *Also check-then-insert:* the buyer-PO duplicate check (then `uq_sales_orders_buyer_po`) and the MIS idempotency check had the same gap.
- Lot, challan and materials numbers already used a locked `document_sequences` row and were safe.
- *Fix:* new `services/numbering.py` `hold_numbering(db, company, kind)`, a transaction-scoped advisory lock per company and document type.
  - Taken at the start of every unlocked numbering function (`finance`, `sales`, `purchase`, `production`, `fabric_production`, `dyeing`, `retail`), before the buyer-PO check (create and edit), and before the MIS idempotency check.
  - Other companies and other document types aren't held up.
  - The production MIS/OUT numbering also moved from "count + 1" to the same "highest + 1" as the rest, so a deleted record can't bring a number round again.

**D-342 — a GRN could accept more than was received.**
- *Root cause:* `GRNItemCreate` didn't check quantities. The GRN form always sends accepted = received − rejected, and a GRN edit enforces it, but the create API took accepted 9 of 5 received and put 9 into stock.
- *Fix:* `schemas/purchase.py`: no negative quantities, and accepted + rejected ≤ received. "Pending inspection" with nothing accepted is still allowed.

**D-338 — a material return lost its SKU** (found by the 7.3 SQL).
- *Seen:* fabric issued from a SKU's batch on an issue line that named only the batch, then partly returned. The return went into the batch with no SKU, and lowering it later took it from the SKU. The SKU showed −1, and an SKU-less +1 appeared.
- *Root cause:* `InventoryService.issue_fifo` falls back to the batch's SKU (`variant_id or layer_variant`), but `receive()` didn't. So a receipt back into an existing batch kept `variant_id = NULL`. 14 of 47 local issue lines name only the batch.
- *Fix:* `receive()` into an existing batch with no SKU takes the batch's SKU, as stock-outs do.

**Tests** (each passes, and fails with its fix removed; mutations killed):
- `test_master_dependencies.py::test_unknown_product_and_over_accepted_grn_are_refused_cleanly` (D-340, D-342);
- `::test_document_numbers_are_taken_one_at_a_time` (D-341: a second session waits for the first, then gets the number);
- `test_production_flow.py::test_material_return_goes_back_to_the_batch_sku` (D-338).

### Open question
**H10 — a lot can be set to "completed" from any status with nothing received.**
- The lot page only offers the next step and Close early (which needs a reason). The API, though, accepts `completed` directly; the stage gate runs only for the next step, and the SKU check only when some SKUs were sent early.
- The existing send-early test relies on completing straight from cutting once every SKU is in, so it looks deliberate.
- Should a direct "completed" need what Close early needs (a reason), or the stage gate?

### 7.3 Data integrity (independent SQL, recorded, not repaired)
Clean across all companies:
- duplicate SKUs;
- duplicate invoice, order or GRN numbers;
- stock movements in the wrong company;
- invoices for another company's customer;
- outputs without a stock-in;
- packing lines without a stock-out;
- batches below zero;
- batch value ≠ FIFO;
- quotations pointing at missing orders;
- customers pointing at missing price lists;
- batches pointing at missing sources;
- attachments without an owner.

| # | Company | Finding | Cause | Status |
|---|---|---|---|---|
| DI-1 | PERFECT APPAREL | 2 paid invoices each with a credit note that didn't lower the balance (2026-08-30) | before the OVER_CREDITED rule | your decision |
| DI-2 | QA Co A | 2 invoices with ₹0 / −₹42 QA credit notes (2026-12-16) | before the amount checks | QA data |
| DI-3 | PERFECT APPAREL | Button 12mm White at −22.78 in one warehouse: 27.78 issued, 5 in stock, no batch (2026-10-10) | before batches and the over-issue check | your decision |
| DI-4 | PERFECT APPAREL | 20 production-output stock-ins with no output id (2026-09-06 to 10-10) | before outputs were linked | history only |
| DI-5 | QA Co A | 6 material-return movements with no SKU; one SKU at −1 | **D-338** (fixed for new returns) | QA data |
| DI-6 | QA Co A | one packing-list line pointing at another order's line; that line's delivered 1 vs packed 2 (2026-12-16) | made before BAD_LINE; QA run | QA data |

Movements of type manual, adjustment, batch split and demo seed have no document by design and are left out.

On production these rows may differ (this machine has a copy of PERFECT APPAREL as of its last import). The same SQL can run there read-only when you want.

---

## Phase 8 — final coverage and remediation plan (2026-12-22)

### 8.1 Coverage tracker (final)

Statuses: Passed, Failed, Blocked, Not Applicable. A row is Passed only with harness or test evidence, quoted in the last column.

| Module / entity | Creation | Update | Deactivation / delete | Dependency check | DB verification | Status | Evidence |
|---|---|---|---|---|---|---|---|
| Customer | ✓ | ✓ rename live; issued invoice keeps its buyer copy | ✓ hidden; new documents refused | order form, PL, invoice, lot, receipts | ✓ | **Passed** (after D-328, H5) | audit-masters; test_master_dependencies |
| Vendor | ✓ | — | ✓ hidden; new PO refused; GRN on an existing PO allowed | PO, GRN, fabric processes, challans, payments | ✓ | **Passed** (after D-329) | audit-masters, audit-production |
| Warehouse | ✓ | ✓ rename keeps stock | ✓ hidden; PL, PO and GRN refused | ledger, batches, PL, PO, GRN, MIS, outputs | ✓ | **Passed** (after D-330, D-340) | audit-masters, audit-sku |
| Product | ✓ | ✓ | ✓ hidden in the picker; new lines refused | every line type, styles, price lists | ✓ | **Passed** (after D-331, D-340) | audit-masters, test_master_dependencies |
| SKU (variant) | ✓ made per size × colour | ✓ text follows renames (H6, by design) | unknown id refused | ledger, batches, 9 document types, outputs, picker | ✓ same id end to end | **Passed** (after D-336, D-338) | audit-sku, test_production_flow |
| Style | ✓ makes its product and SKUs | ✓ adding a colour adds SKUs | ✓ inactive style refused on a new lot | lots, fabric runs, product | ✓ | **Passed** (O-1 open) | audit-sku, audit-production |
| Colour | ✓ | ✓ | delete refused while used, including styles, lots and dyeing | SKUs, styles, lots, dyeing lines | ✓ FK NO ACTION (105) | **Passed** (after D-334) | audit-masters; pg_constraint |
| Size | ✓ | — | delete refused while used | SKUs, styles, lots | ✓ | **Passed** | audit-masters |
| Brand | ✓ | — | delete refused while used, including styles and batches | products, styles, batches, picker filter | ✓ FK NO ACTION (105) | **Passed** (after D-333) | test_brand_used_only_by_a_style_cannot_be_deleted |
| Category | ✓ | — | delete refused by FK | products | ✓ NO ACTION | **Passed** | audit-masters; pg_constraint |
| Sub-category, nature of business | ✓ (Phase 2 admin QA) | — | delete refused by FK (`products.sub_category_id`, `customers.nature_of_business_id`) | products, customers | ✓ NO ACTION | **Passed** | pg_constraint |
| Vendor type | ✓ | — | no update or delete route exists; vendors store the type's code as text | vendors | n/a | **Not Applicable** (nothing can remove a type in use) | `endpoints/purchase.py` list + create only |
| HSN | ✓ | — | delete refused by FK | products; copied onto lines as text | ✓ copied value | **Passed** | audit-masters (HSN 3923) |
| Unit | ✓ | — | delete refused by FK | 15 line tables | ✓ NO ACTION | **Passed** | pg_constraint |
| Process master | ✓ | — | delete refused while used, including fabric runs | style processes, fabric runs | ✓ FK NO ACTION (105) | **Passed** (after D-335) | pg_constraint |
| Price list | ✓ | ✓ old lines keep their rate, new ones use the new rate | delete refused while a customer, order or quotation uses it | customer default, picker rate, order, quotation | ✓ FKs (103) | **Passed** (after D-332, G1) | audit-masters, audit-commercial |
| Sales agent (user) | n/a (users) | ✓ issued documents keep the agent | the form offers active users plus the current agent | customer, order, invoice | ✓ | **Passed** (H2 open) | audit-commercial |
| Quotation | ✓ | — | — | price list, converted order | ✓ FK (103) | **Passed** | audit-integrity.sql |
| Order form | ✓ | ✓ | cancel when unpacked; refused when packed | customer, price list, agent, SKU, lots | ✓ totals | **Passed** (after D-341; H8 open) | audit-commercial, audit-crossmodule |
| Packing list | ✓ | — | — | order line, warehouse, FIFO stock-out | ✓ delivered = packed | **Passed** | audit-commercial, audit-crossmodule |
| Invoice (3 routes) | ✓ | — | no cancel (credit note / return) | PL, order, customer, agent, buyer copy | ✓ totals, balance | **Passed** (after D-337) | audit-commercial, audit-metrics |
| Receipt / advance / credit note | ✓ | — | — | invoice balance, ledger, receivables | ✓ | **Passed** | audit-commercial, audit-crossmodule |
| Purchase order | ✓ | ✓ | — | vendor, warehouse, product | ✓ | **Passed** | audit-commercial |
| GRN / purchase bill | ✓ | ✓ | — | PO, batch, stock-in, payable | ✓ | **Passed** (after D-342) | audit-commercial, test_master_dependencies |
| Vendor payment / debit note | ✓ | — | — | payable, vendor ledger | ✓ | **Passed** | audit-commercial, audit-metrics |
| Yarn → fabric run | ✓ | ✓ stages | closed run refuses entries | style fabric, yarn batch, vendors, fabric batch | ✓ cost/kg | **Passed** | audit-production |
| Production lot | ✓ | ✓ stages, job work, extra costs | completion (H10 open) | style, sizes, MIS, challans, outputs | ✓ cost summary | **Passed** (H7, H10 open) | audit-production |
| Material issue / return | ✓ | — | over-issue refused | lot, batch, SKU | ✓ | **Passed** (after D-338, D-341) | audit-production, test_production_flow |
| Production output (FG) | ✓ | — | — | lot, SKU, FG batch, cost per piece | ✓ | **Passed** (H7) | audit-production |
| Home dashboard (9 figures) | — | — | — | invoices, CN, GRN, lots, runs, batches, orders | ✓ equal to independent SQL | **Passed** | audit-metrics |
| Production dashboard | — | — | — | lots, stages, outputs | rejected / pending now equal the cost summary | **Passed** (after D-339, decided H9; see "Decisions applied") | audit-decisions, test_audit_decisions |
| Reports: sales, purchase, GST, registers, stock summary, ledgers, receivables, payables | — | — | — | source documents | ✓ agree | **Passed** | audit-metrics, audit-integrity.sql |
| Stock valuation (FIFO) | — | — | — | ledger, batches | ✓ 0 of 379 batches off | **Passed** | audit-integrity.sql |
| Company isolation (A vs B) | — | — | — | every module above | ✓ 404 / 0 rows | **Passed** | every harness |
| Retail | — | — | — | — | — | **Not Applicable** to this audit (covered by the retail QA, §Retail sales) | — |
| CRM | — | — | — | — | — | **Not Applicable** (excluded) | — |
| Production database checks | — | — | — | — | — | **Blocked**: no production credentials in this session; `audit-integrity.sql` is ready to run there read-only | — |

### 8.2 Totals

| Item | Count |
|---|---|
| ERP module areas (Phase 1 inventory, CRM excluded) | 12; 11 audited here, retail covered by its own QA |
| Masters tested | 16 (customer, vendor, warehouse, product, SKU, style, colour, size, brand, category, sub-category, vendor type, HSN, unit, process, price list) plus the sales agent |
| Database relationships catalogued | 187 tables, 617 foreign keys, 99 tables with row-level security |
| Dependency chains run end to end | 36 master chains (Phase 2 matrix) plus the Phase 3–7 flows below |
| SKUs | one SKU traced by id through 9 document types; 6-SKU style lifecycle; SKUs made by each harness run |
| Production workflows | 6: yarn → fabric run (knit, dye, compact, receive); lot with cutting and job work; extra costs; material issue and return; FG receipt and costing; completion |
| Billing workflows | 8: order form; packing list; invoice by PL, by challan and by whole order; receipt and advance; credit note; PO → GRN; vendor payment; debit note |
| Metrics checked | 9 home figures (before and after 9 controlled transactions), the production dashboard, 8 reports and ledgers |
| Harness checks (6 harnesses, final runs) | **223 PASS, 1 FAIL (D-339), 17 INFO** |
| Read-only SQL checks (`audit-integrity.sql`) | 32; 6 historical findings (DI-1..DI-6) |
| Defects found | 15 (D-328..D-342): 14 fixed and tested, 1 needs a decision (D-339) |
| Mutation checks on the fixes | each fix's test fails with the fix removed |
| Backend test suite | 219 tests (see 8.6) |
| Open questions | H1–H4, H7–H10, O-1 |

Final harness runs: masters ECE85 (63 PASS, 3 INFO), sku 34854 (31 / 3), production BEA7E (36 / 4), commercial 1611D (40 / 3), metrics 97CEE (36 PASS, 1 FAIL, 3 INFO), cross-module 548B3 (17 / 1).

### 8.3 Critical data integrity issues

All have been fixed for new data. Older rows are listed under DI.
- **History loss on delete** (D-332, D-333, D-334, D-335): deleting a price list, brand, colour or process blanked it on orders, styles, lots and dyeing runs. The database now refuses (migrations 103 and 105).
- **Stock on the wrong SKU** (D-338): a material return went in with no SKU, so the SKU went negative.
- **Stock in beyond what was received** (D-342): a GRN could accept 9 of 5.
- **Issued invoices reprinting new buyer details** (H5): issued invoices now keep their own copy (migration 104).
- **Historical rows** DI-1 to DI-6 (7.3): DI-1 and DI-3 are PERFECT APPAREL data and need your decision; the rest are QA or history only.

### 8.4 Missing or broken dependencies, incorrect calculations, UI/backend differences

| Kind | Item | Status |
|---|---|---|
| Broken dependency | Inactive customer, vendor, warehouse or product still usable through the API (D-328..D-331) | fixed |
| Missing FK | `customers.price_list_id`, `quotations.converted_order_id` (G1, G2) | fixed (103) |
| Broken dependency | SKU progress drops the colour on size-only lots (D-336) | fixed |
| Incorrect calculation | Production dashboard rejected and pending come from the size grid, not the stage and FG records (D-339) | **open, H9** |
| Incorrect calculation | Invoice of a challan or whole order has no due date, so ageing is wrong (D-337) | fixed |
| UI/backend difference | The screen fills the due date, the API didn't (D-337) | fixed |
| UI/backend difference | The GRN form enforces accepted = received − rejected, the create API didn't (D-342) | fixed |
| UI/backend difference | An unknown product gave a 500 instead of a message (D-340) | fixed |
| UI/backend difference | The lot page offers only the next status or Close early with a reason; the API accepts "completed" from any status (H10) | open question |
| Concurrency | Two documents at the same moment collided on their number (500) (D-341) | fixed |
| Not built | Credit limit never checked (H8); agent commission not calculated (H2) | open questions |

### 8.5 Remediation plan, by business impact

**Done in this audit (uncommitted, ready to deploy):** D-328..D-338 and D-340..D-342, migrations 103–105, plus the tests listed in each phase. Migrations 103 and 105 change FK actions or add NOT VALID FKs; neither rewrites rows. Deploying needs your "push".

**Decisions needed, highest impact first:**
1. **H8, credit limit** (money at risk): warn or block orders over the customer's limit? Today it is stored and never read.
2. **DI-1, PERFECT APPAREL** (receivables): two paid invoices each have a credit note (₹50,150 and ₹18,880) that never lowered a balance. Keep them as credit on account, or cancel the notes?
3. **D-339 / H9, production dashboard** (management reporting): should rejected and pending follow the stage and FG records, as the cost summary and yield do, or the size grid?
4. **H10, lot completion** (control): should a direct "completed" need a reason, as Close early does, or the stage gate?
5. **H7, FG over-receipt** (stock accuracy): cap FG receipts at what the lot made, warn, or leave as is?
6. **DI-3, PERFECT APPAREL** (stock): Button 12mm White stands at −22.78 in one warehouse from 2026-10-10. Correct it with an adjustment?
7. **H2, agent commission** (payouts): should commission be calculated on invoices or receipts, with a report?
8. **O-1, sizes dropped from a style** (data hygiene): switch their SKUs off automatically, or leave them?
9. H1 (retail in dashboard revenue), H3 (answered: credit notes lower the balance), H4 (answered: local QA only).

**Afterwards:** run `audit-integrity.sql` read-only against production to confirm DI-1, DI-3 and DI-4 there.

### 8.6 Final test run

Clean run of the whole backend suite after every fix above, with migration 105 applied: **219 / 219 PASS, 0 FAIL** (one test per process, 2026-12-22).

---

## Decisions applied (2026-12-22, after the report)

You chose the recommended option for the four top questions. Each is now built and tested.

| # | Your decision | What changed |
|---|---|---|
| H8 | Credit limit: **warn, don't block** | `order_form_context` (and `OrderFormContextOut`) carries the customer's `credit_limit`. The order form shows "Over the credit limit: unpaid ₹X + this order ₹Y = ₹Z, limit ₹L" when unpaid invoices plus this order go over a limit above 0. Saving is still allowed. Open order forms not yet invoiced are not counted, only unpaid invoices, matching the "Unpaid invoices" line under the customer. |
| H9 / D-339 | Dashboard rejected and pending: **follow the stage and FG entries** | `build_production_dashboard` takes rejected from the lot cost summary (stage entries + challans + FG receipt rejects, the same figure the yield uses). Pending = planned − good received − rejected, never below 0. Rework still comes from the size grid, which is the only place it is recorded. **D-339 is closed.** |
| H10 | Completing a lot early: **needs a reason** | `POST /production/lots/{id}/status {status: "completed"}` from cutting or checking, while any planned SKU is short, is refused with 422 REASON_REQUIRED unless a `reason` is sent; with one, the lot is closed early (untouched stages skipped, reason kept), exactly as Close early. From packing, or once every planned SKU is in (the send-early flow), it completes as before. Lots with early dispatches and no reason still get SKUS_SHORT, which lists the short SKUs. The lot page only offers the next step or Close early, so nothing changes on screen. |
| H7 | FG receipt past what the lot made: **warn only** | The Record Output screen warns before saving when finished pieces (good + rejected, all receipts) would go past the good pieces of the lot's last stage that recorded any; the save response carries the same warning (`fg_over_receipt_warning`). Lots that record no stages get no warning. Nothing is refused. |

**Found while testing these:**

**D-343 — Record Output shows no planned quantity on a lot planned by size only.**
- *Seen:* lot S 10 / M 10 with no part colours; the Planned column read "—" for both SKUs, and "Fill planned quantities" did nothing.
- *Root cause:* the modal built its plan only from the lot's part colours (colour × size). The same gap D-336 fixed on the backend's SKU progress.
- *Fix:* with no part colours, a size's plan goes on its SKU when exactly one SKU has that size. When the style makes the size in several colours, the plan can't be split, so none is shown rather than counted twice.

**Tests:**
- `tests/test_audit_decisions.py` covers H7, H8 (through the response model), H9 and H10. Each of the four fails when its change is removed (5 mutations killed, including the response-model field, which the first version of the test missed because it called the service directly).
- **Harness:** `qa-evidence/harness/audit-decisions.mjs`, on the real screens: **18 PASS, 0 FAIL** (tag E2011). Screenshots in `qa-evidence/audit/decisions-<tag>/`.
- `audit-crossmodule.mjs` now expects REASON_REQUIRED for the H10 case: **18 PASS** (tag F5846). `record-output.mjs` (lots planned by colour): 24 PASS, no change.

**Still open:** DI-1 and DI-3 (PERFECT APPAREL data), H2 (agent commission), O-1 (SKUs of sizes dropped from a style).

Full backend suite after the four decisions and D-343: **220 / 220 PASS, 0 FAIL** (one test per process). The sales, order, invoice, lot-dispatch and master-dependency tests were rerun once more on the final code (after the response-model fix): all pass.

### Remaining decisions (2026-12-22)

| # | Your decision | What changed |
|---|---|---|
| DI-1 | **Adjust** the two credit notes | Migration **106** sets `applied_amount = 0` on DEMO-CN-001 (INV/26/0010) and DEMO-CN-002 (INV/26/0011), only while they are still unapplied on a fully paid invoice. Their whole value is now credit on account: bill-to-bill and receivables show Zara India ₹50,150 and Westside Stores ₹18,880 under "credits", nothing outstanding, to be set against later invoices. Note: both are numbered DEMO-… with the reason "[DEMO] Sample sales return", so they look like seed records rather than real returns. |
| DI-3 | **Yes**, correct with an adjustment | Migration 106 adds a +22.78 adjustment of Button 12mm White in the Trim Store at ₹450 (₹10,251.00), with no batch, by the user who made the original issue. The app's own adjustment screen would open a new batch of 22.78 that doesn't exist, so the migration balances the two unbatched movements instead. Only where the balance and the unbatched movements are both still below zero. |
| H2 | Commission is **given when setting up the agent** | No commission calculation added. The rate is entered where the agent is set up: on the customer (agent + %; copied to each order) and on the style (Agent Commission cost line with the agent, amount and TDS; it flows into every lot's cost summary). Closed. |
| O-1 | **Switch off only when safe** (option 2) | See below. |

Migration 106 was run locally twice: the second run found nothing to change. `audit-integrity.sql` no longer reports DI-1 or DI-3; DI-4 (history) remains. On production it runs with the next deploy and changes nothing if those records aren't there.

*Correction to DI-2:* the QA Co A credit notes on INV00060 / INV00061 are 11 notes (₹10.50 to ₹500), all made during QA on 2026-12-16 before the over-credit rule. QA data only; left as they are.

### O-1 — SKUs of sizes taken off a style (built 2026-12-22)

When a style is saved without some of its sizes, each SKU of those sizes is switched off **only if** it has no stock in any warehouse (ledger balance 0) **and** is not on an open order form (confirmed, processing or partial, not closed short) with pieces still to pack. Any other SKU stays on, and the save says why: "Switched off 1 SKU of the removed sizes: …-L-Black. Kept on, switch off on the product when clear: …-M-Black (on open order SO00237), …-S-Black (3 in stock)." The message shows as a banner at the top of the style page after saving (dismissable, shown once). Putting a size back on the style switches its SKUs back on.

- Code: `ProductionService._settle_size_skus`, called from `update_style`; the PATCH response message carries the note; the style form hands it to the style page.
- Tests: `tests/test_style_size_skus.py` (stock, open order, clear, re-add); 4 of 4 mutations killed. Harness `audit-size-skus.mjs` on the real Edit Style screen: **11 PASS, 0 FAIL** (tag 29840), including "the SKU picker no longer offers L".

All audit questions are now answered.
