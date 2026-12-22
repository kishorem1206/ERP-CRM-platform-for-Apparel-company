# ERP/CRM QA audit: Phase 1 findings and Phase 2 plan

Prepared 14 Dec 2026, following `docs/Frontend & backend testing.md`.

Phase 1 was read-only: no code or data was changed.

**Approved 14 Dec 2026.** Your decisions:
1. **Plan approved.** The local QA companies `QA Test Co A` and `QA Test Co B` exist. Each has an owner and a limited "QA Viewer" user (view-only on inventory, production, purchase and masters).
2. **Evidence** goes in `qa-evidence/`, which is git-ignored.
3. **Gaps G1–G7 are unfinished features to fix later.** Each is logged as a defect on its page.
4. **Element lists** are written per page, at the time that page is tested.
5. **Phones: the app is not built for them.** The sidebar is a fixed 268px with no phone menu. This is logged once as gap G12 rather than failed on every page; testing is at desktop widths (1440px and 1024px).
6. **Order changed:** Inventory and Production are tested first, before the order in §7. Their prerequisite data (masters, products, vendors, purchases) is set up through the API as test data. It is not itself being tested.

## 1. Architecture findings

**Frontend**
- Next.js 14 app router, in `frontend/src/app`. 151 routes:
  - 4 sign-in pages, in `(auth)`;
  - the company app, in `(app)`;
  - the Platform Admin, in `platform/`.
- Shared building blocks are reused across pages:
  - `DataTable` (sorting, pagination);
  - `SearchableSelect`, the only dropdown;
  - `DatePicker`, `ModalPortal`;
  - `ReportPage` (filters, CSV, PDF);
  - `PdfDocumentPage` (document view and PDF);
  - the `create/*` modals.
- Server data goes through TanStack Query, with axios in `lib/api.ts`.
- The access token is kept in localStorage. A refresh cookie renews it automatically.
- Sidebar: `components/layout/module-nav-config.tsx`. Every non-detail page is reachable from it or from the Reports hub.
- Permission gates: the `<Can perm>` component and `usePermissions().can`. There are 24 distinct gates in the UI.
- There are no frontend tests: vitest is installed but has no test files.

**Backend**
- FastAPI with async SQLAlchemy 2.0, Postgres, Alembic (head `085`), Redis and Celery.
- 505 routes under `/api/v1`.
- The response envelope is `{success, data, message, meta}`.
- Business rules live in `app/services/*`. PDFs are rendered server-side from `app/templates`.

**Authentication**
- JWT access tokens, with a refresh token in an httpOnly cookie.
- Optional two-factor authentication for users, and separately for the Platform Admin.
- Rate-limited login. Forgot and reset password, which needs SMTP.
- Roles carry permissions (83 permission codes). Endpoints check them with `user.require(...)`.

**Company data isolation**
There are three layers:
1. `tenant_guard`: every id in the path, query or body is checked against the caller's company.
2. Each service filters its queries by company.
3. Postgres row-level security, behind `DB_TENANT_RLS`: 90 tables. It is on locally and off in production.

The backend test suite (112 tests) already covers cross-company access at the API level.

**Local environment**
- docker compose: Postgres on 5433, Redis, backend on 8000, frontend on 3000, nginx on 80, cron.
- The local database holds one company, PERFECT APPAREL. Its data is a copy of real company data.
- No email, WhatsApp or AI keys are configured, so nothing can be sent to real people from local testing.

**Testing tools available**
- Playwright 1.63 with Chromium is installed on this Mac. It is not part of the repo.
- psql access to the local database, to check what was saved.
- The backend pytest suite.

## 2. Inventory

- **Pages:** 151 routes. 147 have their own screen; 4 only redirect. The full tracker with per-page counts is in §10.
- **Interactive elements in page files:** about 673 buttons, 172 dropdowns, 463 inputs or text areas, 45 date pickers and 94 tables. There are also 156 modal or dialog definitions and 149 save/update actions.
- **Not yet counted:** elements inside shared components (create modals, bill editor, style images, document page).
- **Per-element lists:** these counts come from the code. The full element-by-element list for each page is written as the first step of testing that page, and kept in the page's results.
  - **Why:** listing about 1,400 elements up front would go stale as pages are fixed.
  - **Your decision:** say if you want the full list for every page before any testing starts.

## 3. Gaps found before testing (to be confirmed during testing)

| # | Gap | Where | Severity (provisional) | Business impact |
|---|---|---|---|---|
| G1 | **Quotations cannot be sent, approved or converted to a sales order from the screen.** The backend supports all three (`/sales/quotations/{id}/send`, `/approve`, `/convert`), and the list even filters by Approved and Converted. The quotation page only shows the PDF. | `/sales/quotations`, `/sales/quotations/[id]` | High | The quote-to-order flow can't be completed in the app; orders have to be re-entered by hand. |
| G2 | **A sales order can't be cancelled from the screen** (`/sales/orders/{id}/cancel` has no button). | `/sales/orders`, `/sales/orders/[id]` | Medium | Wrong orders stay open and count in the order book. |
| G3 | **Stock date correction has no screen.** The permission `inventory.correct_dates` and the endpoint exist; the stock-ageing report depends on corrected dates. | Inventory | Medium | Ageing stays wrong for back-dated stock. |
| G4 | **Customer and vendor ledgers have no screen** (`/finance/ledger/customer/{id}`, `/finance/ledger/vendor/{id}`). | Finance | Medium | Statement of account isn't available to users. |
| G5 | CRM back-end features with no screen: tags, service areas, duplicate-lead check, lead stage and assignment history, email detail, lead-import history, response-time report. | CRM | Medium (to confirm) | Either unfinished features or dead code. **I need you to say which.** |
| G6 | WhatsApp "send template" and retail "find customer by mobile" endpoints are unused. | CRM WhatsApp, Retail | Low (to confirm) | Possibly superseded by other calls. |
| G7 | Lot fabric and yarn edit endpoints (`PATCH /production/lots/fabrics/{id}`, `/yarns/{id}`) are unused. | Production lots | Low (to confirm) | Possibly superseded by the fabric-processing screens. |
| G8 | **CRM Reports "Export" is a placeholder.** It only shows "Export coming soon". | `/crm/reports` | Low | The button looks real but does nothing. |
| G9 | One native `<select>` remains, against the project rule to always use SearchableSelect. | `/sales/returns` | Low | Inconsistent look and behaviour. |
| G10 | A browser `window.alert` is used for picture-upload failures. | Style form | Low | Inconsistent with the rest of the error handling. |
| G12 | **No phone layout.** The sidebar is a fixed 268px with no way to collapse it and no phone menu; at 390px wide the sidebar takes about 70% of the screen. | Whole app | Medium | The app can't be used from a phone (e.g. on the factory floor). |
| G11 | **Live data (from the SKU check):** 12 styles with no product, 10 finished goods with no style, 2 styles whose name differs from the product's. | Data | Medium | Lots from those styles can't post stock under a style SKU. Already reported to you; awaiting your decision. |

Phase 1 found no buttons without an action and no empty click handlers. The search for "coming soon", TODO and similar markers found only G8.

## 4. How the tests are run

- **Where:** the local docker stack only. **Production is never touched.**
- **Whose data:**
  - **What I create:** two QA companies, made through the local Platform Admin (onboarding): `QA Test Co A` and `QA Test Co B`.
  - **Users:** each company gets an owner, plus one limited-role user for permission tests.
  - **Never touched:** the local PERFECT APPAREL data is never edited.
  - **Test records:** all are created inside the QA companies and named with a `QA-` prefix, so they're easy to find and remove.
- **The real UI:** a Playwright script drives Chromium against `http://localhost`, clicking and typing like a user. For every action it records:
  - the API requests and responses (network log);
  - console errors and failed requests;
  - a screenshot before and after.
- **Checking what was saved:** after each create, edit or delete:
  1. a read-only psql query on the local database confirms the row was written, changed or archived;
  2. the page is reloaded to confirm the change is still there.
- **Company isolation:** for each page with records, as Company B:
  - open Company A's record URLs directly;
  - send Company A's ids through the API;
  - check search and export don't include Company A's rows.

  Expected result: 404 or an empty result, never Company A's data.
- **Permissions:** the limited-role user must not see gated buttons. Calling the same API directly must return 403.
- **Evidence:** screenshots and network logs go to `qa-evidence/<page>/`, a git-ignored folder that is not committed.
- **Defects:** recorded with the doc's fields (Page, Element, Expected, Actual, Severity, Root cause, Evidence, Recommended fix). **No fixes are made during the audit without your approval.**

## 5. Standard test cases by page type

Every page gets the cases for its type. Page-specific cases are added on top (see §6).

**A. List page** (e.g. `/purchase/orders`, `/inventory/products`)
1. Loads with data, shows an empty state when there's nothing, and shows an error state when the API fails (simulated by blocking the request).
2. Every column shows readable values: no raw ids, "undefined" or NaN. Dates and money are formatted.
3. Sorting works on each sortable column, both ways.
4. Pagination: next, previous, last page, and a page beyond the data.
5. Search finds by each searchable field, including SKU where relevant. Search with no match shows the empty state.
6. Each filter and status tab narrows the results correctly, and matches the API parameters sent.
7. Each row action (view, edit, delete, print, PDF, status change) runs and is checked on the server.
8. Create button opens the form; the result appears in the list without a manual refresh.
9. Layout at 1440px and 1024px wide: no overlap or cut-off text. The table scrolls horizontally when needed.
10. Isolation and permission checks.

**B. Create or edit form / modal**
1. Required fields block saving, with a clear message. The backend rejects the same empty values (sent through the API directly).
2. Invalid formats, negative numbers, too many decimals and out-of-range values are rejected. Duplicate codes or names are rejected (where they must be unique).
3. Each dropdown loads options from the right company only, and searching it works.
4. Linked fields update correctly (e.g. picking a product fills unit, GST and last rate).
5. Valid save: correct request, success response, database row written, visible after reload.
6. Edit: changed values saved in the database and shown after reload. Unchanged values are untouched.
7. Cancel and close (Esc, the X, clicking outside) discard changes and write nothing.
8. Double-clicking Save doesn't create two records.
9. A server error is shown to the user and the form keeps what was typed.

**C. Detail page**
1. Loads the right record from the URL. A wrong or other company's id shows "not found", not someone else's data.
2. Every action button runs its workflow (approve, close, complete, cancel, add line, etc.) and the server state changes accordingly. Actions not allowed in the current status are hidden or refused.
3. PDF preview and download open the right document, with the expected content (number, party, lines, SKUs, totals).
4. Attachments: upload (size and type limits), download, delete.
5. Totals and computed figures match a manual calculation.

**D. Report page**
1. Each filter changes the rows as expected. Totals equal the sum of the rows.
2. Figures match a direct database query for the same period.
3. CSV and PDF export open and hold the same rows and columns as the screen.
4. Empty period shows an empty state, not an error.

**E. Delete or archive** (wherever offered)
1. A confirmation step appears.
2. The row is deleted or archived as intended.
3. Records that depend on it are protected: refused with a clear message, or handled correctly.

## 6. Page-specific cases (beyond the standard ones)

| Page | Extra cases |
|---|---|
| Login, forgot and reset password, change password, security | Wrong password; lock-out after repeated failures; 2FA set-up, sign-in with a code, and turning it off; session expiry and silent refresh; sign-out clears the session; reset email (blocked locally without SMTP: the UI and the error are checked). |
| Platform Admin | Create a company (onboarding), suspend and reactivate it (users of a suspended company are signed out and refused), initialise setup data, Platform Owner 2FA. |
| Roles and users | Create a role with selected permissions. A user with that role sees only allowed menus and buttons, and the API refuses the rest. Deactivating a user ends their access. |
| Master data | Every master (units, warehouses, sizes, colours, categories, HSN, processes, brands, style parts): add, rename, deactivate, delete when unused, refuse delete when used. Renaming a size or colour updates the SKUs that use it. |
| Products | Raw materials only (finished goods come from styles). Add variants by dia and colour. Merge two products. The SKU is unique. |
| Styles | Create with sizes, colours, parts, fabrics, trims, packing, processes and pictures. Its product and size/colour SKUs are created. Edit and rename keep the SKUs in step. Copy a style. Linking is limited to a finished-goods product. |
| Purchase orders | Pick by Style name or by SKU, including colour SKUs. Last-rate fill. Vendor filter. Create, approve, cancel. Close with tolerance and the close-approval flow. PDF shows the SKUs. |
| GRN | Receive against PO lines (stock lands under the right SKU), receive free lines, partial receipts, excess and tolerance, rejected quantity, extra cost. The batch is created and the stock ledger is posted. Admin edit of a GRN. |
| Production lot detail (largest page: 116 buttons) | Stages (start, complete with warnings, skip, reopen), size-wise accept/reject/rework (the earlier save bug), entries, vendor challans out and in, trims, fabric allocation and processing, material issue, output to stock by size and colour SKU, costing and the PDF report. |
| Fabric production | Staged flow from a style; yarn issue from a PO; knitting, dyeing and compacting; rolls; completion posts stock. |
| Dyeing | Grey SKU out; colour SKUs in; cost spread. |
| Sales | Quotation to order (G1), delivery against stock, invoice, return. Stock and balances move correctly. PDFs. |
| Finance | Customer payment allocation to invoices, vendor payment allocation to GRNs, credit and debit notes, GST summary figures. |
| Retail | Settings; bill with discounts, coupons, loyalty points and store credit; estimate to bill; returns; receipt print; birthday list; reports. |
| CRM | Lead create, import and assignment rules; pipeline stages; activities, tasks and follow-ups; quotes; WhatsApp and email screens (sending blocked locally: UI and error handling only); automation rules; dashboard and report figures against the database. |
| AI assistant | Blocked locally (no AI key): the UI and the error message are checked only. |

## 7. Testing order and why

1. **Access and platform.** Nothing can be tested without signing in, and the QA companies are created here.
2. **Company admin and masters.** Every other screen picks from users, roles, units, warehouses, sizes, colours and categories.
3. **Products, vendors, customers, size charts.** Purchasing, production and sales all need them.
4. **Styles.** They depend on the masters and products, and production lots are made from them.
5. **Purchasing and stock.** Material must be bought and received before production can use it.
6. **Production.** It consumes stock and produces finished-goods stock.
7. **Sales (B2B).** It needs finished-goods stock and customers.
8. **Finance.** Payments and notes need invoices and GRNs.
9. **Retail.** It needs finished-goods stock and prices.
10. **CRM.** It's largely separate, but links to customers and products.
11. **Reports and dashboards, last.** They are only meaningful once the earlier steps have created data to report on.

## 8. Risks and dependencies

- **Size of the job:** 147 pages, one page per session, with a stop after each. A full pass will take many sessions. The production lot page alone is likely to take one whole session.
- **Docker Desktop on this Mac has stopped twice in recent sessions.** A run may pause until it's restarted.
- **Blocked without external services:** sending email (forgot and reset password, CRM email), WhatsApp sending and the AI assistant. Their screens and error handling are still tested.
- **Real data:** the local database holds a copy of real company data. Testing stays inside the QA companies; PERFECT APPAREL is only read.
- **Row security:** it is on locally but off in production. Isolation results apply to the code. Production adds the same protection once you switch row security on.
- **Not tested:** mobile phone layouts below 1024px, unless you want them; browsers other than Chromium.

## 9. Decisions I need from you

1. **Approve this plan,** including creating the two QA companies and their users in the **local** database.
2. **Evidence folder:** may I add `qa-evidence/` to `.gitignore`?
3. **Gaps G1–G7:** are these unfinished features to fix later, or code to remove? This decides whether each is logged as a defect or as dead code.
4. **Element lists:** per page at test time (my recommendation), or all up front?
5. **Mobile:** should mobile widths be included?

## 10. Application-wide coverage tracker

Status values: Pending, In Progress, Passed, Failed, Blocked, Not Applicable, Deferred.

On 16 Dec 2026 the CRM and Retail (POS) pages, and their reports, were deferred, to be tested later.

The counts are taken from each page's own files (buttons, pickers, inputs or text areas, date pickers, tables, modal or dialog definitions). Elements inside shared components are added when the page is tested.

| Summary | Count |
|---|---|
| Pages discovered | 151 |
| Pages to test | 147 |
| Pages tested | 7 |
| Test cases run | 176 |
| Passed / Failed / Blocked | 120 / 56 / 0 |

**0. Access & platform**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `/login` | 3 | 0 | 3 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-256–D-260) |
| 2 | `/forgot-password` | 1 | 0 | 1 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-261–D-265); codes emailed once SMTP_* are set |
| 3 | `/reset-password` | 1 | 0 | 4 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-261–D-265) |
| 4 | `/change-password` | 1 | 0 | 3 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-266–D-269) |
| 5 | `/settings/security` | 7 | 0 | 3 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-270–D-272) |
| 6 | `/platform/login` | 2 | 0 | 3 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-273–D-276) |
| 7 | `/platform/companies` | 0 | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-277–D-279) |
| 8 | `/platform/companies/new` | 2 | 0 | 4 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-280–D-282) |
| 9 | `/platform/companies/[id]` | 10 | 0 | 2 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-283–D-285) |
| 10 | `/platform/account` | 3 | 0 | 2 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-286–D-288) |

**1. Company administration & masters**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 11 | `/admin` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-289–D-290) |
| 12 | `/admin/company` | 1 | 0 | 5 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-291–D-294) |
| 13 | `/admin/users` | 9 | 0 | 3 | 0 | 1 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-295–D-300) |
| 14 | `/admin/roles` | 5 | 0 | 2 | 0 | 1 | 1 | Passed | Passed | Passed | Fixed, retest passed (D-301–D-304) |
| 15 | `/admin/roles/[id]` | 1 | 0 | 2 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-301–D-304) |
| 16 | `/admin/master-data` | 11 | 1 | 3 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-305–D-308) |

**2. Product, partner & size masters**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 17 | `/inventory/products` | 26 | 8 | 17 | 0 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 4 Medium, 7 Low) |
| 18 | `/purchase/vendors` | 9 | 1 | 23 | 0 | 1 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-309–D-312) |
| 19 | `/purchase/vendors/[id]` | 4 | 1 | 4 | 0 | 0 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-309–D-312) |
| 20 | `/sales/customers` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-313–D-316) |
| 21 | `/sales/customers/new` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-313–D-316) |
| 22 | `/sales/customers/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-313–D-316) |
| 23 | `/production/size-charts` | 8 | 1 | 2 | 0 | 1 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 6 Medium, 2 Low) |

**3. Styles**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 24 | `/production/styles` | New Style, edit, 3 status tabs | 0 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 2 Medium, 1 Low) |
| 25 | `/production/styles/new` | 30+ | 27 | 60+ | 0 | 0 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 3 Medium, 2 Low) |
| 26 | `/production/styles/[id]` | 4 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 3 Medium, 1 Low) |
| 27 | `/production/styles/[id]/edit` | 30+ | 27 | 60+ | 0 | 0 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 1 Low) |

**4. Purchasing & stock**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 28 | `/purchase` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Passed (hub cards) |
| 29 | `/purchase/orders` | 10 | 3 | 6 | 2 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-317–D-320) |
| 30 | `/purchase/orders/[id]` | 7 | 0 | 2 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-317–D-320) |
| 31 | `/purchase/grn` | 8 | 6 | 8 | 2 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-317–D-320) |
| 32 | `/purchase/grn/[id]` | 4 | 0 | 5 | 2 | 1 | 2 | Passed | Passed | Passed | Fixed, retest passed (D-317–D-320) |
| 33 | `/inventory` | 0 (12 links) | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 Medium, 3 Low) |
| 34 | `/inventory/lots` | 6 tabs + trim chips + pager | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 4 Medium, 3 Low) |
| 35 | `/inventory/lots/[id]` | 1 (back) | 1 | 0 | 0 | 2 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 3 Medium, 2 Low) |
| 36 | `/inventory/balance` | 3 | 4 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 1 Medium, 1 Low) |
| 37 | `/inventory/transactions` | 6+ (tabs), pager | 2 | 1 | 2 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 3 Medium, 4 Low) |
| 38 | `/inventory/stock-movement` | 4 tabs + 3 + submit | 7 | 3 | 1 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 4 Medium, 5 Low) |
| 39 | `/inventory/fabric-stock` | 5 tabs + 1 | 1 | 4 | 0 | 3 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 1 Medium, 5 Low) |
| 40 | `/inventory/dyeing` | 6 | 5 | 4 | 1 | 1 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 3 Medium, 3 Low) |
| 41 | `/inventory/fabric-reports` | 9 reports + 6 ranges + 2 exports | 0 | 0 | 2 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 5 Medium, 2 Low) |

**5. Production**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 42 | `/production` | 12 links | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 Medium, 1 Low) |
| 43 | `/production/fabric-production` | 10 | 5 | 9 | 0 | 2 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 2 Medium, 1 Low) |
| 44 | `/production/fabric-production/[id]` | 4 | 6 | 8 | 3 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 6 Medium, 2 Low) |
| 45 | `/production/lots` | 7 | 5 | 8 | 1 | 1 | 3 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 3 Medium, 2 Low) |
| 46 | `/production/lots/[id]` | 116 | 22 | 75 | 11 | 8 | 38 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 7 Medium, 2 Low) |
| 47 | `/production/mis` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 3 Medium, 1 Low: D-128–D-131) |
| 48 | `/production/mis/[id]` | 3 | 0 | 4 | 0 | 1 | 2 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 1 Medium, 1 Low: D-132–D-134) |
| 49 | `/production/outputs` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 Medium, plus D-128–D-131) |
| 50 | `/production/outputs/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 Low: D-136) |
| 51 | `/production/dashboard` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 Medium, 1 Low: D-137–D-138) |

**6. Sales (B2B)**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 52 | `/sales` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-139) |
| 53 | `/sales/price-lists` | 13 | 0 | 2 | 2 | 0 | 9 | Passed | Passed | Passed | Fixed, retest passed (D-140–D-144) |
| 54 | `/sales/price-lists/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-145) |
| 55 | `/sales/quotations` | 7 | 3 | 6 | 2 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-146, D-147, D-149–D-151) |
| 56 | `/sales/quotations/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-148, D-152) |
| 57 | `/sales/orders` | 7 | 3 | 9 | 2 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-153–D-156) |
| 58 | `/sales/orders/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-157, D-152) |
| 59 | `/sales/deliveries` | 6 | 3 | 11 | 1 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-158–D-163) |
| 60 | `/sales/deliveries/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-164) |
| 61 | `/sales/invoices` | 5 | 3 | 1 | 2 | 1 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-165–D-172, D-174) |
| 62 | `/sales/invoices/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-173, D-174) |
| 63 | `/sales/returns` | 5 | 2 | 3 | 1 | 2 | 3 | Passed | Passed | Passed | Fixed, retest passed (D-175–D-179) |
| 64 | `/sales/returns/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-180) |

**7. Finance**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 65 | `/finance` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Passed (no defects) |
| 66 | `/finance/payments` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-182–D-186) |
| 67 | `/finance/payments/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-187) |
| 68 | `/finance/vendor-payments` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-188–D-192, D-194) |
| 69 | `/finance/vendor-payments/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-193) |
| 70 | `/finance/credit-notes` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-195–D-200) |
| 71 | `/finance/credit-notes/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-201) |
| 72 | `/finance/debit-notes` | 0 | 0 | 0 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-202–D-207) |
| 73 | `/finance/debit-notes/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-208) |
| 74 | `/finance/gst` | 1 | 0 | 0 | 0 | 2 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-209–D-213) |

**8. Retail (POS)**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 75 | `/sales/retail/settings` | 1 | 1 | 6 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 76 | `/sales/retail/customers` | 1 | 2 | 2 | 0 | 1 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 77 | `/sales/retail/customers/[id]` | 4 | 0 | 2 | 0 | 2 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 78 | `/sales/retail/bill` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 79 | `/sales/retail/estimates` | 1 | 0 | 1 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 80 | `/sales/retail/estimates/create` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 81 | `/sales/retail/estimates/[id]` | 8 | 1 | 1 | 0 | 0 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 82 | `/sales/retail/invoices` | 3 | 0 | 1 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 83 | `/sales/retail/invoices/[id]` | 7 | 1 | 3 | 0 | 1 | 3 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 84 | `/sales/retail/receipts/[batch]` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 85 | `/sales/retail/returns` | 0 | 0 | 1 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 86 | `/sales/retail/returns/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 87 | `/sales/retail/coupons` | 5 | 0 | 1 | 0 | 2 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 88 | `/sales/retail/loyalty` | 1 | 1 | 7 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 89 | `/sales/retail/credit` | 7 | 2 | 6 | 0 | 3 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 90 | `/sales/retail/birthdays` | 1 | 2 | 5 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 91 | `/sales/retail/reports` | 3 | 1 | 1 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 92 | `/sales/retail/dashboard` | 1 | 0 | 0 | 0 | 2 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |

**9. CRM**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 93 | `/crm/settings` | 29 | 5 | 20 | 0 | 0 | 17 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 94 | `/crm/products` | 6 | 1 | 6 | 0 | 1 | 5 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 95 | `/crm/products/new` | 3 | 1 | 5 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 96 | `/crm/organizations` | 10 | 0 | 5 | 0 | 1 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 97 | `/crm/organizations/new` | 3 | 0 | 5 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 98 | `/crm/persons` | 14 | 2 | 6 | 0 | 1 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 99 | `/crm/persons/new` | 6 | 2 | 5 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 100 | `/crm/persons/[id]` | 9 | 0 | 2 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 101 | `/crm/customers` | 5 | 0 | 1 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 102 | `/crm/customers/new` | 11 | 6 | 39 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 103 | `/crm/customers/[id]` | 10 | 5 | 38 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 104 | `/crm/leads` | 31 | 7 | 5 | 0 | 1 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 105 | `/crm/leads/new` | 4 | 6 | 3 | 1 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 106 | `/crm/leads/[id]` | 48 | 7 | 16 | 6 | 0 | 12 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 107 | `/crm/activities` | 23 | 1 | 2 | 2 | 1 | 3 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 108 | `/crm/activities/new` | 4 | 1 | 2 | 2 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 109 | `/crm/tasks` | 3 | 2 | 0 | 0 | 1 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 110 | `/crm/my-work` | 4 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 111 | `/crm/quotes` | 13 | 4 | 9 | 1 | 1 | 4 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 112 | `/crm/quotes/[id]` | 11 | 0 | 0 | 0 | 1 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 113 | `/crm/email` | 8 | 0 | 5 | 0 | 0 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 114 | `/crm/whatsapp` | 8 | 0 | 3 | 0 | 0 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 115 | `/crm/whatsapp-automation` | 7 | 0 | 0 | 0 | 2 | 1 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 116 | `/crm/ad-spend` | 6 | 0 | 0 | 0 | 1 | 2 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 117 | `/crm/dashboard` | 0 | 0 | 0 | 0 | 1 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 118 | `/crm/reports` | 1 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |

**10. Reports, dashboards & assistant**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 119 | `/reports` | 0 | 0 | 1 | 0 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-214) |
| 120 | `/reports/purchases` | 0 | 1 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-215–D-219) |
| 121 | `/reports/purchasing/po-register` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-220–D-224) |
| 122 | `/reports/purchasing/grn-register` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-221, D-222, D-224, D-225) |
| 123 | `/reports/purchasing/vendor-payable-ageing` | 0 | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-226) |
| 124 | `/reports/inventory/stock-summary` | 0 | 3 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-227–D-229) |
| 125 | `/reports/inventory/stock-movement` | 0 | 3 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-230) |
| 126 | `/reports/inventory/material-lot-register` | 0 | 3 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-228, D-229, D-231) |
| 127 | `/reports/stock-ageing` | 0 | 2 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-229, D-232) |
| 128 | `/reports/production` | 0 | 1 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-233) |
| 129 | `/reports/production/lot-costing-register` | 0 | 3 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-234) |
| 130 | `/reports/production/material-consumption` | 0 | 1 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-235) |
| 131 | `/reports/production/job-work-outstanding` | 0 | 3 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-236) |
| 132 | `/reports/sales` | 0 | 0 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-237) |
| 133 | `/reports/sales/order-book` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-238) |
| 134 | `/reports/sales/invoice-register` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-239) |
| 135 | `/reports/sales/quotation-register` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-240) |
| 136 | `/reports/sales/by-product` | 0 | 2 | 1 | 1 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-241) |
| 137 | `/reports/finance/receipt-register` | 0 | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-242) |
| 138 | `/reports/finance/payment-register` | 0 | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-242) |
| 139 | `/reports/finance/credit-note-register` | 0 | 0 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-243) |
| 140 | `/reports/finance/debit-note-register` | 0 | 0 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-243) |
| 141 | `/reports/gst` | 1 | 0 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-244) |
| 142 | `/reports/crm/lead-ageing` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 143 | `/reports/crm/lead-acquisition-cost` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 144 | `/reports/crm/task-performance` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 145 | `/reports/crm/platform-analytics` | 0 | 0 | 0 | 0 | 0 | 0 | Deferred | Deferred | Deferred | Deferred (CRM / Retail: to be tested later) |
| 146 | `/dashboard` | 1 | 0 | 0 | 0 | 1 | 1 | Passed | Passed | Passed | Fixed, retest passed (D-245–D-250); Today's Activities pop-up deferred with CRM |
| 147 | `/ai-assistant` | 3 | 0 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (D-251–D-255) |

**Redirect-only routes (no screen of their own)**

| Page | Overall |
|---|---|
| `/ (root)` (redirects to /dashboard) | Not Applicable |
| `/platform` (redirects to /platform/companies) | Not Applicable |
| `/crm` (redirects to /crm/dashboard) | Not Applicable |
| `/sales/retail` (redirects to /sales/retail/bill) | Not Applicable |

## 11. Results by page

Evidence (screenshots, API logs, results.json) is in `qa-evidence/<page>/`, which git ignores. Tests run against the local stack only, as QA Test Co A (owner and viewer) and QA Test Co B. Defect IDs are global across the audit.

### 11.1 `/inventory/products` (tested 14 Dec 2026)

**Elements:**
- **Page:** Add Raw Material; group tabs (Raw Materials, Finished Goods, All); kind chips (All kinds, Yarn, Fabric, Trims, Packing, Other); search; count; table (10 columns, sortable SKU, Name and Sub-category; client pages of 25); row Edit and Merge icons; Merge History panel.
- **Add/Edit Product modal:** Kind, Sub-category (can add new), SKU, Name, Unit, HSN Code (can add new), Brand (can add new), 4 prices, fabric details (type, composition, GSM, construction), style details (fit, season, gender; finished goods only), Description, Active toggle, Save and Cancel.
- **SKUs section:** dia or size, colour (can add new), Add SKU, delete with Delete/Keep confirm.
- **Merge modal:** target picker, notes, Merge and Cancel.

**Results:** 42 cases (26 page + 16 dropdown); 32 passed, 10 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| P01 | UI | Header, tabs, kind chips, search, 10 columns (header reads SKU) | Pass |
| P02 | Validation | Empty form blocked, no request | Pass |
| P03 | Create + DB | Fabric with unit, HSN, prices, GSM, fabric type, notes saved; row and database match | Pass |
| P04 | Validation | Duplicate SKU refused with message | Pass (wording, see D-007) |
| P05 | Validation | SKU that differs only by case or spaces | **Fail** (D-004) |
| P06 | Validation | Negative cost, 301-char name, 51-char SKU, finished good, unknown kind refused (422/400); UI blocks negative cost | Pass |
| P07 | Create | Trim via kind picker and sub-category | Pass |
| P08 | Filters | Kind chips, Finished Goods tab (empty message), All | Pass |
| P09 | Search | By SKU and name; no-match message | Pass |
| P09b | Search | `%` is treated literally | **Fail** (D-006) |
| P10 | Sort | SKU ascending and descending | Pass |
| P11 | Edit | SKU locked; added dia and dia+colour SKUs; duplicate SKU refused | Pass |
| P12 | Edit + DB | Rename saves; SKUs rebuilt (`QA-Fabric-30s-SJ-R2-34dia`) | Pass |
| P13 | Edit + DB | Delete an unused SKU with confirm | Pass |
| P14 | Merge + DB | Duplicate merged; source leaves list; history shows source → target, notes, user, time | Pass |
| P15 | Merge | Yarn merged into fabric | **Fail** (D-002) |
| P16 | Edit | Deactivated product can be found again | **Fail** (D-001) |
| P17 | Pagination | Footer "1–25 of 28", page 2 of 2 | Pass |
| P17b | Pagination | Searching while on page 2 | **Fail** (D-003) |
| P18 | Console | No unexpected console errors or 5xx (only the expected 409s and aborted link prefetches) | Pass |
| P19 | Phone | 390px width | **Fail** (G12, D-011) |
| I01 | Isolation | Company B's list (UI and API) shows none of A's products | Pass |
| I02 | Isolation | B gets 404 reading, editing, deleting, adding SKU, merging into A's product, using A's category or colour; same SKU allowed in B; B sees no A merge history; A's product unchanged | Pass |
| R01 | Permissions | Viewer sees no Add, Edit or Merge controls | Pass |
| R02 | Permissions | Viewer row click opens an editable form with Save | **Fail** (D-005) |
| R03 | Permissions | Viewer API create, edit, delete, add SKU, merge → 403; read → 200 | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-001 | Medium | List + Active toggle | An inactive product can be found and switched back on | Once switched off, the product disappears; the page has no way to show it. The "Merged → X" status label can never appear. | `list_products` defaults `active_only=True` (`backend/app/api/v1/endpoints/products.py:80`); the page never sends `active_only=false` (`frontend/.../inventory/products/page.tsx:270`) | `11-A-after-deactivate.png` | Status filter (Active / Inactive / All) |
| D-002 | Medium | Merge | Merge only between products of the same kind | Yarn QA-YRN-001 merged into fabric QA-FAB-001 (201); its stock and order history moves onto a fabric | `MergeService.merge_products` (`backend/app/services/product_merge.py:47`) checks company, self, already merged and target active, not `product_type`; the modal offers every kind (`page.tsx:133`) | `results.json` P15; `product_merge_logs` row | Refuse different kinds in the service; filter the target list |
| D-003 | Medium (shared) | Table paging | Changing search or filter shows matches | On page 2, searching "QA-FAB" shows "No products found" while the count says "1 product"; the pager is hidden, so you can't go back | `DataTable` keeps `page` when `data` changes (`frontend/src/components/shared/data-table.tsx:38,62`). **Affects every page that uses DataTable.** | `12-A-search-from-page2.png` | Reset or clamp the page when data changes |
| D-004 | Low | SKU (create) | SKUs unique regardless of case and spaces | `qa-fab-001` and `" QA-FAB-001 "` both saved next to `QA-FAB-001`; the padded one is stored with spaces (API only; the form trims) | Exact-match check (`products.py:141`), case-sensitive unique `(company_id, code)`, no trim on the server | `results.json` P05 | Trim on the server; compare case-insensitively (check live data for existing case clashes before adding an index) |
| D-005 | Low | Row click (viewer) | Read-only view without edit rights | Editable form with Save Changes; saving shows "Permission required: master_data.edit" (server correctly 403s) | `onRowClick` always opens the edit modal (`page.tsx:388`); the modal doesn't check `master_data.edit` | `02-Aview-row-click.png`, `03-Aview-save-attempt.png` | Read-only modal without edit permission |
| D-006 | Low | Search | `%` and `_` match literally | `%` matches every product | `ilike(f"%{search}%")` without escaping (`products.py:111`); same pattern is likely in other list endpoints | `results.json` P09b | Escape LIKE wildcards in a shared helper |
| D-007 | Low | Duplicate SKU message | Says "SKU" | "Product code 'QA-FAB-001' already exists" | Message text (`products.py:144`) | `05-A-dup-sku.png` | Reword to "SKU 'X' already exists" |
| D-008 | Low | Empty state | Viewers aren't told to use a button they lack | "Click '+ Add Raw Material' to create one" shown to everyone | `emptyMessage` ignores permissions (`page.tsx:386`). Found in code review; not shown in the UI because the viewer had rows. | code | Permission-aware message |
| D-009 | Low | List size | Every product reachable; count shows the total | Loads at most 200 (`page_size=200`, `page.tsx:270`); the count shows only those loaded. Production has 71 today. | Client-side list capped at 200 | code | Server paging, or show `meta.total` |

**Dropdowns** (8: Kind, Sub-category, Unit, HSN Code, Brand, SKU Size, SKU Colour, Merge target; all SearchableSelect):

| ID | Case | Result |
|---|---|---|
| DD01 | Kind lists the 5 raw kinds only, no Finished good, can't be cleared | Pass |
| DD02 | Escape closes the list but not the modal; clicking outside closes it | Pass |
| DD03 | Unit: all 9 company units; search "kilo" → Kilogram; Enter picks the only match; "No results" message; × clears | Pass |
| DD04 | Sub-category shows only that kind's sub-categories | **Fail** (D-015) |
| DD04b | Sub-category resets when the kind changes to one it doesn't fit (Button under Trims → none under Fabric) | Pass |
| DD05 | Sub-category add-new: existing name shows "already exists"; new one is saved with the right kind and selected | Pass |
| DD06 | Brand: empty list invites adding one; add-new saves and selects; HSN searchable by code (GST % shown); product saves brand, sub-category, unit, HSN | Pass |
| DD07 | Edit form shows the saved values in every dropdown; changing Unit and clearing Brand saves | Pass |
| DD08 | SKU Size lists all 13 sizes; Colour add-new; SKU built from both (`QA-Snap-12mm-XL-QA-Teal-…`) | Pass |
| DD09 | Fabric SKUs: dia input plus Colour, no Size; the new colour is offered | Pass |
| DD10 | Merge target leaves out the product itself and merged ones; searchable by SKU; offers every possible target | **Fail** (D-014) |
| DD11 | HSN add-new opens the Add HSN Code form; saved and selected | Pass |
| DI01 | Company B's Brand, Colour and Sub-category lists don't include A's new entries | Pass |
| DI02 | One company can't see or change another's HSN entries | **Fail** (D-013) |
| DV01 | Viewer: no add-new rows in Sub-category, HSN or Brand; no Add SKU | Pass |
| DC01 | No console errors or 5xx during dropdown tests | Pass |

**Defects found by the dropdown tests:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-013 | **High** (cross-company) | HSN Code dropdown, add-new | One company can't change what another company uses | HSN codes are one list shared by all companies. Company B saw the HSN code Company A had just added, then changed its GST rate from 5% to 28%; Company A's product then showed 28% GST. Any owner can also delete unused codes. | `hsn_codes` has no `company_id`; `POST/PATCH/DELETE /master/hsn` only check `master_data.*` (`backend/app/api/v1/endpoints/master.py:753-810`) | `dropdowns/results.json` DI02 | Only the platform owner may add or change shared HSN codes (or give each company its own); companies keep picking from the list |
| D-014 | Medium | Merge target dropdown | Every active product of the same kind can be picked | Lists only the products the table currently holds: after searching for the duplicate, the list is empty; under the Trims filter only trims; never more than 200 | `MergeProductModal` gets `allProducts={data}`, the filtered table data (`page.tsx:287`) | `dd10/01-merge-under-trims.png`, DD10 | Load targets on their own (same kind, active) |
| D-015 | Low | Sub-category dropdown | Only sub-categories of the chosen kind | Every kind also lists Yarn, Fabric, Trim, Packing Material, Finished Goods, so a fabric can be filed under "Yarn" | Each new company gets these 5 categories with no kind (`backend/app/services/company_defaults.py:52,172`); the modal shows kind-less categories for every kind (`product-form-modal.tsx:107`) | DD04 | Give the defaults a kind, or hide kind-less ones |

**Application-wide findings seen on this page:**

| ID | Severity | Finding | Root cause | Evidence |
|---|---|---|---|---|
| D-010 | Medium | Sidebar shows "admin@company.com / Administrator" and avatar "A" for every user (here qa-a-owner and qa-a-viewer) | Hard-coded text (`frontend/src/components/layout/app-sidebar.tsx:174-175`) | `01-A-initial.png`, `01-Aview-list.png` |
| D-011 | Medium (fix later) | No phone layout (G12): at 390px the sidebar keeps 268px and the page is squeezed into about 120px | Fixed-width sidebar with no mobile breakpoint | `13-A-phone.png` |
| D-012 | Low | No audit trail for product create, edit or deactivate. The `audit_logs` table has 0 rows; only merges are logged. | `audit_logs` is never written by the app (only platform and production keep their own logs) | database query |

### 11.2 `/inventory` hub (tested 14 Dec 2026)

**Elements:**
- **Header.**
- **Materials cards:** Material Lots, Stock Balance.
- **Operations cards:** Stock Movement, Products, Transaction Log.
- **Warehouses panel:** one tile per warehouse with name, code, stock value, item count and "N without a rate"; each tile links to Stock Balance.
- **No dropdowns, inputs, tables or modals.**

**Test data:** Company A received three items by API:
- QA-FAB-001: 50 kg at ₹120.50, into Fabric Store;
- QA-TRM-001: 100 pcs at no rate, into Fabric Store;
- QA-PCK-01: 200 pcs at ₹2, into Packing Store.

Company B received 10 kg of its own QA-FAB-001 at ₹99.

**Results:** 13 cases; 8 passed, 5 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| H01 | UI | Header, two sections, 5 cards, Warehouses panel | Pass |
| H02 | Navigation | All 5 cards open their pages without errors | Pass |
| H03 | Data | 7 tiles, one per warehouse; every value, item count and "without a rate" matches the stock ledger | Pass |
| H03b | Data | Fabric Store = 50 × ₹120.50 = ₹6,025 ("2 items · 1 without a rate"); Packing Store ₹400 | Pass |
| H04 | Navigation | A warehouse tile opens Stock Balance for that warehouse | **Fail** (D-018) |
| H05 | Navigation | Reachable from the sidebar "Inventory" label | Pass |
| H06 | UI | Hub lists every Inventory page | **Fail** (D-019) |
| H07 | Errors | A failed stock load is reported | **Fail** (D-016) |
| H08 | Empty | No warehouses: the panel explains it | **Fail** (D-017) |
| H09 | Phone | 390px width: content gets 122px | **Fail** (D-011) |
| H10 | Console | No console errors or 5xx | Pass |
| R01 | Permissions | Viewer without `inventory.value` sees "—" on every tile; the API returns no values | Pass |
| I01 | Isolation | B sees its own 7 warehouses with its own stock (Fabric Store ₹990), none of A's; asking for A's warehouse → 404 | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-016 | Medium | Warehouses panel | If stock can't load, say so | Every warehouse shows "₹0 · 0 items in stock" (the request failed after one retry), which reads as empty warehouses | `WarehouseSummary` ignores `balance.isError` and `warehouses.isError` (`frontend/src/components/inventory/warehouse-summary.tsx:16-35`) | `03-A-balance-error.png` | Show an error message with a retry |
| D-017 | Low | Warehouses panel | With no warehouses, explain it and link to where they're added | The panel shows only its heading | No empty state in `WarehouseSummary`. New companies get 7 warehouses, so this is rare. | `04-A-no-warehouses.png` | Empty message |
| D-018 | Low | Warehouse tile | Opens Stock Balance filtered to that warehouse | Opens the unfiltered list; Packing Store rows appear after clicking Fabric Store | Every tile links to plain `/inventory/balance` (`warehouse-summary.tsx:41`) | `02-A-tile-click.png` | Link with `?warehouse_id=` and have Stock Balance read it |
| D-019 | Low | Cards | The hub lists the Inventory pages the sidebar shows | Fabric Stock, Fabric Dyeing and Fabric Reports have no card. The Products card still says "Styles, yarns…", though finished goods now come from Styles. | Card list not updated (`frontend/src/app/(app)/inventory/page.tsx:18-57`) | H06 | Add the 3 cards; update the wording |

### 11.3 `/inventory/balance` (tested 14 Dec 2026)

**Elements:**
- **Status tabs:** In Stock, Out of Stock, All.
- **Filter dropdowns:** Product, Category, Warehouse, Customer.
- **Search box.**
- **Table:** Warehouse, Product, SKU, Type, Balance, Value; client pages of 20.
- **Count.**

**Test data (Company A, by API):**
- QA-FAB-001: 10 of its 50 kg issued.
- QA-PCK-01: all 200 pcs issued, leaving 0.
- QA-PCK-02: 30 pcs received at ₹3, then the product switched off.
- GRN00001 (made while checking the GRN SKU switch) added 20 kg of QA-FAB-001's 34dia SKU at ₹118.

**Results:** 17 cases; 14 passed, 3 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| B01 | UI + Data | 6 columns; In Stock rows and count equal the stock ledger (4 rows) | Pass |
| B02 | Data | SKU column: the 34dia variant SKU; the product code for items without SKUs | Pass |
| B03 | Data | 50 kg at ₹120.50, 10 issued → 40 kg, ₹4,820 | Pass |
| B04 | Data | QA-PCK-01 issued to 0 leaves In Stock and appears in Out of Stock; All = both | Pass |
| DD1 | Dropdown | Product: all 29 active company products with SKU; search by SKU; selecting filters (2 rows); clear restores | Pass |
| DD1b | Dropdown | Product filter offers an inactive product that still holds stock | **Fail** (D-022) |
| DD2 | Dropdown | Category: all 21 company categories; "Button" → only the button; no-match message | Pass |
| DD3 | Dropdown | Warehouse: the 7 company warehouses; Packing Store → only its rows | Pass |
| DD4 | Dropdown | Customer: lists company customers ("Nothing to choose yet": Company A has none). Filtering by a customer's orders is checked on the Sales pages. | Pass (list only) |
| DD5 | Dropdown | Warehouse + category combine; Escape closes | Pass |
| B05 | Search | By SKU, warehouse and name; no-match message | Pass |
| B06 | Errors | A failed load is reported | **Fail** (D-021) |
| B07 | Console | No console errors or 5xx | Pass |
| I03 | Isolation | After A signs out and B signs in on the same tab, B sees none of A's data | **Fail** (D-020) |
| R01 | Permissions | Viewer: rows and filters work; every value "—" | Pass |
| I01 | Isolation | B sees only its own row (B fabric, ₹990) | Pass |
| I02 | Isolation | B asking with A's product or warehouse id → 404 | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-020 | **High** (application-wide, cross-company) | Sign out / sign in | Nothing from the previous user is shown to the next one | On the same browser tab, after qa-a-owner signed out and qa-b-owner signed in, Stock Balance still showed Company A's 4 rows with values, and B's Product filter listed A's products. No new request was made. The same happens when an owner signs out and a viewer signs in (the viewer sees values). | Sign-out removes only the "who am I" query (`frontend/src/components/layout/app-sidebar.tsx:31-36`); sign-in doesn't clear the cache (`app/(auth)/login/page.tsx:52,71`); cache keys don't include the user or company; data counts as fresh for 60 s (`app/providers.tsx:12`), filter lists for 5 min (`components/reports/filter-sources.ts:19`) | `06-B-after-switch-table.png`, `07-B-after-switch-product-dropdown.png` | Clear the whole query cache on sign-out, on sign-in and when a session ends |
| D-021 | Medium | Table | If stock can't load, say so | Shows "No records found.", which reads as no stock | The page ignores the query's error state (`frontend/src/app/(app)/inventory/balance/page.tsx:110`); same pattern as D-016 | `05-A-error.png` | Error message with retry (ideally in the shared DataTable) |
| D-022 | Low | Product filter | Any product that holds stock can be picked | QA-PCK-02 (switched off, 30 pcs in Packing Store) shows in the table but not in the filter ("No results") | `useProductOptions` asks `/products` with its default `active_only=true` (`components/reports/filter-sources.ts:31`); the same list feeds 6 report filters | DD1b | Include inactive products in filter lists |

**Notes:**
- Balances show 4 decimals ("40.0000 kg"); cosmetic, no defect logged.
- Categories are flat (no parent), so choosing a kind-less default such as "Trim" doesn't include "Button" items (see D-015).
- The phone layout is as in D-011.

**Audit housekeeping (14 Dec 2026):**
- **Login bodies in the harness log:** the harness was saving login request bodies, including the local QA password, into `network.json`. Those entries were removed, the harness no longer records `/auth/` bodies, and the four QA users' password was changed.
- **HSN 99887:** the first dropdown run changed the GST rate of the old local HSN code 99887 ("Test trims") to 28%; it was put back to 5%. Later runs use a fresh QA-only HSN code.
- **Change made on request (not an audit fix):** the New GRN form got the "Show items by: Style name | SKU" switch (commit abbd711, pushed to main). It was checked in the browser, 8 of 8 passing: free picker and PO-line picker in both modes, a locked PO line shows name and SKU, the choice is shared with the PO form, and the GRN saved under the PO line's SKU.

### 11.4 `/inventory/transactions` (tested 14 Dec 2026)

**Elements:**
- **Type tabs:** All, Stock In, Stock Out, Transfer In, Transfer Out, Adjustment.
- **Table:** Date, Type, Ref Type, Product (with SKU), Warehouse, Qty, Unit Cost, Total, Account, Notes; client pages of 20.
- **Count.**
- **No dropdowns, search or date filter** on this page (see D-025), so there were no dropdown cases to run.

**Test data (Company A, by API):** the 7 movements already there, plus 50 manual stock-ins of 1 pc of QA-TRM-001 at ₹1 (notes "QA p4 bulk …", "QA p4 fresh…") to take the log past 50 rows.

**Results:** 18 cases; 10 passed, 8 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| T01 | UI | Page loads with its 10 columns | Pass |
| T02 | Data | Count equals the server total (7) | Pass |
| T03a–d | Data | Stock In (5), Stock Out (2), Transfer In (0), Adjustment (0) tabs show exactly that type | Pass (4) |
| T04 | Data | Every transaction type has a tab | **Fail** (D-026) |
| T05 | UI | Date in the app's format ("14 Dec 2026") | **Fail** (D-028) |
| T06 | UI | Reference readable and linked to its document | **Fail** (D-027) |
| T07 | UI | Quantity shows its unit | **Fail** (D-028) |
| T08 | Data | All 56 movements reachable | **Fail** (D-023) |
| T09 | Data | A new movement shows when you come back to the page | Pass |
| T10 | Filters | Product, warehouse and date filters (the API supports them) | **Fail** (D-025) |
| T11 | Isolation | Company B's movements never appear for A | Pass |
| T12 | Errors | A failed load is reported | **Fail** (D-024) |
| T13 | Phone | 390 px: no sideways page overflow; the table scrolls inside its card | Pass |
| T14 | Permissions | Viewer (inventory.view only) sees movements; costs withheld by the server | Pass |
| T15 | Permissions | Viewer: cost columns hidden instead of all "—" | **Fail** (D-029) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-023 | Medium | Table / count | Every movement can be reached; the count is the true total | With 56 movements the page says "50 records" and the 6 oldest can't be reached at all. On live data (hundreds of movements) most of the history is hidden. | The page calls `/inventory/transactions` with no `page` / `page_size` (`frontend/src/app/(app)/inventory/transactions/page.tsx:96`); the API defaults to 50 (`backend/app/api/v1/endpoints/inventory.py:171`); the count uses the rows received, not `meta.total` (`page.tsx:141`) | `02-over-50.png` | Page through the server (or load with a date range) and show `meta.total` |
| D-024 | Medium | Table | If the log can't load, say so | The count stays "Loading…" for ever and the table says "No records found." | The page ignores the query's error state (`page.tsx:91-99,141,146`); the DataTable `error` / `onRetry` added for D-021 isn't used here | `03-error.png` | Pass `error` and `refetch` to DataTable; show "—" for the count |
| D-025 | Medium | Filters | Trace one product, warehouse or period | Only the type tabs. No product, warehouse or date filter and no search, though the API already accepts `product_id`, `warehouse_id`, `from_date`, `to_date` (`inventory.py:165-169`) | Not built on the page | T10 | Add Product, Warehouse (SearchableSelect) and From/To date filters, plus search |
| D-026 | Low | Type tabs | Every kind of movement has a tab | "batch split" (104 rows in the local data, written by migration 079 when older stock was split into FIFO batches) and "receipt" (11 old demo rows) show only under All | `TYPE_TABS` lists 5 fixed types (`page.tsx:32-39`) | T04 | Add "Batch split" (and any other type in use), or build the tabs from the types present |
| D-027 | Low | Ref Type | Readable reference, e.g. "GRN GRN00001", linked to it | Raw codes: "manual", "purchase_entry", "batch_split"; no document number or link | The API sends only `reference_type` / `reference_id`; the page prints the code (`page.tsx:58`) | `01-loaded.png` | Map codes to labels and return the document number with a link |
| D-028 | Low | Date / Qty | Date as elsewhere ("14 Dec 2026"); quantity with its unit | "2026-12-14"; "+30.00" with no unit; the "Account" heading is the person who made it | Raw values printed (`page.tsx:42,75,84`) | `01-loaded.png` | Use `fmtDate`, add the unit, rename "Account" to "By" |
| D-029 | Low | Cost columns | A user who can't see values doesn't get two columns of "—" | Viewer sees Unit Cost and Total full of "—" | Columns are fixed; the page doesn't check `inventory.value` | T15 | Hide the two columns without `inventory.value` |

**Notes:**
- Rows are newest first (date, then time entered). The columns can't be sorted; not logged.
- `/reports/inventory/stock-movement` reads the same API, so D-023 may affect that report too. It will be checked on its own page.
- Manual stock-in, stock-out and the dyeing page require `inventory.create`, which is not in the seed permission list (`backend/app/db/seed.py:31` lists `inventory.receive` / `inventory.issue`). It exists in the database, so it works today. Logged here as an observation to check on the Stock Movement page.

### 11.5 `/inventory/stock-movement` (tested 14 Dec 2026)

**Elements:**
- **Movement tabs:** Stock In, Stock Out, Transfer, Adjustment (with Add / Reduce / Replace); `?type=` opens a tab directly.
- **Dropdowns:** Product, Warehouse (or From / To Warehouse), Unit, Material Type.
- **Inputs:** Quantity, Unit Cost (Stock In and Transfer), Date, Notes / Reason.
- **Current balance** line with the balance after this movement.

**Test data (Company A):** movements of QA-TRM-001 in Trim Store and Main Warehouse through the form ("QA p5 count" etc.). The API edge cases wrote 6 bad rows (negative, future-dated, wrong unit, inactive product, wrong kind); those rows and their 5 batches were deleted afterwards, local QA data only.

**Results:** 33 cases (28 page + 5 dropdown); 19 passed, 14 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| S01–S02 | UI | 4 tabs; `?type=adjust` opens Adjustment | Pass |
| DD1 | Dropdown | Product: company products only, with SKU; search by SKU | Pass |
| DD2 | Dropdown | Switched-off products not offered for a new movement | **Fail** (D-036) |
| DD3 | Dropdown | Warehouse: the company's 7 warehouses | Pass |
| DD4 | Dropdown | Unit: all 9 units | Pass |
| DD5 | Dropdown | Material type covers every product kind | **Fail** (D-033: no Yarn) |
| S03 | Form | Choosing a product fills its unit (QA-FAB-001 → kg) | Pass |
| S04 | Form | Choosing a fabric sets material type to Fabric | **Fail** (D-033) |
| S05 | Form | A product with colour / size / dia SKUs lets you pick the SKU | **Fail** (D-032) |
| S06 | Data | Stock In 5 pcs saves; success message | Pass |
| S07 | Form | Current balance refreshes after saving | **Fail** (D-035) |
| S08–S09 | Data | Stock Out above balance: "Only 5 available", nothing saved; valid Stock Out saves | Pass |
| S10 | Data | Transfer to the same warehouse refused with a clear message | Pass |
| S11 | Form | To Warehouse doesn't offer the From warehouse | **Fail** (D-038) |
| S12 | Data | Transfer moves stock between warehouses | Pass |
| S13 | Form | Transfer has no Unit Cost box (the server ignores it) | **Fail** (D-038) |
| S14–S16 | Data | Replace with the same count says "No change"; Replace sets the count; a reason is required | Pass |
| S17 | API | Negative Stock In quantity refused | **Fail** (D-030) |
| S18 | API | Zero quantity refused | **Fail** (D-031: server error) |
| S19 | API | Negative "Reduce" refused | **Fail** (D-030) |
| S20 | API | Future-dated movement refused | **Fail** (D-037) |
| S21 | API | A unit other than the product's unit refused | **Fail** (D-034) |
| S22 | API | Receiving into a switched-off product refused | **Fail** (D-036) |
| S23 | API | Material type follows the product's kind | **Fail** (D-033) |
| S24 | Isolation | Another company's product / warehouse → 404 | Pass |
| S25 | Errors | Server failure shows an error and keeps the entry | Pass |
| S26 | Phone | 390 px: no sideways overflow | Pass |
| S27–S28 | Permissions | Viewer can't post (403) and isn't shown the form | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-030 | **High** (stock integrity) | Quantity (API) | Quantities must be above 0 | The API saved a "stock in" of **−5** (lowering stock with no balance check, as a receipt) and a "Reduce" of −3 that **added** 3. The page's box has `min`, but that is only a browser hint. | `quantity: Decimal` with no lower limit in `StockInRequest`, `StockOutRequest`, `TransferRequest`, `AdjustRequest` (`backend/app/schemas/inventory.py:71-118`); the services don't check either | S17, S19 | `Field(gt=0)` on every movement quantity (Replace may be 0) and a service-level check |
| D-031 | Medium | Stock Out (API) | Zero quantity refused with a message | Server error 500 | FIFO issue of 0 returns no rows; `issue()` then reads `txs[0]` (`backend/app/services/inventory.py:178`) | S18 | Fixed by the D-030 check |
| D-032 | Medium | Product / SKU | A product with colour, size or dia SKUs is moved by SKU | No SKU picker. QA-FAB-001's stock can only be moved as the bare product, so it lands with no SKU; the balance line adds up every SKU together | The form never sends `variant_id`, though the API accepts it (`page.tsx` product picker, `handleSubmit`) | S05 | Use the SKU picker the PO and GRN forms use (product or one of its SKUs) |
| D-033 | Medium | Material Type | Follows the product's kind | Defaults to "Raw Material" whatever the product (a fabric stays "Raw Material"); no "Yarn"; the API stores any value (a trim saved as "finished_good") | Fixed list and default in the page (`page.tsx:63-69,101`); the API stores `body.material_type` as sent | S04, S23, DD5 | Take the kind from the product on the server; drop the dropdown (or show it read-only) |
| D-034 | Medium | Unit | Movements in the product's own unit | 1 **pcs** of a fabric kept in **kg** was accepted; quantities in mixed units add up as if the same | Unit is a free choice and the server doesn't check it against the product | S21 | Server: refuse a unit other than the product's (no conversions exist); page: show the unit read-only |
| D-035 | Low | Current balance | Shows the new balance after saving | After receiving 5, still "Current balance: 0.0000", inviting a second entry | The balance query isn't refreshed after a save (`page.tsx` `current-balance-for-movement`) | S07, `02-after-stock-in.png` | Refresh it (and the Stock Balance / Transaction Log lists) after every save |
| D-036 | Low | Product | Only active products for new movements | Switched-off products are offered (marked "inactive") and the API takes stock into them | This page reuses the filter list, which now includes inactive products for reports (D-022 fix); the server doesn't check `is_active` | DD2, S22 | Active-only list here; server refuses receiving into a switched-off product (issuing old stock out stays allowed) |
| D-037 | Low | Date | No future dates | A movement dated 1 Jan 2030 was saved | No date check | S20 | Refuse dates after today (decision for you: allow a few days ahead?) |
| D-038 | Low | Transfer | Can't pick the same warehouse twice; no fields that do nothing | To Warehouse offers the From warehouse (refused only after Submit); a Unit Cost box is shown but the server keeps each batch's own cost | Same option list for both; Unit Cost shown for Transfer (`page.tsx:322`) | S11, S13 | Leave the From warehouse out of To; hide Unit Cost on Transfer |
| D-039 | Low | Permissions | Permission names match what is checked | Stock In / Out / Transfer / Adjust all need `inventory.create`. The Roles screen also offers `inventory.receive`, `inventory.issue`, `inventory.transfer`, `inventory.adjust`, which nothing checks, and `inventory.create` is missing from the seed list | `backend/app/api/v1/endpoints/inventory.py:48,74,101,134`; `backend/app/db/seed.py:31` | Code review | Check the specific permission per movement type and grant them to roles that have `inventory.create` (migration), or remove the unused ones |

**Notes:**
- Balances show 4 decimals with no unit ("0.0000"); cosmetic, not logged.
- Stock Out above balance gives "Only 5 available": correct and clear.

### 11.6 `/inventory/fabric-stock` (tested 14 Dec 2026)

**Elements:**
- **Material tabs:** Fabric, Yarn, Trims. **View tabs:** By SKU, By batch.
- **Search box**, **Warehouse dropdown**; in By batch also Colour, GSM and Count boxes.
- **Cards:** In stock, Reserved for lots, FIFO value, SKUs / Batches.
- **Tables:** by SKU (click opens its batches) and by batch (click opens the batch detail).
- **Batch detail window:** cost, quality, where it came from, where it went, every movement.
- **"Transfer / Adjust"** link to Stock Movement.

**Test data:** read-only page; Company A's existing stock: QA-FAB-001 (50 kg older stock at ₹120.50, less 10 issued; 20 kg of the 34dia SKU on GRN00001 at ₹118), QA-TRM-001, packing items. Company B's own fabric for isolation.

**Results:** 27 cases (23 page + 4 dropdown); 18 passed, 9 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| F01–F02 | Data | Fabric · By SKU: one row per SKU (2); cards add up the rows (60 kg, ₹7,180) | Pass |
| F03 | Data | Yarn (0) and Trims (1) tabs match the server | Pass |
| F04 | Coverage | Packing materials, also kept in batches, have a tab | **Fail** (D-043) |
| F05–F06 | Search | By SKU; "%" taken literally (By SKU searches in the browser) | Pass |
| F07 | Navigation | Clicking a SKU opens that SKU's batches only | **Fail** (D-042) |
| F08–F09 | Data | By batch lists both batches in FIFO order; the bought batch shows Bought, QA Vendor One, 160 GSM · 34" dia, 14 Dec 2026, 20 kg at ₹118 | Pass |
| F10 | Search | By batch number (FAB00002) | Pass |
| F11 | Search | "_" in the batch search taken literally | **Fail** (D-044) |
| DD1 | Dropdown | Warehouse: "All warehouses" plus the company's 7 | Pass |
| DD2–DD3 | Dropdown | Fabric Store filters; "All warehouses" restores | Pass |
| DD4 | Dropdown | No-match message | Pass |
| F12 | Filter | GSM 99999 → nothing | Pass |
| F13 | Errors | Letters typed in GSM: the server refuses (422) and the page says "No fabric in stock" | **Fail** (D-041) |
| F14 | Detail | Batch window: GRN00001, PO00001, supplier, every movement | Pass |
| F15 | Detail | The GRN in the batch window links to it | **Fail** (D-045) |
| F16 | Isolation | B's batches not listed for A; A opening B's batch → 404 | Pass |
| F17 | Errors | A failed load is reported | **Fail** (D-041) |
| F18 | Phone | 390 px: no sideways overflow | Pass |
| F19–F20 | Permissions | Viewer (no `inventory.value`): costs withheld; no ₹ on screen | **Fail** (D-040) |
| F21 | Permissions | Viewer: no "Transfer / Adjust" link | **Fail** (D-046) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-040 | **High** (cost data) | Values everywhere on the page | Users without `inventory.value` don't see costs, as on Stock Balance and the Transaction Log | qa-a-viewer sees FIFO value ₹7,180, ₹4,820, avg ₹120.50, batch cost ₹118 and the batch window's costs; the API sends them too | `/inventory/stock-by-sku`, `/inventory/batches` and `/inventory/batches/{id}` never check `inventory.value` (`backend/app/api/v1/endpoints/fabric.py:769-900`); the page always shows them | `viewer.png` | Blank the cost fields on the server without `inventory.value`; hide the FIFO value card and cost columns |
| D-041 | Medium | Table / batch window | A failed load says so | "No fabric in stock." when the load fails, and when the GSM box holds letters (server 422) | The page checks only "loading" and "no rows" (`frontend/src/app/(app)/inventory/fabric-stock/page.tsx:137`); the batch window has no error state either | `03-error.png`, F13 | Show the error with Try again; GSM box accepts numbers only |
| D-042 | Low | SKU row | Opens that SKU's batches | Clicking the 34dia SKU also lists the product's other batch (QA-FAB-001 older stock) | The click passes only `product_id` (`page.tsx:148`); `/inventory/batches` has no SKU filter | `02-sku-batches.png` | Pass the SKU (`variant_id`) and filter by it |
| D-043 | Low | Material tabs | Every batch-tracked kind can be seen by batch | No Packing tab, though packing is kept in batches (1 packing SKU in stock in Company A); its batches can't be seen anywhere | Tabs fixed to fabric, yarn, trim (`page.tsx:98`) | F04 | Add a Packing tab (and rename the page "Material Stock"?) |
| D-044 | Low | Batch search, Colour, Count | Typed text taken literally | "_" matches every batch (same as D-006) | Raw `ILIKE '%…%'` with the user's text (`fabric.py` `list_batches`) | F11 | Use the shared `like_contains` helper |
| D-045 | Low | Batch window | References link to their documents | GRN, material issue, fabric production numbers are plain text; GRN and PO in "Where it came from" aren't links | Not built | F15 | Link them (the Transaction Log's reference links can be reused) |
| D-046 | Low | "Transfer / Adjust" | Shown only to users who can move stock | Shown to the viewer, leading to a page they can't use | Not wrapped in a permission check (`page.tsx:91`) | `viewer.png` | Show it only with `inventory.create` |

**Notes:**
- The SKU view's search and FIFO value cards are correct for Company A's data.
- Batch search sends a request on every key press; cosmetic, not logged.

### 11.7 `/inventory/dyeing` (tested 14 Dec 2026)

**Elements:**
- **List:** No. / Date / Dyer, Grey fabric sent, Received in colours, Gain / loss, Cost.
- **Record Dyeing** window: Fabric, From warehouse, Grey fabric to dye (general stock or a SKU, with kg), Kg sent, Received back (Colour + kg rows, add new colour), Dyer, Date, Dyeing rate / kg, Notes.

**Test data (Company A):**
- **DY00001:** 5 kg of QA-FAB-001 general stock dyed into 3 kg of a new colour, "QA Dye 27581", and 1.9 kg Black, at ₹50/kg.
- **DY00002:** 2 kg of the 34dia SKU dyed into 2 kg Black, by API.
- **Two bad records, removed by SQL afterwards (local QA data only):** DY00003, dated 2030, and DY00004, 0.5 kg in and 500 kg out. The app has no way to undo either (D-048).

**Results:** 26 cases (18 page + 8 dropdown); 19 passed, 7 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| Y01 | UI | Empty list says "No dyeing recorded yet" | Pass |
| DD1 | Dropdown | Fabric: only fabrics, with SKU; search by SKU | Pass |
| DD2 | Dropdown | Grey fabric disabled until fabric and warehouse are chosen | Pass |
| DD3 | Dropdown | A warehouse without this fabric: "None of this fabric in that warehouse" | Pass |
| DD4 | Dropdown | Grey fabric: General stock 40 kg and the 34dia SKU 20 kg | Pass |
| DD5 | Dropdown | Colour: the company's 11 colours | Pass |
| DD6 | Dropdown | Dyer offers dyers / job workers | **Fail** (D-052) |
| DD7 | Dropdown | Add a new colour from the dropdown | Pass |
| DD8 | Dropdown | A colour already on the form isn't offered again | Pass |
| Y02 | Form | More kg than in stock is flagged ("Only 40 kg in stock") | Pass |
| Y03 | Form | "Received 4.9 kg from 5 kg sent — loss of 0.1 kg"; charge ₹245 | Pass |
| Y04 | Data | Saved and listed (DY00001) | Pass |
| Y05 | Data | The 5 kg came out of general stock only; the 34dia SKU untouched | Pass |
| Y06 | Data | Colour cost = (grey ₹602.50 + ₹245) ÷ 4.9 kg = ₹172.96 | Pass |
| Y07 | Data | New SKUs: fabric + colour (QA-Fabric-30s-SJ-R2-Black) | Pass |
| Y08 | UI | Date as "14 Dec 2026" | **Fail** (D-053: "14/12/2026") |
| Y09 | Data | Dyeing the 34dia SKU gives "…-34dia-Black" | Pass |
| Y10 | API | 0 kg sent refused | Pass |
| Y11 | API | Future date refused | **Fail** (D-051) |
| Y12 | API | 0.5 kg sent, 500 kg received refused or flagged | **Fail** (D-049) |
| Y13 | Actions | A dyeing can be opened, corrected or cancelled | **Fail** (D-048) |
| Y14 | Isolation | B can't use A's colour; can't list or open A's dyeing (404) | Pass |
| Y15 | Errors | A failed load is reported | **Fail** (D-050) |
| Y16 | Phone | 390 px: no sideways overflow | Pass |
| Y17 | Permissions | Viewer: no Record Dyeing button | Pass |
| Y18 | Permissions | Viewer: costs withheld | **Fail** (D-047) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-047 | **High** (cost data) | Cost column | Users without `inventory.value` don't see costs | qa-a-viewer sees grey cost, dyeing charge and cost per kg (₹118, ₹59…); the API sends them | `GET /inventory/dyeings` never checks `inventory.value` (`backend/app/api/v1/endpoints/dyeing.py` `_out`); same gap as D-040 | `viewer.png` | Blank costs on the server without `inventory.value`; hide the Cost column |
| D-048 | Medium | Recorded dyeing | A wrong dyeing can be opened and corrected or cancelled (stock and costs put back) | Rows have no actions; there is no edit or cancel endpoint. The two bad test records had to be removed by SQL | Not built (`dyeing.py` has list, sources, create, get only) | Y13 | Add a detail view and Cancel (reverse its stock rows) while the coloured stock is unused |
| D-049 | Medium | Received back | An impossible weight gain is stopped or confirmed | 0.5 kg sent → 500 kg received was saved: 499.5 kg of fabric appeared at ₹0.12/kg | No check of received against sent (`backend/app/services/dyeing.py` `create`) | Y12 | Refuse (or ask to confirm) a gain over a set % — decision for you, e.g. 10% |
| D-050 | Medium | List | A failed load says so | "No dyeing recorded yet." | Only `isLoading` and "no rows" are checked (`frontend/src/app/(app)/inventory/dyeing/page.tsx:57-63`) | Y15 | Error message with Try again |
| D-051 | Low | Date | No future dates | Dated 1 Jan 2030 and saved | No date check | Y11 | Refuse dates after today (same decision as D-037) |
| D-052 | Low | Dyer | Lists dyers / job workers | Every vendor, including suppliers ("QA Vendor One (supplier)") | Uses the all-vendor list (`page.tsx:117`) | DD6 | Show job workers first (or only), with an option to see all |
| D-053 | Low | List | Dates as elsewhere; findable history | "14/12/2026"; only the latest 300 shown, with no search or filter | `toLocaleDateString` (`page.tsx:83`); `.limit(300)` (`dyeing.py`) | Y08 | Use `fmtDate`; add fabric / colour / date filters and paging |

**Notes:**
- The costing, the SKU naming and the stock movements are correct (Y05–Y07, Y09).
- The new colour SKUs show up in Fabric Stock.

### 11.8 `/inventory/fabric-reports` (tested 15 Dec 2026)

**Elements:**
- **Side list:** 9 reports.
  - Yarn: Purchase & Consumption, FIFO Valuation.
  - Fabric: Production Batches, Purchase History, FIFO Valuation, Wastage & Rejection, Cost per Kg, Stock Ageing, Consumption by Garment Lot.
- **Date range:** 6 preset buttons plus From and To date boxes. The 3 "as of today" reports have no range.
- **Export:** Excel and PDF buttons.
- **Output:** total cards and one table.
- **Dropdowns:** none on this page. The presets are buttons, and the dates are plain browser date boxes, not the app's date picker.

**Test data:**
- **Company A (QA):** 8 fabric batches (59.9 kg, ₹7,248), 1 fabric GRN, and the dyeing batches from page 7. It has no yarn and no fabric productions.
- **Yarn and fabric-production reports:** run read-only on the local copy of PERFECT APPAREL. That copy has 13 yarn batches, 3 draft fabric productions and 12 fabric issues to lots. Nothing was changed.
- **Harness:** `qa-evidence/harness/fabric-reports.mjs`. Evidence is in `qa-evidence/fabric-reports/`.

**Results:** 38 cases; 26 passed, 12 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| R01 | API | The list has 9 reports; each runs (owner) | Pass |
| R02 | Data | Each report's totals equal the sum of its rows (6 reports with totals) | Pass |
| R03 | Data | Company A: Fabric FIFO Valuation equals the Fabric Stock page (59.9 kg, ₹7,248) | Pass |
| R04 | Data | Ageing value equals the valuation; the buckets add up to each row's total | Pass |
| R05 | Data | PERFECT APPAREL (local copy): valuation equals stock on hand | **Fail** (D-055) |
| R06 | Data | Yarn Purchase & Consumption reconciles: bought − used = in stock | **Fail** (D-056) |
| R07 | Data | Cost per Kg: every batch counted as made, bought or other; no 0 kg rows with a price | **Fail** (D-057) |
| R08 | Data | Consumption by Lot: returns taken off the value | **Fail** (D-058) |
| R09 | Data | Fabric Production / Wastage show only real production | **Fail** (D-061) |
| R10 | Export | All 18 exports (9 × Excel, PDF) are real files | Pass |
| R11 | Export | The file name matches what was exported | **Fail** (D-060: an as-of valuation is named "…_20261116-20261215") |
| R12 | API | An unknown report gives 404 "No such report" | Pass |
| R13 | API | From after To gives 400 "The start date is after the end date." | Pass |
| R14 | API | A bad date gives 422 | Pass |
| R15 | API | A very wide range (1900–2100) runs | Pass |
| R16 | API | Not logged in is refused | Pass (403, as on every page) |
| R17 | Dates | "As of" date and ages follow India time | **Fail** (D-060: as-of date uses server UTC) |
| R18 | Isolation | Company B sees none of A's batches. B's own "FAB00001" is "B fabric". | Pass |
| R19 | Permissions | Viewer (no `inventory.value`): costs withheld on screen, in the API and in exports | **Fail** (D-054) |
| R20 | UI | 9 reports in the side list; Fabric FIFO Valuation opens by default with "as of today" | Pass |
| R21 | UI | Screen rows equal API rows (valuation 8 / 8, 90-day purchases 1 / 1) | Pass |
| R22 | UI | Every report opens without an error | Pass |
| R23 | UI | "Last 7 days" sends 9–15 Dec; "Last 90 days" matches the API | Pass |
| R24 | UI | From after To (typed) shows "The start date is after the end date." | Pass |
| R25 | UI | To date can't be in the future | **Fail** (D-060) |
| R26 | UI | Excel and PDF download with a proper file name | Pass |
| R27 | UI | An unknown `?r=` says so | **Fail** (D-059: blank) |
| R28 | Errors | The report list failing is reported, with Try again | **Fail** (D-059: blank) |
| R29 | Errors | A report failing is reported | Pass |
| R30 | Errors | …with Try again | **Fail** (D-059) |
| R31 | Phone | 390 px: no sideways scroll on the page; the table scrolls inside its box | Pass |
| R32 | UI | Numbers right-aligned; dates as "15 Dec 2026"; "—" for blanks | Pass |
| R33 | UI | The chosen range survives a reload | Fail (minor, in D-060) |
| R34 | API | An unknown export format is refused | Fail (minor, in D-061: returns JSON) |
| R35–R38 | Console | Only the errors the harness caused on purpose (400 from From after To, 500 from blocked calls) | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-054 | **High** (cost data) | Every report and both exports | Without `inventory.value`, a user sees no costs or values (as fixed in D-040 and D-047) | qa-a-viewer sees "FIFO value ₹7,248.00", the per-unit cost and the value of every batch. The API sends them, and the Excel export downloads with all costs. | `run_fabric_report` checks only `inventory.view` (`backend/app/api/v1/endpoints/fabric.py:964-988`) | R19, `viewer/01-viewer-valuation.png` | Without `inventory.value`, drop the money columns and totals on the server, for screen, Excel and PDF alike |
| D-055 | Medium (wrong totals) | Yarn and Fabric FIFO Valuation, Ageing, Yarn "Stock value" | Every batch with stock is valued | On the PERFECT APPAREL local copy, batches YRN-26-0001 (50 kg yarn, ₹10,000) and FAB-26-0004 (500 kg fabric) are left out. Valuation shows 1,641.5 kg of yarn against 1,691.5 kg on hand, and 1,436.25 kg of fabric against 1,936.25 kg. Kishore_Yarn shows "In stock 50" at ₹0. | `_valuation` takes the item from the batch (`l.product_id`), not from the stock rows (`backend/app/services/fabric_reports.py:63-95`). Older batches made in the yarn / fabric batch form have no item linked (`inventory_lots.product_id` is NULL). The Fabric Stock page's `_BATCH_SQL` (`fabric.py:705-725`) has the same gap. | R05 | Take the item and SKU from the stock rows (`t.product_id`, `t.variant_id`) in both places. Optionally, with your approval, link those 2 batches to their items. Production has not been checked. |
| D-056 | Medium | Yarn Purchase & Consumption | Bought − used equals stock, and the period can be read on its own | It counts only GRN / yarn-batch receipts and fabric-production use. Opening and manual stock, issues to garment lots, deliveries and adjustments are missing. Example: 30s RL bought 601, used 0, in stock 750. "In stock now" is today's stock even for a past period. | The SQL counts only `reference_type` `purchase_entry`, `lot` and `fabric_production` (`fabric_reports.py:113-129`). `closing_qty` covers all dates. | R06 | Columns: Opening (at From), Bought, Other in, Used in fabric, Issued to lots, Other out, Closing (at To), with value at FIFO |
| D-057 | Medium | Fabric Cost per Kg | Each SKU's batches are split into made, bought and other, with a true quantity and range | Dyed, opening and manual batches count in Quantity but in neither Made nor Bought. QA-Fabric-30s-SJ-R2-34dia-Black shows 3.5 kg with 0 made and 0 bought. Batches created by a split or a transfer count as 0 kg but still set Lowest / Highest (30s-VL-SJ-Renamed-34dia-Black: 0 kg, Lowest ₹243.55). | Counts only `source_type` `production` / `purchase`. Quantity counts only `stock_in` / `adjustment` rows, while min/max cover every batch (`fabric_reports.py:220-242`). | R07 | Add "Dyed" and "Other" batch counts. Count `batch_split` / `transfer_in` receipts, or leave 0 kg batches out of min/max. |
| D-058 | Medium | Fabric Consumption by Garment Lot | Value is what the lot actually used | Returns are shown but not deducted. MIS00006: 80 kg issued, 15 kg returned, Value ₹9,600 (should be ₹7,800). The totals (1,113.25 kg, ₹2,18,445.62) overstate use. | `total_cost` and `issued_qty` are taken from the issue line; `returned_qty` is only displayed (`fabric_reports.py:271-295`) | R08 | Add "Net used" and "Net value", and total on those |
| D-059 | Medium | Page states | A failed load or a bad link says what happened | The report list failing leaves a blank page with only the date bar. An unknown `?r=` shows a blank panel. A failed report has a message but no Try again. | Only `list.data` is used and `list.isError` is never checked. With no `meta`, nothing renders (`frontend/src/app/(app)/inventory/fabric-reports/page.tsx:32-34, 78-88`). | R27, R28, R30; `05-list-error.png`, `04-bogus-report.png` | "Couldn't load the reports" with Try again; "Report not found", falling back to the first report; Try again on a failed report |
| D-060 | Low | Dates and file names | India-time dates; file names that match the content | "As of" uses the server's UTC date (`date.today()`), so between midnight and 5:30 am it shows yesterday, while ages use India time. As-of exports are named with a 30-day range. The To box accepts future dates. The range is lost on reload. The boxes are plain browser date inputs, not the app's date picker. | `fabric.py:978-979` and `retail_reports.default_range` use `date.today()`. The filename always uses `start-end`. `DateRangeBar` sets no `max` and keeps the range in state only. | R11, R17, R25, R33 | Use `business_today()`; name as-of files "…_as_of_20261215"; cap To at today; keep the range in the URL |
| D-061 | Low | Production and Wastage reports; export format | Only real work is listed; bad input is refused | All 3 draft productions are listed with blank figures, and Wastage lists their 9 "pending" steps. `format=csv` silently returns JSON. | Filters exclude only `cancelled` / `skipped` (`fabric_reports.py:149-150, 200-201`). `format` is not checked (`fabric.py:966`). | R09, R34 | Leave out drafts and pending steps (or add a Status filter); refuse unknown formats with 422 |

**Notes:**
- **What is right:** company isolation, the totals arithmetic, Company A's valuation matching Fabric Stock, ageing, all 18 exports, the date-range checks and the phone layout.
- **Not defects:**
  - The reports have no item, warehouse or SKU filter. That is a possible improvement.
  - Not logged in returns 403 rather than 401. Every page does this.

### 11.9 `/inventory/lots` Material Lots (tested 15 Dec 2026)

**Elements:**
- **Search box** (filters the rows already loaded).
- **Type tabs:** All, Yarn, Fabric, Trims. The Trims tab adds trim-type chips.
- **Table:** Lot #, Type, Specification, Product, Colour, Qty, Rate, Invoice. Clicking a row opens the lot.
- **Prev / Next pager.**
- **Dropdowns:** none on this page.

**Test data:** Company A's 72 lots: 8 fabric, 56 trim, 2 packing, 6 finished goods and no yarn. Read-only; nothing was changed.
- **Harness:** `qa-evidence/harness/material-lots.mjs`. Evidence is in `qa-evidence/material-lots/`.
- **Viewer case:** a local token with `materials.view` but no `inventory.value` was used for it.

**Results:** 36 cases; 21 passed, 15 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| L01 | API | The list pages through all 72 lots | Pass |
| L02 | Data | Each lot's Qty equals its stock in the ledger (in − out) | **Fail** (D-062) |
| L03 | API | page=0, page=-1, page_size=0 refused cleanly | **Fail** (D-067: 500) |
| L04 | API | page_size=100000 is capped | **Fail** (D-067: returns everything) |
| L05 | API | Unknown type gives an empty list; page=abc gives 422 | Pass |
| L06 | Isolation | B's list has none of A's lots; B opening A's lot → 404 | Pass |
| L07 | Permissions | `materials.view` without `inventory.value`: no rates | **Fail** (D-065) |
| L08 | Permissions | Viewer without `materials.view`: no menu link | Pass |
| L09 | Permissions | …and a direct visit says "no access" | **Fail** (D-066: says "No material lots found — add…") |
| L10 | UI | Header count = API total (72) | Pass |
| L11 | UI | One pager; all 50 rows of a page visible | **Fail** (D-064: 20 shown, plus a second pager) |
| L12 | UI | Fabric / Trims / Yarn tab counts = API (8 / 56 / 0) | Pass |
| L13 | UI | Trim-type chips match the API | Pass |
| L14 | UI | Every kind of lot has a tab | **Fail** (D-068: 2 packing and 6 finished-goods lots only under All) |
| L15 | UI | Type label readable | **Fail** (D-068: "Finished_good") |
| L16 | Data | FAB00005 shows 0.5 kg (2 in, 1.5 out) | **Fail** (D-062: 3.5 kg) |
| L17 | Search | A lot on page 1 by number | Pass |
| L18 | Search | A lot on page 2 by number | **Fail** (D-063: not found; header still "72 records") |
| L19 | Search | By product name | **Fail** (D-063) |
| L20 | Search | No match says so | Pass (but see D-069 on the wording) |
| L21 | UI | Page 2 shows lots 51–72 | **Fail** (D-064: 20 of 22, inner pager again) |
| L22 | UI | Lots of different SKUs can be told apart | **Fail** (D-069: FAB00006–8 all "QA Fabric 30s SJ R2", no SKU) |
| L23 | UI | Qty has its unit | **Fail** (D-069: trims "1", finished goods "30") |
| L24 | UI | Sort by Lot # | Pass (sorts only the loaded page; see D-064) |
| L25 | UI | Row opens `/inventory/lots/{id}` | Pass |
| L26 | Errors | A failed load says so, with Try again | **Fail** (D-066) |
| L27 | UI | The "add" the empty text mentions exists on the page | **Fail** (D-069) |
| L28 | Phone | 390 px: no page-level sideways scroll | Pass |
| L29–L36 | Console | No console errors besides the forced 500; isolation and paging repeat checks | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-062 | **High** (wrong stock) | Qty column | The stock the lot has now | Ins and outs are added together. FAB00005 shows 3.5 kg; it has 0.5. FAB00002 shows 22; it has 18. TRM00053 shows 11; it has 1. PKG-00001 shows 400; it is used up (0). Yarn lots show bags × kg per bag, which is what was received, never what is left. | `SUM(quantity)` without `direction` (`backend/app/api/v1/endpoints/materials.py:108-113`). The yarn branch uses `bags * kg_per_bag` (`frontend/src/app/(app)/inventory/lots/page.tsx`, Qty column). | L02, L16 | `SUM(quantity * direction)` per lot; show "Received" and "In stock" for every type, yarn included |
| D-063 | Medium | Search | Finds any lot by number, item, SKU, colour, invoice or supplier | It searches only the 50 lots loaded, and only number and specification fields. A lot on page 2 or a search by item name finds nothing, while the header still says "72 records". | Client-side filter over `data` (`page.tsx:113-122`); the API has no `q` | L18, L19 | Search on the server (`q`, with `like_contains`), reset to page 1, and count the matches |
| D-064 | Medium | Paging and sort | One pager over all lots, "Showing 1–50 of 72"; sort covers every lot | The server sends 50, then the table pages them again by 20. Lots 21–50 sit behind an inner pager under an outer Prev / "Page 1" / Next with no total. Sorting Lot # reorders only the 50 loaded. | `DataTable` keeps its default `pageSize = 20` inside the server page (`components/shared/data-table.tsx:34`) | L11, L21, L24 | One server pager (as on the Transaction Log), with server sort, newest first by default |
| D-065 | Medium (cost data) | Rate column | Rates only with `inventory.value`, as on every other stock page | The list and the lot API send `unit_cost` to anyone with `materials.view`. The "Testing" role in PERFECT APPAREL (local copy) has that without `inventory.value`. Zero rates show as "₹0.00" because the value arrives as the string "0.0000". | `list_lots` and `get_lot` never check `inventory.value` (`materials.py:89-163`) | L07 | Blank `unit_cost` without `inventory.value` and hide the Rate column; show "—" for no rate |
| D-066 | Medium | Page states | A failed load, or no access, says so | Both show "0 records" and "No material lots found — add yarn, fabric, or trims to begin" | Only `isLoading` is used; errors are ignored (`page.tsx:92-101`) | L09, L26; `04-load-error.png`, `viewer/01-viewer.png` | Error box with Try again; "You don't have access to material lots" on 403 |
| D-067 | Low | API paging | Bad paging values are refused; page size is capped | page=0, -1 or page_size=0 gives a 500; page_size=100000 returns every lot | `page` / `page_size` are plain ints (`materials.py:94-95`); a negative offset reaches the database | L03, L04 | `Query(ge=1)` and `page_size le=200` |
| D-068 | Low | Type tabs and labels | Every kind of lot can be filtered, with plain names | The 2 packing and 6 finished-goods lots have no tab. Finished goods show as "Finished_good". The subtitle says "Yarn, fabric, and trim stock". | `TYPE_FILTERS` lists 3 types; `TypeDot` only capitalises the raw value (`page.tsx:15-33, 56-61`) | L14, L15 | Add Packing and Finished goods tabs, with labels from one map, and reword the subtitle |
| D-069 | Low | Columns and empty text | A lot is identifiable, and empty text points somewhere real | No SKU: three 34dia-Black lots all read "QA Fabric 30s SJ R2". There is no warehouse, received date or supplier. Trims and finished goods show no unit. The empty text says "add yarn, fabric, or trims to begin", but the page has no add button (that is in Create, or a GRN). | Columns built from lot fields only; the unit only for trims and fabric (`page.tsx:124-180`) | L22, L23, L27 | Add SKU, Warehouse, Received and Supplier columns, and the item's unit. Use empty text like "No lots yet. Lots are created when stock is received (GRN, Stock In or Create)." |

**Notes:**
- Isolation, the tab counts, the trim chips, opening a lot and the phone layout are right.
- The lot detail page (`/inventory/lots/[id]`) is the next tracker row and was not tested here.

### 11.10 `/inventory/lots/[id]` lot detail (tested 15 Dec 2026)

**Elements:**
- **Header:** "back to lots", the lot number, type badge and linked item.
- **Linked fabric card** (fabric lots only, `materials.update`): one dropdown.
- **Specification card:** yarn, fabric or trim only. It shows spec fields, composition, variants and rate.
- **Purchase Details** (only when there is an invoice) and **Notes**.

**Test data:** Company A's lots.
- FAB00002 is from a GRN, FAB00005 from dyeing, FG-00001 from production and PKG-00001 from manual stock.
- **Two stock-less fabric lots were created** for the link dropdown: QA-LINK-40117 and QA-LINK-87551 (local QA Co A; lots can't be deleted).
- **Harness:** `qa-evidence/harness/lot-detail.mjs`. Evidence is in `qa-evidence/lot-detail/`.

**Results:** 30 cases; 16 passed, 14 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| T01 | UI | GRN lot FAB00002: number, type, linked item | Pass |
| T02 | UI | Shows received quantity and stock now | **Fail** (D-070) |
| T03 | UI | Shows supplier, warehouse and a link to its GRN | **Fail** (D-070) |
| T04 | UI | Shows the lot's movements | **Fail** (D-070) |
| T05 | UI | A dyed lot shows where it came from | Pass only through the Notes text ("Dyeing DY00002…"); no link (D-070) |
| T06 | UI | Finished-goods (FG-00001) and packing (PKG-00001) lots show more than their number | **Fail** (D-070: number, item and notes only) |
| T07 | UI | Fabric rate labelled in its unit (kg) | **Fail** (D-074: "Rate / Meter") |
| T08 | UI | Invoice date as "10 Dec 2026" | **Fail** (D-074: "2026-12-10") |
| T09 | UI | Type label readable | **Fail** (D-074: "Finished_good") |
| DD1 | Dropdown | Lot with stock: only its own item, no "Not linked" | Pass |
| DD2 | Dropdown | Lot without stock: "— Not linked —" plus every company fabric | Pass |
| DD3 | Dropdown | Options show the item code / SKU | **Fail** (D-073) |
| DD4 | Dropdown | Search by code (QA-FAB-001) | **Fail** (D-073: no match) |
| DD5 | Dropdown | Choosing an item links it, and the header updates | Pass |
| DD6 | Dropdown | Saving is confirmed | **Fail** (D-073: no message) |
| DD7 | Dropdown | Clearing unlinks | Pass via the "— Not linked —" option; there is no clear (×) button (D-073) |
| DD8 | Dropdown | None of Company B's fabrics offered | Pass |
| DD9 | Dropdown | Yarn, trim and packing lots can be linked too | **Fail** (D-072: card only on fabric lots) |
| T10 | API | B changing A's lot → 404 | Pass |
| T11 | API | A linking to B's item is refused | Pass (404 "Product not found" from the tenant check) |
| T12 | API | Linking a fabric lot to a trim is refused | Pass (422 "Choose a fabric product for this lot.") |
| T13 | API | Unlinking a lot that has stock is refused | Pass (422 LOT_HAS_STOCK) |
| T14 | Errors | Unknown id → "Lot not found" | Pass |
| T15 | Errors | A server error isn't reported as "not found" | **Fail** (D-071) |
| T16 | Permissions | Without `materials.view`, told "no access" | **Fail** (D-071: "Lot not found") |
| T17 | Permissions | `materials.view` without `inventory.value`: no rate | Pass (fixed in D-065) |
| T18 | UI | "Back to lots" on a direct visit goes to the list | **Fail** (D-074: goes to a blank page) |
| T19 | Phone | 390 px: no sideways scroll | Pass |
| T20 | Console | No unexpected console errors | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Evidence | Recommended fix |
|---|---|---|---|---|---|---|---|
| D-070 | Medium | Page content | A lot page answers: how much came in, how much is left, where it is, who supplied it, where it came from, and what happened to it | It shows the spec and rate only. FAB00002 (from a GRN) shows no supplier, warehouse, quantity or GRN. FAB00005 names its dyeing only inside the notes. FG-00001 and PKG-00001 show only number, item and notes. | The page renders only the `LotOut` spec fields, and the spec card exists only for yarn, fabric and trim (`frontend/src/app/(app)/inventory/lots/[id]/page.tsx:188-404`). The movement history with document links already exists in `GET /inventory/batches/{id}` (Fabric Stock's batch window) but isn't used here. | T02–T06; `01-grn-lot.png`, `03-FG-00001.png` | Add a summary card: Received, In stock, Warehouse, Received date, Supplier, and Source with a link (GRN / dyeing / production / fabric production). Add a Movements table from `/inventory/batches/{id}`, with costs hidden without `inventory.value`. |
| D-071 | Medium | Error states | A server error or no access says so | Both show "Lot not found." with no Try again | Any query error is shown as not found (`page.tsx:168-178`) | T15, T16; `06-server-error.png`, `viewer/01-viewer.png` | 404: "Lot not found"; 403: "You don't have access to material lots"; anything else: the error with Try again |
| D-072 | Medium | Item link | Any lot without an item can be linked, so its stock is valued and offered under the right item | Only fabric lots get the link card. Yarn, trim and packing lots can't be linked in the app, although the API allows it. In the PERFECT APPAREL local copy, yarn lot YRN-26-0001 is unlinked. | `{lot.material_type === "fabric" && <LinkedFabricCard/>}` (`page.tsx:209-211`), and the card loads fabric products only | DD9 | One "Linked item" card for every lot type, listing products of the lot's type |
| D-073 | Low | Link dropdown | As on other pages: options show code / SKU; search by code; a clear (×); a saved message | Name only; searching "QA-FAB-001" finds nothing; unlinking is a "— Not linked —" option; no confirmation | Options are built with `label: f.name` and no `meta`; not `clearable` (`page.tsx:135-140`) | DD3, DD4, DD6, DD7 | `meta: code`, `clearable`, and a short "Linked to X" / "Unlinked" message |
| D-074 | Low | Labels and navigation | Units and dates as elsewhere; Back always reaches the list | "Rate / Meter (₹)" on fabric kept in kg; invoice date "2026-12-10"; "Finished_good"; "back to lots" (lower case) uses browser history, so a direct visit or a new tab goes to `about:blank` | Hard-coded labels; raw `invoice_date`; `router.back()` (`page.tsx:184-190, 331, 384`) | T07–T09, T18 | Label the rate per the item's unit; use `fmtDate`; share the type labels from the list page; link "Back to lots" to `/inventory/lots` |

**Notes:**
- **Correct:** isolation, the link rules (type check, and no relinking once stock exists), and costs hidden without `inventory.value`.
- **Test data left behind:** the two QA-LINK lots stay in QA Co A, unlinked.

### 11.11 `/production` Production hub (tested 15 Dec 2026)

**Elements:** a workflow strip, nav cards and the header. **Dropdowns:** none.

**Results:** 9 cases; 6 passed, 3 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| H01 | UI | Loads with title | Pass |
| H02 | UI | A card for every page in the Production menu (7) | **Fail** (D-075: 4; Dashboard, Size Charts, Yarn to Fabric missing) |
| H03 | UI | Workflow strip shows the real flow and opens each step | **Fail** (D-076: "Yarn → Knitting → Production → QC → Dispatch", plain text) |
| H04 | UI | Card descriptions match the pages | **Fail** (D-076: MIS "Issue raw materials…" and Output "Record finished goods…" are lists; issuing and recording happen on the lot page) |
| H05 | UI | Every card opens a working page | Pass |
| H06 | Phone | No sideways scroll | Pass |
| H07 | Console | No console errors | Pass |
| H08 | Permissions | Viewer with `production.view` can open it | Pass |
| H09 | UI | Eyebrow "Module" | Pass (same as the Inventory hub) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-075 | Medium | Nav cards | Every Production page reachable from its hub | Dashboard, Size Charts and Yarn to Fabric have no card | `CARDS` hard-codes 4 pages (`frontend/src/app/(app)/production/page.tsx:9-38`) | Cards for all 7, grouped as the work flows |
| D-076 | Low | Workflow strip and text | The strip shows the app's real steps and links them; descriptions say what each page does | Strip lists steps that aren't pages ("Knitting", "QC", "Dispatch") as plain text. Two descriptions promise actions their pages don't have. The strip's `.map` returns keyless fragments (React key warning in development). | Hard-coded decoration (`page.tsx:40-46, 64-77`) | Strip: Style → Yarn to fabric → Production lot → Material issue → Output, each a link; accurate descriptions; keyed `Fragment` |

### 11.12 `/production/styles` Style Master list (tested 15 Dec 2026)

**Elements:**
- **Buttons:** New Style, and an edit pencil per row.
- **Search box**, filtered on the page.
- **Table:** Style, Garment Type, Product Category, Season, Final Output, Version, Status. Clicking a row opens the style.
- **Dropdowns:** none on the list.

**Test data:**
- Company A's 2 QA styles. The local PERFECT APPAREL copy has 27 styles, 9 of them with no finished item linked.
- **Harness:** `qa-evidence/harness/styles-list.mjs`.

**Results:** 21 cases; 16 passed, 5 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| S01–S04 | UI | Count and rows match the API; newest first | Pass |
| S05 | UI | Each style shows the finished item it makes | **Fail** (D-079) |
| S06–S09 | Search | By name and by code; "_" literal; no match says so | Pass |
| S10 | UI | Active / inactive filter | **Fail** (D-079) |
| S11–S13 | UI | Row opens the style; pencil opens edit; New Style opens the form | Pass |
| S14 | Errors | A failed load says so, with Try again | **Fail** (D-078: "0 records" and "No styles yet — create your first…") |
| S15–S16 | UI | Phone layout; no console errors | Pass |
| S17–S18 | Isolation | B's list has none of A's styles; B opening A's style → 404 | Pass |
| S19 | Permissions | Viewer (no `production.create`): no New Style button | **Fail** (D-077) |
| S20 | Permissions | Viewer (no `production.edit`): no edit pencils | **Fail** (D-077) |
| S21 | Permissions | Clicking New Style without access says why | Fail (D-077: silently sent to the Dashboard) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-077 | Medium | New Style, edit pencil | Shown only to users who may use them | The viewer sees both. Clicking New Style drops them on the Dashboard with no message. | No permission check on either (`frontend/src/app/(app)/production/styles/page.tsx:79-91, 103-110`); the route guard redirects | `<Can perm="production.create">` around New Style; the pencil column only with `production.edit` |
| D-078 | Medium | List states | A failed load says so | "0 records" and "No styles yet — create your first Style Master to begin." | `isError` not used | `DataTable` `error` + `onRetry` |
| D-079 | Low | Columns and filter | Styles with no finished item stand out (their lots can't put stock under the style's SKUs); inactive styles can be hidden | No item column, and no status filter. The 9 unlinked styles in PERFECT APPAREL (local copy) look like the rest. | `GET /production/styles` sends only `product_id`; the page shows no product | API sends `product_name` / `product_code`; "Finished item" column with an amber "Not linked"; a count of unlinked active styles; Active / Inactive / All tabs (Active by default); search also matches the item |

### 11.13 `/production/styles/new` New Style form (tested 15 Dec 2026)

**Elements:**
- **Sections:** Basic Information; Sizes, Colours & SKU; Pictures; Yarn (only when fabric is made from yarn); Fabric; Production Workflow (processes, sub-processes, trims per process); Trims without a process; Packing; Additional Costs & Agent Commission.
- **27 dropdowns:**
  - Basic: Product Category, Brand (add new), Link to Product.
  - Sizes: Load from Size Chart.
  - Style parts: part (add new) and colour (add new).
  - Yarn: yarn, batch, the fabric it composes, colour.
  - Fabric: fabric, part, colour, source, lot, unit.
  - Process: process (add new), part.
  - Trim: type, trim (add new), process, part, colour, lot.
  - Packing: material, and a material per size.
  - Agent.
- **Buttons:** Save Style and Cancel (sticky bar); add and remove a row in every section; process ↑ / ↓; the ƒ pack-ratio calculator; Add size(s); Add colour.

**Test data:**
- QA Co A. For the test, one yarn, one agent and one size chart were added to it.
- **Harness:** `qa-evidence/harness/style-form.mjs` (the form in the browser) and `style-form-api.mjs` (the save rules, through the API).

**Results:** 66 cases; 56 passed, 10 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| F01–F05 | Dropdown | Product Category: 4 choices and "none"; search; pick; clear | Pass |
| F06–F07 | Dropdown | Brand: this company's brands only; add new picks it | Pass |
| F08–F11 | Dropdown | Link to Product: finished goods only; search by SKU; pick; clear | Pass |
| F12–F13 | Dropdown | Size chart: lists the charts; picking one adds its sizes | Pass |
| F14–F17 | Dropdown | Style part: lists, add new; part colour: lists, pick | Pass |
| F18–F23 | Dropdown | Fabric: lists fabrics, search by SKU, pick; unit (Kg / Gram / Metre); source (3); lot shown for purchased fabric | Pass |
| F24–F27 | Dropdown | Yarn: lists yarns, search by SKU, pick; "composes which fabric" lists the fabrics added above | Pass |
| F28–F30 | Dropdown | Process: garment processes (12 of 12); pick fills its defaults; part list | Pass |
| F31–F34 | Dropdown | Trim type; trim (3 of 3), search by SKU; trim lot | Pass |
| F35–F37 | Dropdown | Packing: packing items only (25 of 25), search by SKU, pick | Pass |
| F38 | Dropdown | Agent: agent vendors only | Pass |
| F39–F41 | Save | Saves every section; opens the new style; sizes from the chart kept | Pass |
| F42 | Errors | A refused save shows the server's message | **Fail** (D-080: "Failed to create style") |
| F43 | Errors | The save error is on screen | **Fail** (D-081) |
| F44 | Rules | Second style with an existing code refused | **Fail** (D-082) |
| F45 | Rules | Blank name refused (API) | **Fail** (D-083) |
| F46 | Rules | Negative price, pieces per box, quantities refused | **Fail** (D-083) |
| F47 | Rules | Unknown fabric source or output unit refused | **Fail** (D-083) |
| F48 | Rules | The same size twice saved once | **Fail** (D-084) |
| F49 | Errors | Pick lists that fail to load say so | **Fail** (D-085) |
| F50–F55 | Isolation | Company B's size, colour, fabric or packing item refused when A saves | Pass (the API's tenant guard) |
| F56 | Permissions | Viewer can't create (API 403; the page sends them to the Dashboard) | Pass |
| F57–F58 | UI | Phone layout; no console errors | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-080 | Medium | Save error message | The server's reason, e.g. a duplicate code | "Failed to create style" for every `{"error": "..."}` reply. A validation reply shows only the bare message, with no field. | The form reads `error.message` and `detail` itself instead of `parseApiError` (`_style-form.tsx:994-1000`) | Use `parseApiError`. Validation replies name their field, e.g. "Target price: should be 0 or more". |
| D-081 | Medium | Save error placement | Shown where Save was pressed | At the very end of a 9-section form. Save is in the sticky bar, so the message is usually off screen and nothing seems to happen. | The error `<p>` sits at the end of the `<form>` | Show the error in the sticky save bar |
| D-082 | High | Style code | One style per code and one product per style | A second style with an existing code saved, and was **silently attached to the first style's product**: both styles' SKUs and stock mix under one item. Linking a product that another style already makes was also allowed. A duplicate name was allowed too, and gives identical SKU names (SKUs start with the style name). | `_resolve_style_product` links any finished good with the same code, used or not. No name or code check on create or update. | Refuse a name or code another style has (any case). Link a product only if no other style makes it. Copies are named "X (Copy)", then "X (Copy 2)". |
| D-083 | Medium | Save rules (API) | Bad values refused | Accepted: a blank name; target price −5; pieces per box −2; negative quantities, rates and wastage; fabric source "banana"; output unit "Barrels". Text longer than its column (code over 50, counts over 20, …) gave a server error. | `StyleCreate` and its row schemas have no limits | Limits on every field: 0 or more, tolerance and blend % up to 100, pieces per box at least 1. Fabric source and output unit checked. Text lengths match the columns. Names are trimmed. The form also caps the main text boxes. |
| D-084 | Low | Sizes | The same size once | Saved twice | No de-duplication | A size or colour sent twice is kept once |
| D-085 | Low | Pick lists | A list that fails to load says so | Its dropdown is just empty | The 16 reference queries' errors aren't used | A notice, "Some pick lists couldn't load", with Try again |

### 11.14 `/production/styles/[id]` Style page (tested 15 Dec 2026)

**Elements:**
- **Header:** name, version, status, chips (garment type, brand, category, season, output unit, fabric source, target price, product SKU).
- **Buttons:** Back, Clone, Edit Style.
- **Cards:** Pictures; Sizes & Colours (with part colours and SKUs); Yarn; Fabric; Target Price Check; Production Workflow (trims per process); Trim Planning; Packing; Additional Costs.
- **Dropdowns:** none.

**Test data:**
- QA Co A's "QA Form" style from page 13, filled in through the API with a colour, a process with a trim and an agent fee.
- A locally minted token with `production.view` only, standing in for a production role without master-data or purchase access.
- **Harness:** `qa-evidence/harness/style-detail.mjs` and `style-detail-prodview.mjs`.

**Results:** 33 cases; 25 passed, 8 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| P01–P11 | UI | Header, SKU chip, target price; size and colour names; SKU list; fabric, process with trim, packing, agent, target price check | Pass |
| P12 | UI | Back has a label | Pass (the harness found a labelled button; the icon-only back button itself had none: fixed with the rest) |
| P13 | Actions | A style can be deactivated and reactivated | **Fail** (D-089) |
| P14–P15 | Actions | Edit Style opens the form; Clone opens the copy's form | Pass |
| P16 | Errors | A failed Clone says so | **Fail** (D-088: nothing happens) |
| P17 | Errors | An unknown style says "not found" | **Fail** (D-086: "Loading style…" forever) |
| P18 | Errors | A failed load says so, with Try again | **Fail** (D-086) |
| P19 | Isolation | Company B opening A's style | **Fail** (D-086: API 404, page "Loading style…") |
| P20–P21 | UI | Phone layout; no console errors | Pass |
| P22–P26 | Permissions | QA viewer: no Clone / Edit; names, SKUs and agent shown | Pass |
| P27–P30 | Permissions | `production.view` only: sizes, colours, SKUs and agent | **Fail** (D-087: every size and colour "—", no SKU list, no agent) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-086 | Medium | Page states | Not found, no access and failed loads each say so | "Loading style…" forever, including for another company's style | `if (isLoading \|\| !style)` treats every error as loading (`styles/[id]/page.tsx:131`) | "Style not found" (404/422), "No access" (403), else the error with Try again; no retries on 403/404 |
| D-087 | Medium | Names for production roles | A role that may view styles sees their sizes, colours, SKUs and agent | With `production.view` only: sizes and colours "—", no SKU list, agent missing | The page looks names up via `/master/sizes`, `/master/colours`, `/products/{id}` (need `master_data.view`) and `/purchase/vendors` (`purchase.view`), and drops whatever is refused | The style API sends `size_name`, `colour_name` (sizes, colours, part colours, fabrics), `party_vendor_name` and the style's `skus`. The page uses them. |
| D-088 | Low | Clone | A failed clone says why | Nothing happens | No `onError` | Show the server's message |
| D-089 | Medium | Status | A retired style can be made inactive (and back), and isn't offered for new lots | No way to change a style's status anywhere: the list's Inactive tab (D-079) can never fill, and every old style stays in the New Lot pickers | No endpoint or button; lot creation ignores `is_active` | `PATCH /production/styles/{id}/active` (`production.edit`). Deactivate (with a confirm) / Reactivate on the style page, and a note while inactive. The New Lot pickers leave inactive styles out. A lot can't be created from an inactive style (422). |

### 11.15 `/production/styles/[id]/edit` Edit Style form (tested 15 Dec 2026)

**Elements:** the page 13 form in edit mode (same 27 dropdowns, tested in 11.13), filled in from the saved style, with Save Changes and Cancel.

**Test data:**
- A QA Co A style made through the API with every section and optional field filled: sizes with quantities, two colours, a part colour with per-size weights, a purchased fabric with dia / GSM / rates / per-size use / notes, a yarn blend, a process with part, units, rates, notes and a sub-process with notes, a skipped process, a sizable and a non-sizable trim, a plain and a sizable packing material, a lump-sum cost and a percent agent fee with TDS.
- **Harness:** `qa-evidence/harness/style-edit.mjs`.

**Results:** 12 cases; 8 passed, 4 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| E01–E02 | UI | The form opens with the style; Save Changes opens the style page | Pass |
| E03 | Data | Opening and saving with no change keeps every field | **Fail** (D-091: sub-process notes erased) |
| E04 | Data | Renaming moves the SKUs to the new name | Pass |
| E05 | Rules | Renaming onto another style's name is refused, in the save bar | Pass (D-082 fix) |
| E06 | UI | Cancel leaves without saving | Pass |
| E07 | Errors | Unknown style: "not found", no form | **Fail** (D-090) |
| E08 | Errors | Failed load: the error with Try again, no form | **Fail** (D-090) |
| E09 | Isolation | Company B opening A's edit page | **Fail** (D-090: a blank form) |
| E10–E12 | Other | No console errors; the viewer gets no form | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-090 | High | Edit page states | A style that didn't load is never shown as an empty form | For an unknown style, another company's style, or **any failed load**, an empty "Edit Style Master" form appears. Saving after a failed load sends an update that replaces every section of the real style with nothing. | The form only waits while `isLoading`; on an error it renders with empty state and `mut` PATCHes the style (`_style-form.tsx:1148`) | On an error show "Style not found" / "No access" / the error with Try again, never the form. Save refuses to run in edit mode until the style has loaded into the form. |
| D-091 | Low | Sub-process notes | Kept when the style is saved | Erased by every save from the form | `SubProcessRow` has no notes, so they aren't loaded or sent back | Keep each sub-process's notes in the row and send them back |

### 11.16 `/production/size-charts` Size Chart Master (tested 15 Dec 2026)

**Elements:**
- **Buttons:** New Size Chart, and Edit / Delete per row.
- **Table:** Chart Name, Sizes (with quantities).
- **Modal:** Chart Name, rows of size (dropdown) and quantity, Add Size, remove row, Cancel, Save Chart.
- **Dropdown:** Size.

**Test data:** QA Co A charts made by the harness; one QA style using a chart. **Harness:** `qa-evidence/harness/size-charts.mjs`.

**Results:** 24 cases; 11 passed, 13 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| C01–C04 | Rules (API) | Blank name; name over 100; negative quantity; same size twice | **Fail** (D-092: saved, saved, saved, and a server error for the long name) |
| C05 | Rules (API) | Valid chart saves | Pass |
| C06 | Rules (API) | A name that differs only in case is refused | **Fail** (D-093) |
| C07 | UI | The list shows every chart | **Fail** (D-092: the blank-named chart has an empty name cell) |
| C08 | UI | Size names and quantities in the list | Pass |
| C09–C10 | Dropdown | Size: this company's 13 sizes; search | Pass |
| C11 | Dropdown | A size already in the chart isn't offered again | **Fail** (D-094) |
| C12 | Form | New chart saves | Pass |
| C13 | Form | Duplicate name: the form says why | **Fail** (D-093: "An unexpected error occurred.") |
| C14 | Form | Escape closes the form | **Fail** (D-095) |
| C15 | Form | Edit renames the chart | Pass |
| C16 | Delete | Deleting a chart a style uses says why | **Fail** (D-096: nothing happens) |
| C17 | Delete | Deleting an unused chart removes it | Pass |
| C18 | Errors | A failed load says so, with Try again | **Fail** (D-097: "No size charts yet.") |
| C19–C20 | UI | Phone layout; no console errors | Pass |
| C21 | Permissions | Viewer: no New / Edit / Delete | **Fail** (D-098: New Size Chart and 7 Edit pencils shown) |
| C22–C23 | Isolation | B sees none of A's charts; B can't edit A's chart (404) | Pass |
| C24 | Permissions | `production.view`-only roles see size names | **Fail** by review (D-099: names read from `/master/sizes`, which needs `master_data.view`) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-092 | Medium | Save rules (API) | Bad values refused | A blank name, a negative quantity and a repeated size were saved. A name over 100 characters gave a server error. | `SizeChartCreate` has no limits; the column is 100 characters | Name trimmed, 1–100 characters; quantity 0 or more; a repeated size kept once. The form caps the name and sets min 0. |
| D-093 | Medium | Chart name | A clear "already exists" | An exact duplicate gave "An unexpected error occurred." (the unique index fails as a server error). A name differing only in case was saved. | No check before insert; the index is case-sensitive | Check on create and rename, ignoring case: "A size chart called … already exists." |
| D-094 | Low | Size dropdown | Sizes already in the chart aren't offered | Every size offered in every row | Options not filtered | Each row offers its own size plus those not used in other rows |
| D-095 | Low | Modal | Escape closes; the close button is labelled | Neither | No key handler; icon-only button | Escape closes (unless a dropdown is open); "Close" label |
| D-096 | Medium | Delete | A refused delete says why | Nothing happens when the chart is in use | No `onError` on delete | Show the server's message ("Cannot delete — this size chart is used by existing styles") |
| D-097 | Medium | List states | A failed load says so | "No size charts yet." | `isError` not used | `DataTable` `error` + Try again |
| D-098 | Medium | New / Edit | Shown only to users who may use them | The viewer sees New Size Chart and the edit pencils; saving then fails with 403 | No permission check on either | New Size Chart with `production.create`; the action column only with `production.edit` / `production.delete` |
| D-099 | Low | Size names | Production roles see size names | A role with `production.view` only sees "—" | Names looked up through `/master/sizes` | The API sends `size_name` with each chart size |

### 11.17 `/production/fabric-production` Yarn to Fabric list (tested 15 Dec 2026)

**Elements:**
- **Buttons:** New fabric production, and the status filter chips.
- **Table:** production number, style, fabrics, status, dates.
- **New modal:** staged (from a style) or single-fabric. Staged has Style, fabric rows with planned kg, and Output warehouse. Single has Fabric, Colour and quantities.
- **Dropdowns:** Style, Warehouse, Fabric, Colour.

**Test data:** QA Co A styles and fabrics; the harness creates productions in QA Co A. **Harness:** `qa-evidence/harness/fabric-production.mjs`.

**Results:** 19 cases; 16 passed, 3 failed.

| ID | Area | Case | Result |
|---|---|---|---|
| F01 | List | The list matches the API | Pass |
| F02 | Dropdown | Style: active styles only | Pass (21 of 21) |
| F03 | Dropdown | Style: every option has a label | **Fail** (D-100: 13 blank options, the styles with no code) |
| F04 | Dropdown | Style: a style with no code can be found by name | **Fail** (D-100: typing anything empties the list) |
| F05 | Dropdown | Style: search by code | **Fail** (D-100: same cause) |
| F06 | Form | Picking a style lists its fabrics | Pass |
| F07 | Dropdown | Warehouse: this company's warehouses | Pass (7) |
| F08 | Rules | Negative kg refused with a message naming the field | Pass |
| F09 | Form | Create opens the new production | Pass |
| F10–F12 | Dropdown | Single: fabric list, fabric search by SKU, colour list (Grey plus colours) | Pass |
| F13 | Form | Escape closes the modal | Pass |
| F14 | List states | A filter with no matches says so | **Fail** (D-101: "No fabric production yet") |
| F15 | List states | A failed load says so, with Try again | **Fail** (D-102: "No fabric production yet") |
| F16–F17 | UI | Phone layout; no console errors | Pass |
| F18 | Permissions | Viewer: no New button | Pass |
| F19 | Isolation | Company B sees none of A's productions | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-100 | Medium | Style dropdown | Every style is shown and can be searched | Styles with no code showed as blank lines. Typing anything emptied the list, so no style could be found by search. | The label was `st.code`, which is null for 13 styles. The shared `SearchableSelect` filter called `.toLowerCase()` on a null label, threw, and the list came back empty. | Label is the code, or the name when there is no code; the name goes in the second line. The shared filter treats a missing label as empty text, which fixes every dropdown in the app with a missing label. |
| D-101 | Low | List states | A filter with no matches says so | "No fabric production yet" under the Cancelled filter | One empty text for every case | "No cancelled fabric productions." when a filter is on |
| D-102 | Medium | List states | A failed load says so | "No fabric production yet" | `isError` not used | Show the error with Try again |

**Note for you (not a defect):** costs on the production pages (yarn, knitting, dyeing, cost per kg) are shown to everyone with `production.view`. Inventory hides values without `inventory.value`. Tell me if production costs should follow the same rule.

### 11.18 `/production/fabric-production/[id]` Fabric production page (tested 15 Dec 2026)

**Elements (staged, from a style):**
- **Header:** Back, number, status, style, Close production, Cancel production.
- **1 Fabrics:** fabric rows with planned kg (edit in place) and remove; Add a fabric (dropdown).
- **2 Yarn from our warehouse:** From warehouse, Yarn and Batch dropdowns, kg, FIFO preview, Issue yarn (asks first), Return unused.
- **3 Yarn sent straight from the supplier:** PO yarn line and Delivered-to dropdowns, kg, date, Add, remove.
- **4 Knitting:** Fabric and Knitter dropdowns, date, texture, loop length, GSM, dia, yarn kg, greige kg, rate, charge, remove.
- **5 Dyeing & compacting:** Fabric, Colour (with add-new) and Dyer dropdowns. Each colour line has Record dyed fabric back, Give extra rolls (Warehouse, Fabric and Batch dropdowns), Send to compacting (Vendor dropdown), Record what came back, and remove.
- **6 Fabric GRN:** ready colours with kg, Into warehouse dropdown, date, Save GRN (asks first).
- **7 Cost summary**, and **Attachments**.

The older single-fabric page has Processes (Add a step, status, In-house / Job worker, quantities, rate, dates, remove) and Quality check & receive (Quality, Into warehouse, Final colour).

**Test data:** the harness makes its own productions, yarn stock and yarn POs in QA Co A. **Harness:** `qa-evidence/harness/fabric-production-detail-api.mjs` (the whole staged flow through the API, 50 checks) and `fabric-production-detail.mjs` (browser, 54 checks).

**Results:**
- **API:** 50 checks; 36 passed, 14 failed. 8 failures are defects. 5 more were knock-on effects of those defects. 1 was my own wrong expectation: compacting is charged on the kg that came back, not the kg sent.
- **Browser:** 54 checks; 40 passed, 14 failed. 13 failures are defects. The 14th is not a defect: Warehouse and Yarn in Issue yarn are required, so they have no clear button and you change them by picking another.

| ID | Area | Case | Result |
|---|---|---|---|
| E01–E04 | Isolation, permissions | Unknown id 404. Company B can't open or add to A's production (404). Viewer can't add (403). | Pass |
| E05–E09 | Yarn issue (API) | More than in stock refused. 40 kg issued at batch cost. Returning more than issued refused. 2 kg returned. Company B's warehouse refused. | Pass |
| E10 | PO yarn (API) | More than the PO line ordered is refused | **Fail** (D-106: 500 kg recorded against a 20 kg line) |
| E11–E13 | PO yarn (API) | Another company's vendor refused; 10 kg recorded; costed at the PO rate | Pass |
| E14–E18 | Knitting (API) | Negative greige refused; another company's vendor refused; 45 kg recorded; charge = rate × greige; greige balance | Pass |
| E19–E21 | Dyeing (API) | Company B's colour refused; two colour lines sent | Pass |
| E22–E23 | Dye return (API) | More back than was sent; a return dated before it was sent | **Fail** (D-105: both saved) |
| E24 | Compacting (API) | Sending before the dyed fabric is back | **Fail** (D-104: saved) |
| E25–E26 | Dyeing (API) | 28 kg back; charge = rate × kg back | Pass |
| E27, E29 | Compacting (API) | Sending more than came back from dyeing; more back than was sent | **Fail** (D-104: both saved, giving negative wastage) |
| E28, E30–E31 | Compacting (API) | 28 kg sent; 27 back; the colour becomes ready at 27 kg | Pass |
| E32 | GRN (API) | More than is ready | **Fail** (D-103: 500 kg received when 27 kg was ready, costed at ₹15.80/kg instead of ₹292.65) |
| E33 | GRN (API) | A colour still at the dyer | **Fail** (D-103: received with no dyed kg recorded) |
| E34–E47 | GRN, close, cancel (API) | Company B's warehouse refused. Cost build-up per colour. Batch costed at total ÷ kg. Receiving twice refused. Knitting, PO yarn and kg sent locked after a GRN. Cancel refused after a GRN. Close refused while a colour is pending, naming it. Close once all are received. Nothing recorded after close. | Pass once D-103 was fixed (before that, the wrong receipts above made later steps fail) |
| E48 | Cancel (API) | Cancel returns the issued yarn to stock | Pass |
| E49 | Page states | An unknown id says not found | **Fail** (D-107: "Loading…" forever) |
| E50 | Page states | A failed load says so, with Try again | **Fail** (D-107: "Loading…" forever) |
| E51 | Header | Shows the style | **Fail** (D-111: nothing shown for a style without a code) |
| E52 | Header | Back button is labelled | **Fail** (D-111) |
| E53–E54 | Dropdown | Add a fabric: this company's fabrics; search by SKU | Pass |
| E55–E62 | Dropdowns | Yarn issue: warehouses (7); yarns; search by SKU. Batch waits for warehouse and yarn, then lists batches with kg and cost. In-stock line. More than stock shows "short by" and blocks. FIFO preview. Issue lists the yarn. | Pass |
| E63–E64 | Dropdown | PO yarn line: lists every yarn PO line; search by PO number | Pass |
| E65–E69 | Knitting | Single fabric picked already; knitter search; address under the knitter; entry listed with charge | Pass |
| E70 | Messages | The "saved" message is visible where you are | **Fail** (D-108: shown at the top of a long page, out of view) |
| E71–E75 | Dropdown | Colour: 12 colours; search; add-new offered. Dyer. Over the greige balance warns. | Pass |
| E76 | Dyeing | Send to compacting isn't offered before the dyed fabric is back | **Fail** (D-104) |
| E77–E78 | Messages | A refused action says why, where you can see it | **Fail** (D-108: the message is at the top, out of view) |
| E79–E80 | Dropdowns | Extra rolls: warehouse, fabric | Pass |
| E81 | Remove | Removing a knitting entry asks first | **Fail** (D-109: removed at once) |
| E82 | Remove | Remove buttons are labelled | **Fail** (D-109: icon only) |
| E83–E84 | GRN | The ready colour is offered; warehouse pre-filled from the production | Pass |
| E85 | GRN | More than is ready is blocked | **Fail** (D-103: allowed) |
| E86–E89 | GRN, costs, UI | GRN saved with an FGRN number and batch. Cost summary per colour. Phone layout. No console errors. | Pass |
| E90–E92 | Single-fabric page | Add-step dropdown (5 fabric steps); step added; job worker dropdown | Pass |
| E93 | Single-fabric page | Removing a step asks first | **Fail** (D-109) |
| E94 | Single-fabric page | Receive-into warehouse dropdown | Pass |
| E95 | Permissions | Viewer sees the production with no action buttons | Pass |
| E96 | Isolation | Company B opening A's production | **Fail** (D-107: "Loading…" forever; no data shown) |
| E97 | Dropdowns | Vendor pickers offer active vendors only, and an optional vendor can be cleared | **Fail** by review (D-110) |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-103 | High | Fabric GRN | Only colours that are back, and no more than is ready | 500 kg went into stock when 27 kg was ready, so the batch cost ₹15.80/kg instead of ₹292.65. A colour still at the dyer was received too. Stock and cost are both wrong. | `receive` checks the kg is above 0 and nothing more. The screen accepts any kg. | Refuse a colour with no dyed kg back, and more than its ready kg, naming the ready kg. The screen flags it and blocks Save GRN. |
| D-104 | Medium | Compacting | Only dyed fabric that is back, no more than came back, no more back than sent | All three were saved; more back than sent gives negative wastage. The screen offered Send to compacting before the fabric was back. | `add_compacting` / `update_compacting` don't compare quantities | Refuse each case with a message. The screen offers compacting only for what is back and not yet sent, defaults the kg to that, and blocks more. |
| D-105 | Medium | Dyed fabric back | No more than was sent (with any extra rolls), not dated before it was sent | 500 kg back from 30 kg sent was saved, and so was a return dated a week before it was sent | No checks in `add_dyeing_line` / `update_dyeing_line` | Refuse both. Also refuse cutting the kg back below what has already gone to compacting. The screen flags more than was sent and blocks Save. |
| D-106 | Medium | PO yarn | No more than the PO line ordered (plus its tolerance), across productions | 500 kg recorded against a 20 kg line, so the cost includes yarn that was never bought | No check against `ordered_qty` | Refuse with "Only N kg … is left on PO… (ordered, already sent)". Cancelled productions don't count. The dropdown shows what is left, and the screen blocks more. |
| D-107 | Medium | Page states | Not found / no access / a load error say so | "Loading…" forever for an unknown id, a failed load, and another company's production | `if (isLoading \|\| !p)` covers errors too; a 404 is retried | Not found, no access, or the error with Try again, each with a link back to the list. No retry on 403/404. |
| D-108 | Medium | Messages | The result of an action is visible | The saved or error message appears at the top of a page that is several screens long, so an action lower down looks like it did nothing | The message is part of the header | Show it at the bottom of the screen in a notice that stays in view: success fades after 4 seconds, an error stays until dismissed. |
| D-109 | Medium | Remove buttons | Removing asks first; buttons are labelled | Fabric rows, PO yarn, knitting, colour lines, compacting, process steps and attachments are removed on one click. The bin icons have no label. | Plain buttons with only a `title` | Each bin asks "Remove? Yes / No" and is labelled with what it removes ("Remove the Dyeing step"). |
| D-110 | Low | Vendor dropdowns | Only active vendors for new entries; an optional vendor can be cleared | Inactive vendors are offered (the lists ask for `active_only=false`). Once picked, the optional knitter, dyer, compacting vendor, delivered-to and job worker can't be cleared. | Lists built for report filters reused for entry; not `clearable` | Active vendors only (the one already chosen stays); these dropdowns are clearable |
| D-111 | Low | Header | Shows the style; Back is labelled | Nothing shown for a style without a code. The back arrow has no label. | Header shows `style_code` only | Show the name when there is no code; label Back "Back to fabric productions" |

**By design (not defects):**
- Sending more greige to dyeing than the knitted balance shows a warning but is allowed, because knitting is often recorded after the dyer already has the fabric.
- Warehouse and Yarn in Issue yarn are required, so they have no clear button.

**Test data left in QA Co A (local only):** the first API run, before the fixes, left FP00004 with 500 kg of fabric (batch FAB00011) at ₹15.80/kg and a Brown line received while still at the dyer. Those are the D-103 symptoms. QA fabric stock in QA Co A is therefore overstated by about 500 kg. No real company was touched.

### 11.19 `/production/lots` Production Lots list (tested 15 Dec 2026)

**Elements:**
- **Buttons:** New Lot; status tabs All, Cutting, Checking, Packing, Completed, Cancelled.
- **Table:** Lot No., Style, Order Ref, Planned, Actual, Delivery Date, Season, Status.
- **New Lot modal:** Style, Customer, Order Reference, Colour, Planned Weight, Delivery Date, Pieces per Box, size plan, Additional Costs & Agent Commission rows (Type, Description, ₹ or %, TDS %, basis, Agent), Season, Notes.
- **Dropdowns:** Style, Customer, Colour (with add-new), cost Type, Agent.
- The sidebar's Create → New Production Lot opens a shorter modal (`NewLotModal`) that saves through the same API.

**Test data:** QA Co A styles, colours and one agent vendor. QA Co A has no customers, so the customer dropdown was checked for "None only" and company scope. **Harness:** `qa-evidence/harness/lots-list.mjs`.

**Results:** 31 checks; 13 passed, 16 failed, 2 not reached. One failure, an unknown cost basis being accepted, is by design: it is read as Lump sum, the same as on the style form.

| ID | Area | Case | Result |
|---|---|---|---|
| G01–G03 | Rules (API) | Negative planned qty; negative planned weight; pieces per box 0 | **Fail** (D-113: all saved) |
| G04–G05 | Rules (API) | Order ref over 100; season over 50 | **Fail** (D-113: "An unexpected error occurred.") |
| G06 | Rules (API) | Negative size quantity | **Fail** (D-113: saved, and the lot's planned qty became −3) |
| G07 | Rules (API) | Unknown cost basis | By design: read as Lump sum |
| G08 | Rules (API) | Unknown cost type | Pass |
| G09–G10 | Rules (API) | Negative cost rate; blank cost description | **Fail** (D-113: saved) |
| G11 | Rules (API) | Duplicate lot number refused with a message | Pass |
| G12 | List | Every lot is listed | Pass for QA Co A (10 lots). **Fail** by review (D-112): the page asks for one page of 50, and PERFECT APPAREL has 53 lots locally, so 3 never show. |
| G13 | List | Delivery dates readable | Pass (no QA lot had a date). By review, dates show as 2026-12-20. Fixed with D-116. |
| G14 | List | Search | **Fail** (D-116: there is none) |
| G15 | List | Columns sort | **Fail** (D-116: no column is sortable) |
| G16 | List states | A tab with no lots says so | **Fail** (D-115: "No records found.") |
| G17 | List states | A failed load says so, with Try again | **Fail** (D-115: "No records found.") |
| G18–G19 | Dropdown | Style: None + 21 active styles; search by code | Pass |
| G20 | Dropdown | Customer: None + this company's customers (0) | Pass |
| G21–G22 | Dropdown | Colour: none + 12 colours; add-new offered | Pass |
| G23–G24 | Dropdowns | Cost type (2); Agent: agents only (1 of 1) | Pass |
| G25 | Form | A refused save says why | **Fail** (D-113 / D-114: a −5 rate was saved, and the modal closed) |
| G26 | Form | A negative planned weight is refused with a message naming it | **Fail** (D-113: saved with −2 kg) |
| G27–G28 | Form | Escape closes; close button labelled | Not reached in the first run (the script stopped once the bad lot was saved). By review, neither works (D-117). |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-112 | High | List | Every lot is listed | Only the first 50, newest first. With 53 lots, PERFECT APPAREL's 3 oldest never show, and nothing says so. | The API pages at 50; the page asks for page 1 only and pages the rows in the browser | Fetch every page (200 at a time) before showing them; show the count |
| D-113 | Medium | Save rules (API) | Bad values refused | Negative planned qty, weight and size quantities, 0 pieces per box, negative cost rates and blank cost descriptions were saved. Text longer than its column gave a server error. | `ProductionLotCreate`, `LotSizeCreate`, `LotAdditionalCostCreate` and `ProductionLotUpdate` have no limits | Quantities, weights, prices and rates 0 or more; pieces per box at least 1; text trimmed and capped at the column size; a cost needs a description. The forms cap the text and set min 0. |
| D-114 | Medium | Error messages | The server's reason is shown | Both lot modals show "Failed to create production lot" / "Failed to create lot" for every refusal, including the duplicate lot number | The list modal reads `detail` as a string; the sidebar modal reads `error.message` only | Use the shared `parseApiError` in both, which names the field |
| D-115 | Medium | List states | A failed load and an empty tab say so | Both say "No records found." | `isError` not used; no empty text | Error with Try again; "No cancelled lots." / "No production lots yet." / "No lots match …" |
| D-116 | Low | List | Search, sort, readable dates | No search box; no sortable column; delivery dates shown as 2026-12-20 | Not built | Search by lot, style, order ref or season; every column sortable; dates as 20 Dec 2026 |
| D-117 | Low | New Lot modal | Escape closes; the close button is labelled | Neither | No key handler; icon-only button | Escape closes (unless a dropdown is open); "Close" label; the cost row's × is labelled |

**Test data:** the first run saved 9 lots with bad values in QA Co A (order refs "QA-L19 …"). They were deleted with their stages and sizes. None had issues, outputs or fabric productions.

### 11.20 `/production/lots/[id]` Production lot page (tested 15–16 Dec 2026)

**Elements:**
- **Header:** Back, lot number and status, style, order ref, season, delivery date, colour, weight; Preview / Download report, Next status, Close early, Reopen, Edit, Delete.
- **Stages:** each stage card with Log Entry, Send / Receive (job work), Edit, size-wise QC, Mark Bill Received; upcoming stages with Skip; Add Stage.
- **Cards:** fabric processing, lot materials, material issues and returns, costs and agent commission, trims, packing, mistake log, production outputs, cost summary, audit log.
- **About 20 modals:** Edit Lot, Edit Stage, Selling Price, Add Cost, Record Actual (cost, trim, fabric, yarn, packing), Record Return, Log Entry, Assign & Send, Receive, Close early, Add Stage, Start / Complete / Edit Fabric Processing, Add / Edit Material, Issue Material, Log Mistake, Record Output.
- **Dropdowns:** Vendor, Internal Worker, Agent, Operator, stage Position, mistake Process (this lot's stages), Staff (with add-new), Problem Type, material and unit pickers.

**Test data:** QA Co A styles, vendors (one inactive), one agent and workers. QA Co B for isolation. The Aview user checks read-only access.

**Harnesses:**
- `qa-evidence/harness/lot-detail-api.mjs`: 55 checks on the actions behind the page.
- `qa-evidence/harness/prod-lot-detail.mjs`: 31 checks in the browser.

**Results, first run (API):**

| ID | Area | Case | Result |
|---|---|---|---|
| H01–H04 | Load | Unknown lot 404; Company B can't open or edit; viewer can't edit | Pass |
| H05–H08 | Add stage | Negative planned; negative rate; blank name | **Fail** (D-119: all saved) |
| H09 | Add stage | 300-character name | **Fail** (D-119: server error) |
| H10–H11 | Edit stage | Negative rate; negative planned | **Fail** (D-119: saved) |
| H12 | Edit stage | Received above sent on a stage with no job work | By design: sent and received apply only to job-work stages, and the form shows them only there |
| H13–H16 | Entries | Negative out; negative rejected; negative weight; out + rejected above what came in across entries | **Fail** (D-120: saved) |
| H17 | Entries | 300-character operator | **Fail** (D-120: server error) |
| H18 | Size QC | Negative accepted qty | **Fail** (D-121: saved) |
| H19–H21 | Actuals | Negative cost actual; negative trim actual; negative packing actual | **Fail** (D-121: saved) |
| H22 | Workers | Negative daily rate | **Fail** (D-121: saved) |
| H23 | Workers | Blank name | Pass |
| H24 | Mistake log | Blank description | **Fail** (D-122: saved) |
| H25 | Mistake log | Unknown stage | **Fail** (D-122: server error) |
| H26–H28 | Lot | Close early with a blank reason; unknown status; delete with material issued | Pass (refused with a message) |
| H29 | Job work | Another company's vendor | Pass (404) |
| H30 | Fabric processing | Output above input | By design (§47.5: processing can add weight) |

**Results, review of the page (UI):**

| ID | Area | Case | Result |
|---|---|---|---|
| H31 | Load | Unknown lot, another company's lot, failed load | **Fail** (D-118: "Loading lot…" forever) |
| H32 | Forms | A refused save says why | **Fail** (D-124: 11 actions show nothing; D-125: validation reasons dropped) |
| H33 | Mistake log | Delete asks first | **Fail** (D-126: deletes on one click) |
| H34 | Modals | Close button labelled; Escape closes | Escape: Pass (shared `ModalShell`). Labels: **Fail** (D-127) |
| H35 | Header | Delivery date readable; Back labelled | **Fail** (D-127: shown as 2027-01-20; Back unlabelled) |
| H36 | Dropdowns | Vendor lists show this company's active vendors only; agent list is agents only; Position and mistake Process list this lot's stages; vendor search narrows | Pass |
| H37 | Viewer | Page loads; no Edit, Delete, Add Stage or Add Cost | Pass |

**Defects:**

| ID | Severity | Element | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-118 | High | Page load | A missing lot, another company's lot or a failed load says so | "Loading lot…" forever, after three silent retries | The page shows the loader `if (isLoading \|\| !lot)` and never reads `isError` | "Lot not found" / "No access" / the error with Try again, and a Back to lots button; no retry on 403, 404 or 422 |
| D-119 | Medium | Stages (API) | Bad values refused | A negative planned qty or rate and a blank name were saved. A name longer than 100 characters gave a server error. | `StageCreate` and `StageUpdate` have no limits | Name trimmed, 1–100 characters; quantities and rate 0 or more |
| D-120 | Medium | Stage entries (API) | Pieces add up | Negative pieces and weights were saved. Across entries, good + rejected could exceed what came in. A long operator name gave a server error. | `StageEntryCreate` has no limits. `add_stage_entry` checks out ≤ in on the stage totals, and checks rejected and missing only when missing > 0 | Pieces and weights 0 or more; operator ≤ 200, machine ≤ 100; a running check that good + rejected + missing never exceeds pieces in |
| D-121 | Medium | Actuals, QC, challans, workers (API) | Bad values refused | Negative actual cost, trim, packing, fabric and yarn quantities, size QC quantities and worker daily rate were saved. A challan could go out with 0 pieces. | No `ge=0` on those schemas | 0 or more everywhere; challan out at least 1; fabric processing input above 0 |
| D-122 | Medium | Mistake log (API) | Only this lot's stages and this company's workers | A blank description was saved. An unknown stage gave a server error. Another lot's stage was accepted (by review). | No minimum on description; `create_mistake_log` never checks the stage or staff | Description required; text capped; the stage must belong to the lot (BAD_STAGE) and the staff must be a company worker (BAD_STAFF) |
| D-123 | Medium | Dates (API, by review) | Nothing comes back before it went | Fabric processing could finish before it started. A challan could be received before it was sent. | No date order check in `complete_fabric_processing`, `update_fabric_processing` or `receive_challan` | Refuse an out date before the in date (BAD_DATE), and an in date before the out date on challans |
| D-124 | Medium | 11 actions | A refused save says why | Edit Lot, Selling Price, Add Cost, Record Actual (cost; trim/fabric/yarn/packing), Start / Complete / Edit Fabric Processing, Mark Bill Received, Delete mistake log and Reopen do nothing visible when refused. The modal just stays open. | No `onError` on those mutations | Show the server's reason in each modal, under the challan row, or in a dismissible banner under the header |
| D-125 | Medium | Error messages | The reason names the field | Validation refusals showed the fallback text ("Failed to save") | A local `parseApiError` reads `error` only. Edit Stage and Delete lot read string errors only. Issue Material has its own parser. | Use the shared `parseApiError` everywhere |
| D-126 | Low | Mistake log | Delete asks first | Deleted on one click | No confirm | "Delete? Yes / No" inline |
| D-127 | Low | Labels and inputs | Icon buttons labelled; dates readable; inputs limited | 17 modal close buttons, Back, Remove material and Remove line had no label. The delivery date showed as 2027-01-20. Number inputs had no minimum and text inputs had no length cap. | Icon-only buttons; raw value; no attributes | Labels on every icon button; "20 Jan 2027"; `min=0` on number inputs; `maxLength` matching the server limits |

**Test data:**
- QA Co A lots LOT/26/0013–0017 (order ref "QA-L20 …", API probe) and LOT/26/0018–0023 ("QA-L20UI …", browser runs).
- LOT/26/0014 keeps the bad entries the first run saved (negative pieces). Its Knitting stage was given rate −2, planned −2, sent 10, received 20, and then reset.

### 11.21 `/production/mis` Material Issue Slips list (tested 16 Dec 2026)

**Elements:** table (MIS No., Lot No., Stage, Issue Date, Warehouse, Status, Material Return); a row opens the slip. There is no create button: slips are issued from the lot page.

**Test data:** QA Co A slips MIS00001–MIS00009, QA-FAB-001 fabric in Fabric Store. **Harness:** `qa-evidence/harness/mis.mjs`, which covers this page and the next.

| ID | Area | Case | Result |
|---|---|---|---|
| I01–I03 | API | page 0; page size 0; page size −5 | **Fail** (D-128: server error) |
| I04 | API | page size 100000 | **Fail** (D-128: accepted, no limit) |
| I05–I07 | Isolation | Company B: list excludes A's slips; A's slip is 404; filtering by A's lot is 404 | Pass |
| I08 | List | Every slip listed | Pass for QA Co A (6). By review, the page asks for the first 50 only (D-129). PERFECT APPAREL has 24 today. |
| I09–I12 | List | Dates readable; search; sort; count | **Fail** (D-131) |
| I13 | List | Material Return shows Recorded once every line has a return | Pass |
| I14 | List | A failed load says so, with Try again | **Fail** (D-130: "No records found.") |
| I15 | List | A row opens the slip | Pass |

### 11.22 `/production/mis/[id]` Material Issue Slip (tested 16 Dec 2026)

**Elements:** Back; lot, stage, warehouse, date and notes cards; materials table (planned, issued, used, returned, wastage, unit and total cost); Record / Edit Return modal (Used, Returned, Wastage, Notes).

| ID | Area | Case | Result |
|---|---|---|---|
| J01–J04 | Return rules (API) | Negative refused; total above issued refused; viewer 403; company B 404 | Pass |
| J05 | Stock | Returning 3 kg puts 3 kg back in stock | Pass |
| J06–J07 | Stock | Lowering the return to 1 kg, then 0, takes the stock back out | **Fail** (D-132: stock stayed 3 kg higher) |
| J08 | Return | A value cleared in the form is cleared | **Fail** (D-133: wastage stayed 1) |
| J09 | Return | A 2,001-character note | Pass |
| J10–J12 | Page | Header, lot, warehouse; issue date readable; lot links to the lot | Header Pass; date and link **Fail** (D-134) |
| J13 | Page | The material's SKU is shown | **Fail** (D-134) |
| J14–J17 | Modal | Escape closes; a total above issued blocks Save with a message; a server refusal names the field; Save updates the table | Pass |
| J18–J19 | Load | Unknown slip; company B opening A's slip | **Fail** (D-134: "could not be loaded" after three retries, not "not found") |
| J20 | Viewer | Slip loads with no Record Return | Pass |

### 11.23 `/production/outputs` Production Output list (tested 16 Dec 2026)

**Elements:** table (Output No., Lot No., Product, Warehouse, Date, Qty, Rejected, Total Cost); a row opens the output. Output is recorded from the lot page. **Test data:** QA Co A outputs OUT00001–OUT00006, two lots × three SKUs. **Harness:** `qa-evidence/harness/outputs.mjs`, which covers this page and the next.

| ID | Area | Case | Result |
|---|---|---|---|
| K01–K03 | API | page 0; page size 0; page size −5 | Same root cause as D-128 (the fix was already live when this ran: 422) |
| K04–K06 | Isolation | Company B: list excludes A's outputs; A's output 404; viewer can open | Pass |
| K07 | List | Every output listed | Pass (6). Same first-50 limit as D-129. |
| K08 | List | Each line's SKU shown | **Fail** (D-135: the three lines of a lot all read "QA Output Tee") |
| K09–K12 | List | Dates readable; search; sort; count | **Fail** (D-131) |
| K13 | List | Description matches the page | **Fail** (D-135: says "Record finished goods… per lot and stage", but nothing is recorded here) |
| K14 | List | A failed load says so | **Fail** (D-130) |

### 11.24 `/production/outputs/[id]` Production Output (tested 16 Dec 2026)

| ID | Area | Case | Result |
|---|---|---|---|
| L01 | Page | Number, lot, product | Pass |
| L02–L04 | Page | SKU shown; date readable; lot links to the lot | **Fail** (D-136) |
| L05 | Page | Unit cost shows paise | Pass for the QA data (₹200.00). By review, ₹15.80 shows as ₹16 (D-136). |
| L06–L07 | Load | Unknown output; company B opening A's output | **Fail** (D-136: "could not be loaded", not "not found") |
| L08 | Viewer | Loads | Pass |

### 11.25 `/production/dashboard` Production Progress Dashboard (tested 16 Dec 2026)

**Elements:** lots-by-status chips; 12 total cards; lot-wise table (13 columns); a row opens the lot. **Harness:** `qa-evidence/harness/prod-dashboard.mjs`. The API took 293 ms for QA Co A's 17 lots.

| ID | Area | Case | Result |
|---|---|---|---|
| M01–M04 | Data | Company B sees none of A's lots; rows = every lot that isn't cancelled; totals add up; viewer can see it | Pass |
| M05 | Data | Cost variance of a lot with no actual cost | **Fail** (D-137: 10 QA lots show their whole plan, e.g. ₹820, as under plan) |
| M06–M07 | Page | Every lot row; no "0.0000" quantities | Pass |
| M08 | Page | Money cards show ₹ | **Fail** (D-138) |
| M09 | Page | Card label matches what it counts | By review **Fail** (D-138: "Active Lots" also counts completed lots) |
| M10–M11 | Page | Columns sort; search | **Fail** (D-138: 1 of 13 sortable; no search) |
| M12 | Page | A row opens the lot | Pass |
| M13 | Page | A failed load says so | **Fail** (D-138: "No active production lots") |

**Defects, pages 21–25:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-128 | Medium | Lots, slips and outputs list APIs | Bad paging refused | page 0 or a page size of 0 or less gave a server error; any page size was accepted | `page` and `page_size` are plain integers, so a negative OFFSET or LIMIT reaches Postgres | page ≥ 1, page size 1–200 (422 otherwise) |
| D-129 | Medium | Slips and outputs lists; the lot page | Every row shown | Only the first 50 are asked for. The lot page asked for 50 slips and 50 outputs per lot, and a lot records one output per SKU. | Default page size, no paging | Fetch every page (200 at a time). The lot page asks for 200 per lot. |
| D-130 | Medium | Slips and outputs lists | A failed load says so | "No records found." | `isError` not used | Error with Try again; empty text per case |
| D-131 | Low | Slips and outputs lists | Search, sort, count, readable dates | None; dates as 2026-12-16 | Not built | Search box, every column sortable, count, "16 Dec 2026" |
| D-132 | High | Slip: Record Return | Lowering a return takes the difference back out of stock | Stock stays at the higher figure. A return of 3 kg lowered to 0 left 3 kg of fabric in stock that isn't there. | `record_mis_item_return` posts a receipt when the return goes up, and nothing when it goes down | Issue the difference back out of the batch it went into. If that stock has since been used, refuse with a message. |
| D-133 | Medium | Slip: Record Return | A cleared value is cleared | The old value stays | The service reads an empty (null) value as "no change"; the form sends null for an empty box | A field sent empty clears it; a field left out keeps its value |
| D-134 | Low | Slip page | Not-found state, readable date, lot link, SKU, exact cost | "Could not be loaded" after three retries; raw date; lot not linked; no SKU; unit cost rounded to whole rupees | No status check or retry rule; raw values; `formatIndianFull` rounds | "Slip not found" / "No access" / error with Try again; "16 Dec 2026"; lot link; SKU under the name; unit cost with paise |
| D-135 | Medium | Outputs list | Each line identifiable | The SKU (size/colour) isn't shown, so a lot's lines look the same. The description says output is recorded here. | Column shows the product name only | Product / SKU column; description points to the lot page |
| D-136 | Low | Output page | As D-134 | As D-134, and no SKU | As D-134 | As D-134; also "Entered by hand" when the cost was typed in |
| D-137 | Medium | Dashboard | Variance only where there's an actual cost to compare | A lot with no actual cost shows its whole planned cost as under plan, and the total variance includes it | Variance = planned − actual, with actual 0 | No variance (—) until an actual cost is recorded; the total covers costed lots only, labelled so |
| D-138 | Low | Dashboard | Clear money, labels and states | No ₹ on money; "Active Lots" counts completed lots; 1 sortable column; no search; a failed load reads "No active production lots" | Plain numbers; label; not built; `isError` not used | ₹ everywhere; "Lots (not cancelled)"; every column sortable; search; error with Try again |

**Test data:**
- QA Co A slips MIS00005–MIS00009 on LOT/26/0013 (QA-FAB-001).
- The first run (before D-132 was fixed) lowered a 3 kg return on MIS00006 to 0. QA-FAB-001 stock in Fabric Store is overstated by 3 kg as a result.

### 11.26 Page 26: `/sales` (Sales hub)

**Elements:** a B2B workflow strip and module cards. The Sales menu lists 7 B2B pages. **Harness:** `qa-evidence/harness/sales-hub.mjs`.

| ID | Area | Case | Result |
|---|---|---|---|
| H01 | Page | The hub links every B2B page in the Sales menu | **Fail** (D-139: Customers, Returns and Price Lists have no card) |
| H02 | Page | Each link opens | Pass |
| H03 | Page | No console errors | **Fail** (D-139: missing React key in the workflow strip) |
| H04 | Access | A user without sales access is sent away | Pass (the viewer is redirected to `/dashboard`) |

### 11.27–11.28 Pages 27–28: `/sales/price-lists` and `/sales/price-lists/[id]`

**Elements:**
- The list page has expandable lists showing their prices, New / Edit / Delete list, and Add / Edit / Delete price.
- The Add Price modal has three dropdowns: product (search by name or SKU), variant (depends on the product) and customer.
- The detail page shows a list's prices.

**Harness:** `qa-evidence/harness/price-lists.mjs`.

**Dropdowns:**
- **Product:** the list holds exactly the company's 51 products, none of company B's, and can be searched by SKU.
- **Variant:** shows only the chosen product's 9 variants.
- **Customer:** empty, because QA Co A has no customers.

| ID | Area | Case | Result |
|---|---|---|---|
| L01 | API | Blank name refused | Pass |
| L02 | API | Name over 200 characters | **Fail** (D-140: 500) |
| L03 | API | Valid-to before valid-from | **Fail** (D-140: saved) |
| L04 | API | Two lists marked default | **Fail** (D-141: both saved as default) |
| L05 | API | Duplicate list name | **Fail** (D-141: 500) |
| L06–L12 | API | Price item: negative or zero price, discount over 100% or below 0, negative min qty, min above max, reversed dates | **Fail** (D-142: all saved) |
| L13 | API | Price item with another product's variant | **Fail** (D-142: saved) |
| L14 | API | Price item for another company's product | Pass (404) |
| L15 | API | Edit a price to a negative value | **Fail** (D-142: saved) |
| L16 | API | Clearing max qty and variant on edit | Pass |
| L17–L21 | Isolation | Company B can't read, edit or delete A's lists or prices, and sees no price history for A's products | Pass |
| L22 | Page | Edit and Delete icon buttons labelled | **Fail** (D-143) |
| L23 | Page | Valid markup | **Fail** (D-143: 9 buttons nested inside the list header button) |
| L24 | Page | Price shown with paise | Pass after D-142 (the first run showed the −3 it had saved) |
| L25 | Page | A refused save or delete says why | **Fail** (D-144: a list delete closes with no message; the forms show a generic error) |
| L26 | Page | Deleting a price asks first | **Fail** (D-144: deletes at once) |
| L27 | Page | Failed load says so, with Try again | **Fail** (D-144: an empty list) |
| L28 | Detail | Unknown list or another company's list | **Fail** (D-145: "could not be loaded" after three retries) |

**Defects, pages 26–28:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-139 | Low | Sales hub | Every B2B page reachable; no console errors | No Customers, Returns or Price Lists cards; React key warning | Cards written before those pages existed; strip items rendered in a fragment with no key | Add the three cards and a "Return (if any)" workflow step; key the fragment |
| D-140 | Medium | Price list API | Bad list values refused | Name over 200 → 500; reversed dates saved | No length or date checks in `PriceListCreate` / `Update` | Name 1–200, trimmed; valid-to can't be before valid-from (also on a partial update) |
| D-141 | Medium | Price list API | One default list; names unique | Several defaults; a duplicate name → 500 | No check; the unique index error isn't caught | Setting a default clears the others; a duplicate name (any case) is a 409 that names it |
| D-142 | High | Price item API | Prices can't be nonsense | Negative or zero prices, discounts over 100% or below 0, negative or reversed quantities, reversed dates and another product's variant all saved, and changed customer prices | No limits on `PriceListItemCreate` / `Update`; the variant and customer aren't checked | Price > 0, discount 0–100, min ≥ 0, max ≥ min, date order; the variant must belong to the product; the customer must be the company's; required fields can't be cleared on edit |
| D-143 | Low | Price lists page | Labelled buttons, valid markup | Icon buttons have no name; Edit/Delete sit inside the header button | Header built as one big button | Header is a div with its own labelled expand button; Edit/Delete labelled |
| D-144 | Medium | Price lists page | Refusals and failures explained; deletes confirmed | A refused list delete closes silently; the forms show "Failed to save"; a price is deleted at once; a failed load looks empty | Errors not read with the shared parser; no confirm; `isError` not used | Shared `parseApiError`; the delete modal stays open with the reason; a Yes/No confirm on prices; error states with Try again; client checks block bad values before saving |
| D-145 | Low | Price list detail | Not-found state; exact price | Retries 3 times, then "could not be loaded"; prices rounded | No retry rule; `formatIndianFull` rounds | No retry on 403/404/422; "Price list not found" / no access; price with paise; Back labelled |

**Open decision (not a defect, not changed):**
- The "Default" flag has no effect on pricing. `PricingService` uses only the customer's assigned list, then the product's wholesale price.
- Making the default list the fallback for customers with no list would change prices on live sales. That is a business decision for the owner.
- For now, the form explains that a customer gets a list's prices only once the list is assigned to them.

### 11.29–11.30 Pages 55–56: `/sales/quotations` and `/sales/quotations/[id]`

**Elements:**
- **List:** status tabs (All, Draft, Sent, Approved, Converted, Rejected), the table, and New Quotation.
- **New Quotation modal:**
  - a customer dropdown with add-new;
  - dates and an intrastate tick;
  - lines with product and unit dropdowns, qty, price, GST and HSN;
  - notes.
- **Detail:** the facts and a PDF preview.

**Harness:** `qa-evidence/harness/quotations.mjs`. It creates "QA Cust …" customers in QA Co A and B.

**Dropdowns:**
- **Customer:** A's customers only, never B's; search works; add-new is offered.
- **Product:** the company's products; search by SKU works.
- **Unit:** every unit.
- **Variant:** missing (D-151).

| ID | Area | Case | Result |
|---|---|---|---|
| Q01 | API | No lines refused | Pass (400) |
| Q02–Q08 | API | Line with zero or negative qty, negative price, discount 150% or −1%, GST 150% or −5% | **Fail** (D-147: all saved) |
| Q09 | API | Line with another product's variant | **Fail** (D-147: saved) |
| Q10 | API | HSN over 8 characters | **Fail** (D-147: 500) |
| Q11–Q12 | API | Another company's product or customer | Pass (404) |
| Q13 | API | Valid until before the quotation date, on create and on edit | **Fail** (D-147: saved) |
| Q14–Q17 | API | Totals (3 × ₹100 + 5% = ₹315), SKU on lines, IGST when interstate, unique numbers | Pass |
| Q18 | API | page 0, page size 0, page size 5000 | **Fail** (D-149: 500, 500, accepted) |
| Q19 | API | Send; sending twice | Pass, but the second send is a 400 "not found or already sent" (D-149) |
| Q20 | API | Mark as rejected (the list has a Rejected tab) | **Fail** (D-148: no endpoint) |
| Q21 | API | Approve | Pass |
| Q22 | API | Convert to a sales order | **Fail** (D-146: 500 every time) |
| Q23 | API | Unknown quotation | **Fail** (D-149: 400, not 404) |
| Q24–Q28 | Isolation | Company B can't read, send, approve or convert A's quotations, and its list excludes them; a user without sales access gets 403 | Pass |
| Q29 | List | Readable dates | **Fail** (D-150: 2027-01-15) |
| Q30 | List | Search | **Fail** (D-150: none) |
| Q31 | List | Every quotation reachable | **Fail** (D-150: only the first 50 are fetched, with no pager) |
| Q32 | List | Failed load says so | **Fail** (D-150: "No quotations found") |
| Q33 | Modal | Close and remove-line buttons labelled; Escape closes | **Fail** (D-151) |
| Q34 | Modal | Variant and discount per line | **Fail** (D-151: neither offered, though the API takes both) |
| Q35 | Modal | A bad quantity is blocked or explained | **Fail** (D-151: only the browser's own tooltip; server refusals read "Failed to create quotation") |
| Q36 | Detail | Lines listed with SKU | **Fail** (D-148: PDF preview only) |
| Q37 | Detail | Send, Approve, Convert actions | **Fail** (D-148: none) |
| Q38 | Detail | Unknown quotation or another company's quotation | **Fail** (D-152: "could not be loaded" after three retries) |
| Q39 | Detail | Back labelled | **Fail** (D-152) |

**Defects, pages 55–56:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-146 | High | Quotation API: convert | A quotation becomes a sales order | Every convert fails with a server error, so no quotation can ever become an order | `convert_quotation_to_so` builds the order's lines from ad-hoc objects, and `SalesOrderCreate` rejects them. The tax type also defaulted to intrastate whatever the quotation used. | Build real `SOItemCreate` lines in quotation order. Keep the quotation's tax type (IGST → interstate) unless the caller says otherwise. The order date can't be before the quotation date, and expected delivery can't be before the order date. |
| D-147 | High | Quotation API: create, edit | Lines and dates can't be nonsense | Zero or negative qty, negative price, discounts and GST outside 0–100%, another product's variant and reversed dates all saved. HSN over 8 characters → 500. | No limits in `QuotationItemCreate` / `QuotationCreate`; the variant isn't checked; the HSN column is 8 characters | qty > 0, price ≥ 0, discount and GST 0–100, HSN ≤ 8, description ≤ 500, at least one line; the variant must be the product's; valid until can't be before the date (also on edit) |
| D-148 | Medium | Quotation detail | A quotation can be sent, approved, rejected, edited and converted from the app, and its lines seen | None of it is in the UI. The list has a Rejected tab but nothing can reject. The detail page is a PDF preview only. | Actions never built; no reject endpoint | Detail page: lines table with SKU and tax summary; Edit (valid until, notes, terms), Mark as Sent, Approve, Reject (asks first), Convert to Order (order date, expected delivery; opens the new order), View Sales Order once converted; each by permission and status. New `POST /quotations/{id}/reject`. |
| D-149 | Medium | Quotation API | Clear errors | An unknown quotation is a 400 "not found or …"; a wrong state reads the same way; page 0 or size 0 → 500; any page size accepted | One `None` result for both cases; plain integer paging | 404 "Quotation not found"; 409 "Quotation QT… is sent, so it can't be …. Only a … quotation can be."; page ≥ 1, page size 1–200 |
| D-150 | Medium | Quotations list | Every row, readable and findable; failures shown | First 50 only, with no pager; raw dates; no search; 2 sortable columns; a failed load reads "No quotations found" | Single page request; raw values; `isError` not used | Fetch every page; dates "16 Dec 2026"; search by number, customer or status; every column sortable; counts on the status tabs; error with Try again; empty text per case |
| D-151 | Medium | New Quotation | The form can say everything the API takes, and explains refusals | No variant or discount; "Failed to create quotation" for every refusal; unlabelled close/remove; Escape does nothing; no running total; price suggested for today and qty 1; HSN and GST not taken from the product; only 200 customers and products | Form built before those fields; error read from `detail` only; custom overlay | Variant and Disc % per line; shared `parseApiError`; client checks with a message; `ModalShell` (Escape); labelled buttons; taxable/tax/total preview; price suggested for the line's variant, qty and the quotation date; unit, HSN and GST filled from the product; every customer and product loaded; opens the new quotation on save |
| D-152 | Low | Every document page (quotation, order, challan, invoice, return, PO, GRN, payments, notes) | Not-found state; labelled Back | "This record could not be loaded" after three retries; Back unlabelled | Shared `PdfDocumentPage` has no status-aware error; no retry rule | `PdfDocumentPage` takes the error status: "Quotation not found" / no access / the server's reason with Try again; `backLabel`. New shared `retryUnlessClientError` and `errorStatus` helpers. Quotation page uses them now; the other document pages follow as they are tested. |

### 11.31–11.32 Pages 57–58: `/sales/orders` and `/sales/orders/[id]`

**Elements:**
- **List:** status tabs (All, Confirmed, Processing, Partial, Completed, Cancelled), the table, and New Order.
- **New Sales Order modal:** the customer, dates, intrastate, the buyer's PO (number, quantity, tolerance), lines with a stock check, and notes.
- **Detail:** the facts and a PDF preview.

**Harness:** `qa-evidence/harness/orders.mjs`. It creates "QA SO Cust …" customers.

**Dropdowns:** the customer, product and unit dropdowns behave as on quotations (Pass). There is no variant dropdown (D-156).

| ID | Area | Case | Result |
|---|---|---|---|
| S01 | API | No lines refused | Pass (400) |
| S02–S09 | API | Line limits as on quotations: qty, price, discount, GST, another product's variant | **Fail** (D-153: all saved) |
| S10 | API | HSN over 8 characters; buyer PO number over 100 | **Fail** (D-153: 500) |
| S11 | API | Expected delivery before the order date; negative PO quantity; tolerance below 0 or over 100% | **Fail** (D-153: saved) |
| S12 | API | Order outside the PO tolerance | Pass (422 with the allowed range) |
| S13–S15 | API | Totals, SKU on lines, IGST when interstate | Pass |
| S16 | API | Paging limits | **Fail** (D-154: 500, 500, accepted) |
| S17 | API | Stock check with a negative quantity | **Fail** (D-154: answered) |
| S18 | API | Another company's product in the stock check | Pass (404) |
| S19 | API | Edit expected delivery or notes | **Fail** (D-154: no endpoint, 405) |
| S20 | API | Cancel; cancelling twice; an unknown order | **Fail** (D-154: second cancel and unknown order both a 400 with the same text) |
| S21–S24 | Isolation | Company B can't read or cancel A's orders, and its list excludes them; a user without sales access gets 403 | Pass |
| S25–S27 | List | Readable dates, search, failed-load message | **Fail** (D-155) |
| S28 | List | Tabs match real statuses | **Fail** (D-155: nothing ever sets "Processing") |
| S29–S33 | Modal | Close and remove buttons labelled; Escape; variant and discount; zero qty explained | **Fail** (D-156) |
| S34 | Modal | Stock check shown for a line | Pass |
| S35 | Detail | Lines with SKU, delivered and pending quantity; buyer PO | **Fail** (D-157) |
| S36 | Detail | Edit, Cancel, start a delivery challan | **Fail** (D-157: none) |
| S37 | Detail | Not found; Back labelled | **Fail** (D-152 on this page) |

**Defects, pages 57–58:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-153 | High | Sales order API: create | Lines and header can't be nonsense | Zero or negative qty, negative price, out-of-range discount and GST, another product's variant, expected delivery before the order date, negative PO quantity, tolerance below 0 or over 100% all saved. HSN over 8 or a PO number over 100 → 500. | No limits on `SOItemCreate` / `SalesOrderCreate`; variant not checked | Same line limits as quotations; at least one line; expected delivery ≥ order date; PO quantity > 0; tolerance 0–100; PO number ≤ 100; notes ≤ 5000; variant must be the product's |
| D-154 | Medium | Sales order API | An order can be edited; clear errors; safe paging | No edit endpoint, though `SalesOrderUpdate` existed unused. Cancel errors are a 400 for an unknown order and for a wrong state alike. Paging 500s. Stock check takes a negative quantity. | Not built; one `None` for both cases; plain integers | `PATCH /sales/orders/{id}` (expected delivery, notes, buyer PO number; not once completed or cancelled; date checked); 404 / 409 naming the status, with "Part of it has been delivered" for a partial order; page ≥ 1, size 1–200; stock-check qty > 0 |
| D-155 | Medium | Sales orders list | Every order, readable, findable; real statuses | First 50 only; raw dates; no search; a failed load reads "No sales orders found"; a "Processing" tab for a status nothing sets | As D-150 | As D-150, plus Buyer PO and Delivered % columns; the Processing tab is removed (the status stays valid on the server) |
| D-156 | Medium | New Sales Order | As D-151 | As D-151; PO quantity and tolerance unchecked; the stock check ignored the variant | Same form pattern as quotations | The shared line editor (`components/sales/sales-lines.tsx`, now used by quotations too); PO checks; the stock check runs for the line's variant |
| D-157 | Medium | Sales order detail | See what is ordered, delivered and pending; act on the order | PDF preview only; no edit, cancel or "deliver this order" | Not built | Lines with Ordered / Delivered / Pending, price, discount, GST and totals; buyer PO and the source quotation; the order's delivery challans; Edit, Cancel Order (asks first) and Create Delivery Challan, which opens the challan form with this order chosen (`/sales/deliveries?order=…`) |

**Noted, not changed:**
- A partly delivered order can't be cancelled, and there is no "close the rest" action, so its undelivered remainder stays committed stock until it is delivered. Whether to add a short-close is a business decision.

### 11.33–11.34 Pages 59–60: `/sales/deliveries` and `/sales/deliveries/[id]`

**Elements:**
- **List:** status tabs, the table with a packing-slip button per row, and New Delivery.
- **New Delivery Challan modal:**
  - sales order, warehouse and purpose dropdowns;
  - transport and packing fields;
  - order lines with available stock, deliver quantity and returnable.
- **Detail:** facts, items, linked returns, PDF.

**Harness:** `qa-evidence/harness/deliveries.mjs`. It creates "QA DC Cust …" orders and delivers QA Co A's QA-Fabric-30s-SJ-R2-Black from Fabric Store.

**Dropdowns:**
- **Sales order:** Fail (D-161).
- **Warehouse:** A's warehouses only (Pass).
- **Purpose:** five fixed options (Pass).

| ID | Area | Case | Result |
|---|---|---|---|
| C01–C02 | API | Zero or negative quantity | **Fail** (D-160: 500) |
| C03 | API | More than pending (5 on a 4-piece line) | **Fail** (D-158: saved; the line reached 9 delivered of 4) |
| C04 | API | A line from another order | **Fail** (D-158: saved; the stock left, and neither order recorded it) |
| C05 | API | Vehicle number over 30 characters; a huge weight | **Fail** (D-160: 500) |
| C06 | API | Negative cartons or weight; a date before the order | **Fail** (D-160: saved) |
| C07 | API | Unknown order | **Fail** (D-160: 400) |
| C08 | API | Stock leaves from the ordered SKU, and the challan line keeps it | **Fail** (D-159: the line's variant is empty) |
| C09 | API | Partial, then completed; nothing more after that | **Fail** (D-158: a completed order took more) |
| C10 | API | A cancelled order can't be delivered | **Fail** (D-158: delivered) |
| C11 | API | Paging limits | **Fail** (D-160) |
| C12–C16 | Isolation | Company B can't read A's challan, deliver against A's order or print A's packing slip, and its list excludes them; a user without sales access gets 403 | Pass |
| C17–C21 | List | Readable dates, search, the order number, a labelled packing-slip button, a failed-load message | **Fail** (D-162) |
| C22 | List | Tabs match real statuses | **Fail** (D-162: Draft, Delivered and Cancelled tabs, but a challan is always "dispatched") |
| C23 | Modal | Close button labelled; Escape closes | **Fail** (D-163) |
| C24 | Modal | A partly delivered order can be picked | **Fail** (D-161: only "confirmed" orders are listed) |
| C25 | Modal | The quantity defaults to what is pending | **Fail** (D-161: the full ordered quantity) |
| C26 | Modal | Available stock is the SKU's | **Fail** (D-161: per product, across variants) |
| C27 | Detail | Link to the order; packing slip; plain quantities; not-found state; Back labelled | **Fail** (D-164) |

**Defects, pages 59–60:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-158 | High | Delivery API | A challan takes out only what its open order still needs | Anything was accepted: 9 pieces delivered on a 4-piece line; another order's line (stock out, no order updated); completed and cancelled orders; a date before the order | `create_delivery` checks nothing. When the line isn't the order's, it silently skips the delivered count but still moves the stock. | Before any stock moves, refuse: an order that isn't confirmed/partial (naming its status); a date before the order; a line that isn't the order's, or whose product differs; more than pending per order line (summed over the challan's lines). |
| D-159 | High | Delivery API and form | The ordered SKU leaves stock, and the challan says which | The form never sends the variant and the server trusts the client's product, variant, unit and price. Stock left FIFO across any of the product's variants, and the line shows no size/colour. | Lines built from client values | Product, variant and unit come from the order line. The price is the order line's unless one is sent. The form sends the variant. |
| D-160 | Medium | Delivery API | Bad values refused cleanly | Zero or negative qty, a long vehicle number or a huge weight → 500; negative cartons or weights saved; unknown order 400; paging 500s | No schema limits; `ValueError` mapped to 400 | qty > 0; text lengths to the columns; counts and weights ≥ 0 within the column size; at least one line; 404 for an unknown order; page ≥ 1, size 1–200 |
| D-161 | High | New Delivery Challan | The rest of a partly delivered order can be sent | Partly delivered orders aren't offered (only "confirmed", first 200). Quantities default to the full order, so a second challan would over-deliver. Stock is shown per product, not per SKU. | `status=confirmed` filter; default = ordered qty; balance keyed by product | Offer every confirmed or partial order with something pending (with "n to deliver"); default each line to its pending quantity; 0 leaves a line for later; show Ordered / Delivered / Pending / In stock (for the SKU in that warehouse); block more than pending with a message |
| D-162 | Medium | Delivery challans list | Every challan, findable, with honest filters | First 50; raw dates; no search; no order number; tabs for statuses a challan never has; a failed load looks empty; the packing-slip button is unlabelled and a failure is silent | As D-150; statuses never set | Fetch every page; search (DC, order, customer, LR, vehicle); Order, Purpose and Qty columns; dates; purpose tabs with counts instead of status tabs; error with Try again; labelled packing-slip button that marks a failure |
| D-163 | Low | New Delivery Challan | Standard modal behaviour | No Escape, close unlabelled, "3.0000" quantities, no length limits, a local copy of the error parser | Old overlay | `ModalShell`; labels; plain quantities; maxLength to the columns; shared `parseApiError` plus the shortage figures; opens the new challan after saving |
| D-164 | Low | Delivery challan detail | Not-found state; link to the order; packing slip | As D-152; no order link; packing slip only on the list; "3.0000" | As D-152 | As D-152; order link, packing and weight summary; Packing Slip button with an error message; plain quantities |

**Noted, not changed:**
- A challan can't be cancelled or edited. A wrong challan has to be undone with a sales return.
- Challans stay "dispatched"; there is no proof-of-delivery step.

**Test data:**
- The first run delivered about 16 kg of QA-Fabric-30s-SJ-R2-Black from QA Co A's Fabric Store. That includes the over-deliveries the bug allowed.
- The retest delivered 6 kg more.
- Orders SO00022 onward belong to "QA … Cust" customers.

### 11.35–11.36 Pages 61–62: `/sales/invoices` and `/sales/invoices/[id]`

**Elements:**
- **List:** status tabs (All, Unpaid, Partial, Paid, Cancelled), the table and New Invoice.
- **New Invoice modal:** customer (with add-new), sales order and delivery challan dropdowns; invoice and due dates; notes.
- **Detail:** facts (customer, invoice date, total, balance) and the PDF.

**Harness:** `qa-evidence/harness/invoices.mjs`. It creates "QA INV Cust …" and "QA INV Other …" customers in QA Co A, four orders and three challans (QA-Fabric-30s-SJ-R2-Black from Fabric Store), and invoices them. The first order has a 10% discount and 5% GST, so one piece at ₹200 should bill ₹180 + ₹9 = ₹189.

**Dropdowns:**
- **Customer:** A's customers; search narrows; add-new offered (Pass).
- **Sales order:** Fail (D-170). Every order of every customer, including cancelled and already invoiced ones.
- **Delivery challan:** Fail (D-170). Every challan, including ones already invoiced; picking one doesn't fill in its customer or order.

| ID | Area | Case | Result |
|---|---|---|---|
| I01 | API | Invoice a challan: qty × order price, less discount, plus GST (₹189) | Pass |
| I02 | API | The same challan invoiced twice | **Fail** (D-165: saved again) |
| I03 | API | A whole order invoiced twice; an order whose challans are invoiced, invoiced whole | **Fail** (D-165: both saved, billing the goods twice) |
| I04 | API | Customer differs from the challan's or the order's | **Fail** (D-166: saved to the other customer) |
| I05 | API | A challan from another order than the one chosen | **Fail** (D-166: saved) |
| I06 | API | Challan only: the invoice records its order | **Fail** (D-166: order left empty) |
| I07 | API | Neither challan nor order | **Fail** (D-167: a ₹0 invoice saved) |
| I08 | API | Unknown challan or order | **Fail** (D-167: 500) |
| I09 | API | A cancelled order | **Fail** (D-167: invoiced) |
| I10 | API | Due date before the invoice date; invoice dated before the challan; 6,000-character notes | **Fail** (D-168: saved) |
| I11 | API | Paging limits; an unknown status filter | **Fail** (D-169: page 0 and size 0 give 500; size 5000 and status "bogus" accepted) |
| I12–I17 | Isolation | Company B can't read or print A's invoice, invoice A's challan, or see A's invoices; a user without sales access gets 403; the PDF renders | Pass |
| I18–I22 | List | Readable dates, search, order/challan reference, tab counts, a failed-load message with Try again | **Fail** (D-171) |
| I23 | List | Every invoice reachable | Pass only because there are 28; the list loads the first 50 and has no pager (D-171) |
| I24–I28 | Modal | Order and challan lists follow the customer and leave out closed or invoiced ones; picking a challan fills in its order; the amount is shown before saving | **Fail** (D-170) |
| I29 | Modal | Close button labelled; Escape closes; the server's reason shown on a failed save | **Fail** (D-172: "Failed to create invoice" for every refusal) |
| I30 | Detail | Number, customer, total | Pass |
| I31 | Detail | Due date, tax split, paid, links to the order and challan, Back labelled, not-found state | **Fail** (D-173) |
| I32 | PDF | Lines of a challan invoice add up to the taxable amount | **Fail** (D-174: the line shows ₹200 before the 10% discount; taxable is ₹180) |

**Defects, pages 61–62:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-165 | High | Invoice API | Goods are billed once | A challan could be invoiced any number of times. A whole order could be invoiced twice, or on top of invoices for its challans. | `create_invoice_from_delivery` never looks for earlier invoices | Refuse a challan that is already on an invoice, and an order that is already invoiced whole. Refuse a whole-order invoice when any of its challans is invoiced, and a challan invoice when its order is invoiced whole. Each message names the invoice. Lock the order row so two saves at once can't both pass. |
| D-166 | High | Invoice API | The invoice's customer and order are the challan's | The customer, order and challan were taken as sent, so an invoice could bill another customer for a challan, or join a challan to an unrelated order. A challan-only invoice had no order. | Body values stored as sent | Customer must be the challan's (or order's); the challan must belong to the order chosen; a challan invoice always records its order. |
| D-167 | Medium | Invoice API | Every invoice bills something real | Neither challan nor order → ₹0 invoice; unknown ids → 500 (foreign key); a cancelled order could be invoiced | Lookups that miss are skipped; no status check | Require a challan or an order; 404 for unknown ones; refuse a cancelled order (or a draft). |
| D-168 | Medium | Invoice API | Sensible dates and lengths | Due date before the invoice date and an invoice dated before its challan were saved; notes had no limit | `InvoiceCreate` has no checks | Due date ≥ invoice date; invoice date ≥ the challan's date (or the order's); notes ≤ 5,000 characters. |
| D-169 | Low | Invoice API | Bad list parameters refused cleanly | page 0 or size 0 → 500; size 5000 and an unknown status accepted | Plain ints and strings | page ≥ 1, size 1–200, status one of unpaid/partial/paid/cancelled. |
| D-170 | High | New Invoice | The form leads to a correct invoice | Order and challan lists show everything, for every customer, including cancelled orders and invoiced challans. Picking a challan doesn't fill in the customer or order. Nothing shows what will be billed. | Unfiltered lists, independent fields | Pick the challan (or a whole order); it fills in the customer and order. Lists follow the customer and leave out invoiced challans, and cancelled or invoiced orders. Show the amount (taxable, GST, total) before saving. |
| D-171 | Medium | Invoices list | Every invoice, findable | First 50 with no pager; raw dates; no search; no order or challan column; tabs without counts; a failed load looks empty | Server page of 50; no error state | Fetch every page; search (number, customer, order, challan); Order, Challan and Due columns with readable dates; overdue balances marked; tabs with counts; error with Try again. |
| D-172 | Medium | New Invoice | Standard modal behaviour and honest errors | No Escape; close unlabelled; every refusal reads "Failed to create invoice"; stays on the list after saving | Old overlay; reads `detail` only | `ModalShell`; shared `parseApiError`; open the new invoice after saving. |
| D-173 | Low | Invoice detail | The facts a buyer asks about | No due date, tax split or paid amount; no link to the order or challan; generic error for an unknown invoice; Back unlabelled | As D-152 | Not-found state; Back label; due date, taxable, GST, paid and balance; links to the order and challan. |
| D-174 | Medium | Invoice PDF | Lines add up to the total | For a challan invoice the lines show the challan's undiscounted value and no HSN, so ₹200 sits above a ₹180 taxable | Lines come from the challan, which doesn't carry the order line's discount or HSN | Take the discount and HSN from the order line, and show each line's amount after discount. |

**Noted, not changed:**
- An invoice can't be edited or cancelled. The list's Cancelled tab, which nothing could fill, was replaced by Overdue. A wrong invoice needs a credit note (Finance).
- Any challan purpose can be invoiced, including branch transfers and job-work returns. Whether those should be refused is a business decision.
- Payments are recorded in Finance; they are tested there.

**Test data:**
- The two first-pass runs saved 28 invoices (INV00001–INV00028) for "QA INV …" customers, including the duplicates, ₹0 and wrong-customer invoices the bugs allowed. None had payments or credit notes. They were deleted from QA Co A's local data after the fix.
- Orders SO00036 onward and challans DC00013 onward belong to those customers. The retest runs left INV00029 onward.

### 11.37–11.38 Pages 63–64: `/sales/returns` and `/sales/returns/[id]`

**Elements:**
- **List:** the table with a print button per row, and New Return.
- **New Sales Return modal:** delivery challan dropdown, return date, reason; the challan's lines with return quantity and disposition; notes.
- **Detail:** facts (customer, date, reason), items, PDF.

**Harness:** `qa-evidence/harness/returns.mjs`. It creates "QA SR Cust …" and "QA SR Other …" customers in QA Co A, one order and four challans of QA-Fabric-30s-SJ-R2-Black from Fabric Store (one marked non-returnable), and returns pieces against them. Refusals are tried on their own challan, so one bug doesn't hide the next check.

**Dropdowns:**
- **Delivery challan:** Fail (D-179). Every challan (first 200), including non-returnable and fully returned ones.
- **Disposition:** Fail (D-179). A native `<select>`, against the app's dropdown rule.

| ID | Area | Case | Result |
|---|---|---|---|
| R01 | API | Zero, negative, more than delivered (4 of 3) | **Fail** (D-175: all three saved; the −1 return took a piece out of stock and let the 4 through) |
| R02 | API | A line from another challan | **Fail** (D-176: saved against the wrong challan) |
| R03 | API | A bad disposition; a non-returnable line; two lines adding up past what was delivered | Pass |
| R04 | API | A customer other than the challan's; a date before the challan; a 600-character reason; 6,000-character notes | **Fail** (D-176, D-177). The run refused them only because the line was already used up by R01; the service has no check for any of them. |
| R05 | API | No lines | **Fail** (D-177: 400 instead of 422) |
| R06 | API | Unknown challan | **Fail** (D-177: 500) |
| R07 | API | A return sent without the variant, as the form sends it | **Fail** (D-176: stock came back to the plain product, not the delivered SKU; the line has no SKU) |
| R08 | API | Only what is left can be returned; the challan shows what was returned | Pass |
| R09 | API | Paging limits; the challan number on each return | **Fail** (D-177) |
| R10–R14 | Isolation | Company B can't read or print A's return, or return against A's challan; B's list excludes A's; a user without sales access gets 403 | Pass |
| R15–R18 | List | Readable dates, search, the challan number, a failed-load message with Try again | **Fail** (D-178) |
| R19 | List | Every return reachable | Pass only because there are 9; the list loads the first 50 with no pager (D-178) |
| R20 | Modal | Close button labelled; non-returnable challans left out | **Fail** (D-179) |
| R21 | Modal | Lines show the SKU | Pass |
| R22 | Modal | Delivered / returned / left; plain quantities; a searchable disposition dropdown; more than is left blocked | **Fail** (D-179: "3.0000", native select, nothing blocked) |
| R23 | Modal | A field error from the server | **Fail** (D-179: the form crashes — the error list is rendered as text) |

**Defects, pages 63–64:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-175 | High | Return API | Only real quantities come back | Zero, negative and over-quantity returns saved. A −1 "usable stock" return took a piece out of stock, and the negative count then let 4 of 3 through. | No `quantity > 0` check; the "already returned" sum counts the negative line | `quantity > 0` (and within the column size) in the schema; the per-line remaining check then holds. |
| D-176 | High | Return API and form | A return takes back exactly what its challan sent, to the same SKU | A line from another challan was accepted. Product, variant and unit are taken as sent: the form never sends the variant, so stock comes back as the plain product (no size/colour), and nothing stops a different product being booked in. The customer and date aren't checked against the challan. | Lines built from client values; no link check | A challan return's lines must be that challan's; product, variant and unit come from the challan line; the customer must be the challan's; the date can't be before the challan. A return with no challan still needs a product, quantity and (to restock) warehouse. |
| D-177 | Medium | Return API | Bad requests refused cleanly | No lines → 400; unknown challan → 500; reason and notes unlimited; paging 500s; no challan number on the list | Plain checks; `ValueError`/FK errors unhandled | `items` min 1 (422); 404 for an unknown challan; reason ≤ 500, notes ≤ 5,000; page ≥ 1, size 1–200; return `delivery_number`. |
| D-178 | Medium | Sales returns list | Every return, findable | First 50 with no pager; raw dates; no search; no challan or quantity; a failed load looks empty; the print button has only a tooltip and fails silently; status is always "completed" | As D-162 | Fetch every page; search (return, customer, challan, reason); Challan, Qty and Disposition columns; dates; error with Try again; labelled PDF button that reports a failure. |
| D-179 | High | New Sales Return | A form that leads to a correct return | A field error from the server crashes the form. Disposition is a native select. Every challan is offered (first 200), including non-returnable and fully returned ones. "3.0000" quantities; nothing stops more than is left; Close unlabelled, no Escape; stays on the list after saving. | Old overlay; error read as `detail` and rendered raw | `ModalShell`; shared `parseApiError`; `SearchableSelect` for disposition; offer only challans with something left to return; Delivered / Returned / Left columns with plain numbers; block more than is left with a reason; send the variant; open the new return after saving. |
| D-180 | Low | Sales return detail | Not-found state; link to the challan; readable numbers | As D-152; no challan link; "1.0000" and raw costs | As D-152 | Not-found state, Back label, challan link, plain quantities and ₹ costs. |

**Noted, not changed:**
- A return doesn't reduce the invoice or raise a credit note; that is done in Finance.
- A return doesn't change the sales order's delivered quantity.
- A return can't be edited or cancelled.

**Test data (local QA Co A only):**
- SR00001–SR00006: the zero, −1 and 4-of-3 returns from the two first-pass runs. Each run's three net to +3 against a 3-piece challan, so the SKU's stock total is right.
- SR00007: a return filed on one challan using another challan's line.
- SR00008: 1 kg booked back to the plain "QA Fabric 30s SJ R2" product instead of the Black SKU, as the old form would.
- They were left in place because each is tied to stock-ledger rows; editing the ledger by hand would risk the FIFO layers. They can be ignored or reversed through the app later.

### 11.39 Page 65: `/finance`

**Harness:** `qa-evidence/harness/finance-hub.mjs`.

| ID | Area | Case | Result |
|---|---|---|---|
| F01 | Page | The hub links every page in the Finance menu | Pass |
| F02 | Page | Each link opens its page | Pass |
| F03 | Page | No console errors | Pass |
| F04 | Access | A user without finance access is sent away | Pass (redirected to `/dashboard`) |

No defects. The GST card says "GST Register" and the page is titled "GST Summary"; that is checked with page 74.

### 11.40–11.41 Pages 66–67: `/finance/payments` and `/finance/payments/[id]`

**Elements:**
- **List:** the receipts table. There is no button to record a receipt.
- **Detail:** facts (customer, date, mode, amount) and the PDF.

**Harness:** `qa-evidence/harness/payments.mjs`. It creates "QA PAY Cust …" and "QA PAY Other …" customers in QA Co A, and a ₹210 invoice (1 × ₹200 + 5% GST) per order, then records receipts against them.

| ID | Area | Case | Result |
|---|---|---|---|
| P01 | API | Zero or negative amount | **Fail** (D-182: saved) |
| P02 | API | Allocations above the receipt (₹150 of ₹100); above the invoice's balance (₹250 of ₹210); a negative allocation; the same invoice twice | **Fail** (D-182: all saved. INV00044, a ₹210 invoice, ended at ₹690 paid, balance −₹580, "paid") |
| P03 | API | Another customer's invoice | **Fail** (D-182: saved; the other customer's invoice was marked paid by this customer's money) |
| P04 | API | An invoice that is already paid; a receipt dated before the invoice | **Fail** (D-182: saved) |
| P05 | API | A bad payment mode | Pass |
| P06 | API | Reference over 100 characters; a huge amount; unknown invoice or customer | **Fail** (D-183: 500) |
| P07 | API | 6,000-character notes; paging limits | **Fail** (D-183) |
| P08 | API | Part payment, then one receipt settling two invoices; an advance with nothing allocated | Pass |
| P09 | API | Receipt lines name their invoices | **Fail** (D-184: invoice id only) |
| P10–P15 | Isolation | Company B can't read or print A's receipt or pay A's invoice; B's list excludes A's; a user without finance access gets 403; the PDF renders | Pass |
| P16–P21 | List | Readable dates; "NEFT" not "neft"; search; the invoices settled; any advance; a failed-load message | **Fail** (D-186) |
| P22 | List | A way to record a receipt | **Fail** (D-185: none) |
| P23 | List | Every receipt reachable | Pass only because there are 14; the list loads the first 50 (D-186) |
| P24 | Detail | Links to the invoices settled; Back labelled; not-found state | **Fail** (D-187) |

**Defects, pages 66–67:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-182 | High | Receipt API | Money is applied only to what this customer owes | Anything was applied: zero and negative receipts; more than received; more than an invoice's balance (₹690 on ₹210, balance −₹580); negative amounts; another customer's invoice; a paid invoice; the same invoice twice; a date before the invoice | `create_payment` adds every allocation to the invoice with no checks | Amount > 0; each allocation > 0; no invoice twice; allocations ≤ the amount; each invoice must be this customer's, not cancelled, and dated on or before the receipt; no more than its balance. Lock the invoices while applying. Messages name the invoice: "Invoice INV… has only ₹110.00 left to pay, but ₹250.00 was applied." |
| D-183 | Medium | Receipt API | Bad values refused cleanly | Reference over 100 characters, a huge amount, an unknown invoice or customer → 500; notes unlimited; paging 500s | No schema limits; foreign keys hit the database | Limits to the columns (amount 15,2; reference and bank account ≤ 100; notes ≤ 5,000); 404 for an unknown customer or invoice; paging limits. |
| D-184 | Low | Receipt API | A receipt says what it paid | Lines carry the invoice id only; nothing shows the part not applied | Output built from ids | Each line carries the invoice number; the receipt carries the amount applied and the advance (not applied). |
| D-185 | High | Customer Payments | Receipts can be recorded | No button or form: the page says "Record and track receipts" but only lists them. In the app, no invoice can ever be part paid or paid. | The form was never built | New Receipt: customer, date, amount, mode, reference, bank account, notes. The customer's open invoices (oldest first, with balance) take the amount oldest first, editable per invoice; the rest is shown as an advance. Over-balance and over-amount are blocked with a reason. Opens the new receipt. Works for a finance user without sales access. |
| D-186 | Medium | Customer Payments list | Every receipt, findable and readable | First 50; raw dates; "neft"; no search; no invoices or advance; a failed load looks empty | As D-162 | Fetch every page; search (receipt, customer, reference, invoice); Invoices and Advance columns; dates; mode labels; error with Try again. |
| D-187 | Low | Receipt detail | The invoices it paid | No invoice links; generic error for an unknown receipt; Back unlabelled | As D-152 | Not-found state; Back label; the invoices settled (linked) with amounts; the advance; reference and bank account. |

**Noted, not changed:**
- A receipt can't be edited or cancelled.
- An advance stays on the receipt; there is no step to apply it to a later invoice.

**Test data (local QA Co A only):** the first run's bad receipts left INV00044 at ₹690 paid (balance −₹580) and INV00046 ("QA PAY Other") paid by "QA PAY Cust" money. They are left as evidence; later runs make new invoices.

### 11.42–11.43 Pages 68–69: `/finance/vendor-payments` and `/finance/vendor-payments/[id]`

**Elements:**
- **List:** the payments table, with a raw status badge. There is no button to record a payment.
- **Detail:** facts (vendor, date, mode, amount) and the PDF.

**Harness:** `qa-evidence/harness/vendor-payments.mjs` (built from `payments.mjs`). It creates "QA VP Ven …" and "QA VP Other …" vendors in QA Co A, and direct GRNs of 5 kg QA-FAB-001 at ₹42 (₹210 each) into WH-FAB, then records payments against them.

| ID | Area | Case | Result |
|---|---|---|---|
| VP01 | API | Zero or negative amount | **Fail** (D-188: saved) |
| VP02 | API | Allocations above the payment; above the GRN's balance; a negative allocation; the same GRN twice | **Fail** (D-188: all saved. GRN00002, a ₹210 GRN, ended at ₹910 paid) |
| VP03 | API | Another vendor's GRN | **Fail** (D-188: saved; GRN00004 of "QA VP Other" ended at ₹220 paid) |
| VP04 | API | A GRN that is already paid; a payment dated before the GRN | **Fail** (D-188: saved) |
| VP05 | API | A bad payment mode | Pass |
| VP06 | API | Reference over 100 characters; a huge amount; unknown GRN or vendor | **Fail** (D-189: 500) |
| VP07 | API | 6,000-character notes; paging limits | **Fail** (D-189) |
| VP08 | API | Part payment, then one payment settling two GRNs; an advance with nothing allocated | Pass |
| VP09 | API | Payment lines name their GRNs | **Fail** (D-190: GRN id only) |
| VP10–VP15 | Isolation | Company B can't read or print A's payment or pay A's GRN; B's list excludes A's; a user without finance access gets 403; the PDF renders | Pass |
| VP16–VP21 | List | Readable dates; "NEFT" not "neft"; search; the GRNs settled; any advance; a failed-load message | **Fail** (D-192) |
| VP22 | List | A way to record a payment | **Fail** (D-191: none) |
| VP23 | List | Every payment reachable | Pass only because there are few; the list loads the first 50 (D-192) |
| VP24 | Detail | Links to the GRNs settled; Back labelled; not-found state | **Fail** (D-193) |
| VP25 | Data | What's owed on a GRN, in reports and the AI assistant | **Fail** (D-194: 12 of 35 local GRNs store a ₹0 balance while money is owed) |

**Defects, pages 68–69:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-188 | High | Vendor payment API | Money is applied only to what is owed to this vendor | Anything was applied: zero and negative payments; more than paid; more than a GRN's balance (₹910 on ₹210); negative amounts; another vendor's GRN; a paid GRN; the same GRN twice; a date before the GRN | `create_vendor_payment` adds every allocation to the GRN with no checks (as D-182) | As D-182: amount > 0; each allocation > 0; no GRN twice; allocations ≤ the amount; each GRN must be this vendor's, not cancelled or draft, and dated on or before the payment; no more than its balance. Lock the GRNs while applying. |
| D-189 | Medium | Vendor payment API | Bad values refused cleanly | Reference over 100 characters, a huge amount, an unknown GRN or vendor → 500; notes unlimited; paging 500s | No schema limits; foreign keys hit the database | Column limits; 404 for an unknown vendor or GRN; paging limits. |
| D-190 | Low | Vendor payment API | A payment says what it paid | Lines carry the GRN id only; nothing shows the part not applied | Output built from ids | Each line carries the GRN number; the payment carries the amount applied and the advance. |
| D-191 | High | Vendor Payments | Payments can be recorded | No button or form. In the app, no GRN can ever be part paid or paid. | The form was never built | New Payment, the same form as New Receipt (D-185), with the vendor's unpaid GRNs (number, date, vendor bill number, total, balance). |
| D-192 | Medium | Vendor Payments list | Every payment, findable and readable | First 50; raw dates; "neft"; no search; no GRNs or advance; a failed load looks empty | As D-186 | As D-186, with a GRNs column. |
| D-193 | Low | Payment voucher detail | The GRNs it paid | No GRN links; generic error for an unknown payment; Back unlabelled; mode in capitals ("CHEQUE") | As D-187 | As D-187, linking each GRN. |
| D-194 | High | GRN balance (Purchase summary, GRN register, Payable ageing, AI assistant) | What's owed on a GRN is its total less what's paid | A new GRN stores a ₹0 balance, so it shows nothing owed until a payment touches it; editing a GRN changes its total but not its balance; a GRN can be edited below what's already paid; the vendor summary counts cancelled GRNs | GRN create never set `balance_amount`; GRN edit never updated it; readers trust the stored column | Work out the balance as total − paid everywhere it's read (GRN output, reports, AI tool, open bills), excluding cancelled GRNs. Set it on create and edit too. Refuse an edit that takes a GRN below what's paid. |

**Noted, not changed:**
- A vendor payment can't be edited or cancelled.
- An advance stays on the payment; there is no step to apply it to a later GRN.
- Old GRNs keep a stale stored `balance_amount`. Nothing reads it now, so no data change is needed.

**Test data (local QA Co A only):** the first run's bad payments left GRN00002 at ₹910 paid and GRN00004 ("QA VP Other") at ₹220 paid by "QA VP Ven" money. They are left as evidence; later runs make new GRNs.

### 11.44–11.45 Pages 70–71: `/finance/credit-notes` and `/finance/credit-notes/[id]`

**Elements:**
- **List:** the credit notes table (number, customer, raw date, taxable, total, status). There is no button to issue one.
- **Detail:** facts (customer, date, reason, total) and the PDF.

**Harness:** `qa-evidence/harness/credit-notes.mjs`. It creates "QA CN Cust …" and "QA CN Other …" customers in QA Co A with ₹210 invoices (1 × ₹200 + 5% GST as CGST + SGST), then issues credit notes against them. The base credit note is ₹40 taxable + ₹1 CGST + ₹1 SGST = ₹42.

| ID | Area | Case | Result |
|---|---|---|---|
| CN01 | API | Zero or negative total | **Fail** (D-195: saved) |
| CN02 | API | A total that isn't taxable + GST (₹500 on ₹42 of parts); negative tax; CGST ≠ SGST; IGST on a CGST/SGST invoice | **Fail** (D-195: saved) |
| CN03 | API | More than the invoice's balance (₹420 on ₹210); another customer's invoice; dated before the invoice | **Fail** (D-195: saved) |
| CN04 | API | Reason over 500 characters; 6,000-character notes | **Fail** (D-196: saved) |
| CN05 | API | A huge amount; unknown invoice or customer; paging limits | **Fail** (D-196: 500) |
| CN06 | API | A credit note against an invoice reduces what it owes; open invoices show the reduced balance | **Fail** (D-197: the invoice still owed ₹210) |
| CN07 | API | A receipt can't then take more than what's left | **Fail** (D-197: a ₹200 receipt was taken on an invoice with ₹168 really owed) |
| CN08 | API | A settled invoice can't be credited further | **Fail** (D-195: saved) |
| CN09 | API | A credit note names its invoice | **Fail** (D-198: invoice id only) |
| CN10 | API | A credit note with no invoice (credit on account); the customer ledger shows both | Pass |
| CN11–CN16 | Isolation | Company B can't read or print A's credit note or credit A's invoice; B's list excludes A's; a user without finance access gets 403; the PDF renders | Pass |
| CN17–CN22 | List | Readable dates; search; invoice and reason shown; a failed-load message | **Fail** (D-200) |
| CN23 | List | A way to issue a credit note | **Fail** (D-199: none) |
| CN24 | List | Every credit note reachable | Pass only because there are 14; the list loads the first 50 (D-200) |
| CN25 | Detail | Links to its invoice; reason and GST split; Back labelled; not-found state; the invoice shows its credit | **Fail** (D-201) |

**Defects, pages 70–71:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-195 | High | Credit note API | A credit note adds up, matches its invoice and takes off no more than is owed | Anything was saved: zero and negative notes; a total that isn't taxable + GST; negative tax; CGST ≠ SGST; IGST against a CGST/SGST invoice; ₹420 against a ₹210 invoice; another customer's invoice; a date before the invoice; a credit on a settled invoice. The first run saved CN00001–CN00011 this way. | `create_credit_note` saves the body as sent, with no checks | Total > 0; every amount ≥ 0; total = taxable + GST; IGST or equal CGST + SGST, not both. Against an invoice: this customer's, not cancelled, dated on or before the note, the same kind of GST as the invoice, and no more than it still owes. Lock the invoice while saving. |
| D-196 | Medium | Credit note API | Bad values refused cleanly | Reason and notes unlimited; a huge amount, an unknown invoice or customer → 500; paging 500s | No schema limits; foreign keys hit the database | Column limits (amounts 15,2; reason ≤ 500; notes ≤ 5,000); 404 for an unknown customer or invoice; paging limits. |
| D-197 | High | Credit note → invoice | A credit note against an invoice reduces what the customer owes on it | The invoice still owed ₹210 after a ₹42 credit note. Open invoices, the invoices list, receivables reports and overdue reminders all overstate it, and a receipt could collect the full amount. Only the customer ledger counted the credit. | Nothing links the credit note to the invoice's balance. Receipts work the balance out as total − paid, which can't see a credit. | The credit note takes its total off the invoice's stored balance (status "partial", or "paid" when nothing is left). Receipts and open invoices use the stored balance. The invoice shows its credit notes. |
| D-198 | Low | Credit note API | A credit note says which invoice it's against | Invoice id only | Output built from ids | Each credit note carries `invoice_number`. |
| D-199 | High | Credit Notes | Credit notes can be issued | No button or form | The form was never built | New Credit Note: customer; invoice (optional, only this customer's invoices with something left to pay, with balance); date; reason; taxable amount; GST rate and type (taken from the invoice when there is one); a preview of CGST/SGST or IGST and the total. Over-balance and missing fields are blocked with a reason. Opens the new note. |
| D-200 | Medium | Credit Notes list | Every note, findable and readable | First 50; raw dates; no search; no invoice or reason; a failed load looks empty | As D-162 | Fetch every page; search (note, customer, invoice, reason); Invoice ("On account" when none), Reason, Taxable, GST and Total columns; readable dates; error with Try again. |
| D-201 | Low | Credit note detail | The invoice it credits and how the total is made up | No invoice link; no GST split; generic error for an unknown note; Back unlabelled. The invoice page doesn't show its credits. | As D-187 | Not-found state; Back label; invoice link; taxable, CGST/SGST or IGST, total; reason; notes. The invoice page and PDF show "Credit notes" when there are any. |

**Noted, not changed:**
- A credit note can't be edited or cancelled.
- Credit on account isn't applied to a later invoice; it shows in the customer ledger.
- A sales return doesn't raise a credit note by itself (as noted for page 63).
- A credit note against an invoice that's already paid is refused. Issue it on account to record a refund due.

**Test data (local QA Co A only):** the first run saved CN00001–CN00011 with bad values (zero, negative, totals that don't add up, against another customer's invoice, before the invoice date). They are left as evidence.

### 11.46–11.47 Pages 72–73: `/finance/debit-notes` and `/finance/debit-notes/[id]`

**Elements:**
- **List:** the debit notes table (number, vendor, raw date, total, status). There is no button to raise one.
- **Detail:** facts (vendor, date, reason, total) and the PDF.

**Harness:** `qa-evidence/harness/debit-notes.mjs`. It creates "QA DN Ven …" and "QA DN Other …" vendors in QA Co A with ₹210 GRNs (5 × ₹42), then raises debit notes against them. The base debit note is ₹42.

| ID | Area | Case | Result |
|---|---|---|---|
| DN01 | API | Zero or negative total | **Fail** (D-202: saved) |
| DN02 | API | More than the GRN's balance (₹420 on ₹210); another vendor's GRN; dated before the GRN | **Fail** (D-202: saved) |
| DN03 | API | Reason over 500 characters; 6,000-character notes | **Fail** (D-203: saved) |
| DN04 | API | A huge amount; unknown GRN or vendor; paging limits | **Fail** (D-203: 500; `page_size=5000` accepted) |
| DN05 | API | A debit note against a GRN reduces what is owed on it; open bills and payable ageing show the reduced balance | **Fail** (D-204: the GRN still owed ₹210 everywhere) |
| DN06 | API | A vendor payment can't then take more than what's left; paying the rest settles the GRN | **Fail** (D-204: a ₹200 payment was taken on a GRN with ₹168 really owed; the GRN then showed "partial", ₹10 owed) |
| DN07 | API | A settled GRN can't be debited further | **Fail** (D-202: saved) |
| DN08 | API | A debit note names its GRN | **Fail** (D-205: GRN id only) |
| DN09 | API | A debit note with no GRN (on account); the vendor ledger shows both | Pass |
| DN10–DN15 | Isolation | Company B can't read or print A's debit note or debit A's GRN; B's list excludes A's; a user without finance access gets 403; the PDF renders | Pass |
| DN16–DN20 | List | Readable dates; search; GRN and reason shown; a failed-load message | **Fail** (D-207) |
| DN21 | List | A way to raise a debit note | **Fail** (D-206: none) |
| DN22 | List | Every debit note reachable | Pass only because there are fewer than 50 (D-207) |
| DN23 | Detail | Links to its GRN; reason; Back labelled; not-found state | **Fail** (D-208) |

**Defects, pages 72–73:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-202 | High | Debit note API | A debit note takes off no more than the GRN owes, from the right vendor's GRN | Anything was saved: zero and negative notes; ₹420 against a ₹210 GRN; another vendor's GRN; a date before the GRN; a debit on a settled GRN. The first run saved DN00001–DN00007 this way. | `create_debit_note` saves the body as sent, with no checks | Total > 0. Against a GRN: this vendor's, one that can be paid, dated on or before the note, and no more than it still owes. Lock the GRN while saving. |
| D-203 | Medium | Debit note API | Bad values refused cleanly | Reason and notes unlimited; a huge amount, an unknown GRN or vendor → 500; paging 500s or accepts 5,000 | No schema limits; foreign keys hit the database | Column limits (total 15,2; reason ≤ 500; notes ≤ 5,000); 404 for an unknown vendor or GRN; paging limits. |
| D-204 | High | Debit note → GRN | A debit note against a GRN reduces what is owed to the vendor on it | The GRN still owed ₹210 after a ₹42 debit note: on the GRN, in open bills, payable ageing, the purchase summary and the AI assistant's vendor-outstanding answer. A vendor payment could pay the full amount. Only the vendor ledger counted the debit. | Nothing links the debit note to the GRN. What's owed is worked out as total − paid everywhere (stored GRN balances are stale on older rows, 12 of 35 locally, so they can't be used instead). | Work out what's owed as total − paid − debit notes in one place and use it everywhere: GRN list and detail, open bills, vendor payments (which also set the GRN's status), payable ageing, purchase summary, GRN register and the AI tool. A GRN edit can't take its value below paid + debited. |
| D-205 | Low | Debit note API | A debit note says which GRN it's against | GRN id only | Output built from ids | Each debit note carries `entry_number`. |
| D-206 | High | Debit Notes | Debit notes can be raised | No button or form | The form was never built | New Debit Note: vendor; GRN (optional, only this vendor's GRNs with something left to pay, with balance); date; reason; amount. Over-balance and missing fields are blocked with a reason. Opens the new note. |
| D-207 | Medium | Debit Notes list | Every note, findable and readable | First 50; raw dates; no search; no GRN or reason; a failed load looks empty | As D-162 | Fetch every page; search (note, vendor, GRN, reason); GRN ("On account" when none), Reason and Amount columns; readable dates; error with Try again. |
| D-208 | Low | Debit note detail | The GRN it's against | No GRN link; generic, slow error for an unknown note (retried); Back unlabelled | As D-187 | Not-found state; Back label; GRN link; reason; notes. |

**Noted, not changed:**
- A debit note can't be edited or cancelled.
- A debit note on account isn't applied to a later GRN; it shows in the vendor ledger.
- There is no GST split on a debit note (the model has only a total).
- A purchase return doesn't raise a debit note by itself.

**Test data (local QA Co A only):** the first run saved DN00001–DN00007 with bad values (zero, negative, over the balance, against another vendor's GRN, before the GRN date). They are left as evidence.

### 11.48 Page 74: `/finance/gst`

**Elements:** three cards (Output tax, Input ITC, Net GST payable); two tabs ("GSTR-1 (Output Tax)", "GSTR-2A (Input Tax)"); one table per tab (invoices; GRNs).

**Harness:** `qa-evidence/harness/gst.mjs`. It creates "QA GST Cust …" (GSTIN 33AAAAA0000A1Z5) with a ₹210 invoice (₹200 + 5% as CGST + SGST) and a ₹42 credit note against it (₹40 + ₹1 + ₹1), and "QA GST Ven …" (GSTIN 33BBBBB0000B1Z5) with a PO at 5% GST and a GRN against it of 5 × ₹100.

| ID | Area | Case | Result |
|---|---|---|---|
| GS01 | API | Output register: the invoice with its tax and the customer's GSTIN | Pass |
| GS02 | API | Input register: the GRN with its tax (₹25), the vendor's GSTIN and bill number | **Fail** (D-209: GST ₹0.00; GRN total ₹500) |
| GS03 | API | Credit notes reduce output tax | **Fail** (D-211: not in the GST registers at all) |
| GS04 | API | From after To refused; a bad date refused | **Fail** for From after To (D-212: 200 with an empty list); a bad date is 422 |
| GS05 | API | Rows in date order | Pass only because every row is dated today; the query has no order (D-213) |
| GS06–GS08 | Isolation | B's registers exclude A's invoice and GRN; a user without finance access gets 403 | Pass |
| GS09 | Page | Output tax card is the tax | **Fail** (D-210: ₹11,781.00 shown, the invoices' totals; their tax is ₹561.00) |
| GS10 | Page | Input ITC card is the GST on purchases | **Fail** (D-210: ₹7,270.00 shown, the GRNs' totals; their GST is ₹0.00 because of D-209) |
| GS11 | Page | A period to look at | **Fail** (D-212: all time only, though the page says "monthly breakdown") |
| GS12–GS14 | Page | Readable dates; search; totals row | **Fail** (D-213) |
| GS15 | Page | Every row reachable | Pass (the table pages through all 52) |
| GS16 | Page | Credit notes shown | **Fail** (D-211) |
| GS17 | Page | A way to download the register | **Fail** (D-213: none) |
| GS18 | Page | Input tab lists the GRN | Pass |
| GS19 | Page | Input tab named for what it is | **Fail** (D-213: "GSTR-2A" is the return built from vendors' filings; this is the purchase register) |
| GS20 | Page | A failed load says so, with Try again | **Fail** (D-213: ₹0.00 cards and empty tables) |
| GS21 | Page | A user without finance access | Pass (sent to the dashboard, as on other finance pages) |

**Defects, page 74:**

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-209 | High | GRN → GST and payables | A GRN carries the vendor's GST: the input tax credit, and what's owed to the vendor (their bill is rate + GST) | Every GRN made in the app has ₹0 GST, even against a 5% PO (GRN00023: ₹500, GST ₹0). Locally only the imported GRN/26/0010–0020 carry GST. The GST page's input credit is therefore ₹0, and vendor balances, payments and payable ageing leave out the GST on the bill. | `create_purchase_entry` sets the GRN total to accepted × rate and never works out tax; GRN lines have no GST rate. | GRN lines carry a GST rate: from the PO line, or entered on the line; none when the vendor has no GSTIN (they can't charge GST). IGST or CGST + SGST follows the PO, else the vendor's and company's GSTIN states. The GRN total is taxable + GST; editing a GRN works it out again. The GRN form shows the GST per line and the totals. Existing GRNs are not changed. |
| D-210 | High | GST cards | Output tax, input credit and net payable are tax amounts | The cards add up invoice and GRN totals (taxable + tax), so "Net GST payable" is the difference in sales and purchase values, not tax | The page sums `total_amount` | Cards show CGST + SGST + IGST: output tax less credit-note tax; input credit; net payable (or credit carried forward). |
| D-211 | Medium | GST registers | Credit notes against sales reduce output tax and appear in the register | Not shown or counted | The output query reads invoices only | List credit notes with their GST (as a reduction) for the period and take their tax off output tax. |
| D-212 | Medium | GST period | Tax for a return period (a month) | All time only; From after To gives an empty list | No period control; no date check | A month picker (default this month) with a custom range; the API refuses From after To. |
| D-213 | Medium | GST tables | Registers that can be read, checked and filed | Raw dates; no search; no totals; no order; no download; "GSTR-2A" label; a failed load looks like ₹0.00 | Page built as a plain dump | Date order; readable dates; search (number, party, GSTIN); a totals row; CSV download of the register; "Purchase register (input tax)"; error with Try again. |

**Noted, not changed:**
- Retail sales (POS) aren't in the output register; Retail is deferred.
- Debit notes have no GST split (page 72), so they don't reduce input credit.
- A GRN's value ignores a PO line's discount; that's a separate GRN issue, left as is.

### 11.49 Page 119: `/reports` (Reports hub)

**Elements:** a search box; report cards grouped by category (27 cards: CRM, Sales, Purchasing, Inventory, Production, Finance).

**Harness:** `qa-evidence/harness/reports-hub.mjs` (read-only).

| ID | Area | Case | Result |
|---|---|---|---|
| RH01 | Page | The "N reports" count matches the cards; every card has a title and description | Pass |
| RH02 | Page | Search narrows ("ageing" → 4); no match says so | Pass |
| RH03 | Page | Searching a category name ("finance") finds that category's reports | **Fail** (D-214: only titles and descriptions are searched) |
| RH04 | Page | The search box has an accessible label | **Fail** (D-214) |
| RH05 | Links | Every card opens its report without a not-found page or error | Pass (27 of 27) |
| RH06 | Access | A user without report access isn't shown report cards | Pass (sent to the dashboard) |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-214 | Low | Reports hub search | Search finds reports by category too, and is labelled | "finance" finds only reports with the word in their title or description; the input has no label | The filter reads title and description only; no `aria-label` | Search title, description and category; label the input "Search reports". |

**Noted, not changed:** every report needs only `reports.view`, so someone with report access sees finance and purchase figures without `finance.view` or `purchase.view`. That is how the roles are set up today.

### 11.50 Page 120: `/reports/purchases` (Purchase Report)

**Elements:** a date range (presets and From / To); two cards (Total purchased, Total payable) and a "spend by vendor" chart; the vendor table (vendor, type, GRNs, taxable, CGST, SGST, IGST, total, paid, payable).

**Harness:** `qa-evidence/harness/purchases-report.mjs`. It creates "QA PR Ven …" (with a GSTIN) with a 5% PO and a GRN of 5 × ₹100 (₹525 with GST), a ₹100 payment and a ₹42 debit note.

| ID | Area | Case | Result |
|---|---|---|---|
| PR01 | API | The vendor's GRN count, taxable, GST, total, paid and payable (₹525 − ₹100 − ₹42 = ₹383) | Pass |
| PR02 | API | Debit notes shown, so the columns add up (Total − Paid − Debit notes = Payable) | **Fail** (D-216: no debit-note figure; on screen ₹525 − ₹100 ≠ ₹383) |
| PR03 | API | From after To refused; a bad date refused | **Fail** for From after To (D-217: 200, empty); a bad date is 422 |
| PR04–PR05 | Isolation | B's report excludes A's vendor; no report access → 403 | Pass |
| PR06 | Page | The default period starts on the 1st of this month | **Fail** (D-215: 30 Nov 2026 – 16 Dec 2026) |
| PR07 | Page | The vendor appears; vendor type readable | Pass |
| PR08–PR10 | Page | Search; a totals row; CSV / PDF download | **Fail** (D-218: none, though the hub says every report can be searched and exported) |
| PR11 | Page | A failed load says so, with Try again | **Fail** (D-218: looks like an empty report) |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-215 | Medium | Purchase and Sales reports, GST report; "today" on several forms | Dates in the user's own calendar | The Purchase and Sales reports open on 30 Nov – 16 Dec instead of 1–16 Dec, so the last day of the previous month is counted in "this month". Before 5:30 am in India, "today" on the dashboard, the GST report, lot forms, the GRN form and the PO form is yesterday. | `new Date(...).toISOString().slice(0, 10)` gives the UTC date, which in India is 5½ hours behind | Use the local calendar date (`todayString()` / a local first-of-month) everywhere outside the deferred CRM and Retail pages. |
| D-216 | Low | Purchase Report | Paid, debit notes and payable add up | No debit-note figure; Total − Paid doesn't equal Payable when a vendor has debit notes | Payable was changed (page 72) to subtract debit notes, but the report doesn't show them | Add a Debit notes column. |
| D-217 | Low | Report API | From after To refused | 200 with no rows | No check | 422 "The From date is after the To date." on every dated report. |
| D-218 | Medium | Purchase Report | Searchable, totalled, exportable, with a clear error | None of these; a failed load looks like no purchases | The page was built on its own instead of the shared report page | Build it on the shared `ReportPage` (CSV, PDF, totals) with the chart kept above the table, and give `ReportPage` a search box and an error state with Try again. |
| D-219 | Medium | Purchase Report | Draft and cancelled GRNs left out, as on the GST page | Their value, GRN count and payments are still added to Total, GRNs and Paid; only Payable leaves cancelled ones out, so the columns don't add up once a GRN is cancelled | The query filters by status only inside the Payable sum | Filter draft and cancelled GRNs out of the whole query. (Found while fixing D-216; no cancelled GRNs exist locally, so the harness can't show it; the backend test does.) |

### 11.51 Pages 121–123: PO register, GRN register, vendor payable ageing

**Elements:** each page has a Vendor filter (SearchableSelect with "All — Vendor"), the shared report search, totals, CSV and PDF. The two registers also have a Status filter and a date range. Ageing has no dates: it is as of today.

**Harness:** `qa-evidence/harness/purchasing-reports.mjs`. It creates "QA PRG Ven …" (with a GSTIN) with a 5% PO of 10 × ₹100, a GRN of 4 (₹420 with GST), a ₹100 payment and a ₹20 debit note.

| ID | Area | Case | Result |
|---|---|---|---|
| PG01 | 121 API | The PO: ordered 10, received 4, 40%, ₹1,050; the status and vendor filters find it | Pass |
| PG02 | 121/122 API | An unknown status is refused | **Fail** (D-221: 200, empty list) |
| PG03 | 121 API | B passing A's vendor id | Pass (404 from the tenant guard; the first harness expected an empty list) |
| PG04 | 122 API | The GRN: 4 received and accepted, ₹420, balance ₹420 − ₹100 − ₹20 = ₹300 | Pass |
| PG05 | 123 API | The GRN owes ₹300, 0 days, in the 0–30 bucket; B's ageing excludes it | Pass |
| PG06 | All | No report access → 403 | Pass |
| PG07 | All pages | Vendor dropdown: options include the vendor, search narrows to one, picking filters the table, Clear brings every vendor back | Pass (3 pages) |
| PG08 | 121 page | Status options are the real PO statuses | **Fail** (D-220: "Partially Received", "Completed"; no "Part received", "Received", "Closed") |
| PG09 | 121/122 page | Status column; dates readable; the number opens the document | **Fail** (D-222, D-223, D-224) |
| PG10 | 122 page | Status options cover imported GRNs; Paid column; balance total | **Fail** (D-225, D-222) |
| PG11 | 123 page | Days column; totals by age bucket | **Fail** (D-226) |
| PG12 | All | No console errors | Pass |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-220 | Medium | PO register | The Status filter lists the statuses POs have | It offers "Partially Received" and "Completed", which no PO has, so picking them always gives an empty report. "Part received", "Received", "Awaiting close approval" and "Closed" are missing. | The options were written against older status names (`partially_received`, `completed`); POs use `partial`, `received`, `close_requested`, `closed` | Build the options from `PO_STATUS_LABEL`, which the PO list already uses. |
| D-221 | Low | PO and GRN register API | An unknown status is refused | 200 with no rows | `status` is any string | Accept only the real statuses (422 otherwise). |
| D-222 | Medium | PO and GRN registers | Each document's status shows, and the GRN money adds up | There is no Status column on either register. The GRN register has Total and Balance but no Paid or Debit notes, so the difference can't be explained. Its only total is GRN value, with no balance total. Cancelled documents count toward the totals. | The API returns status, payment status and paid amount, but the pages never show them | Add a Status column on both, and Paid, Debit notes and payment status on the GRN register, plus totals for paid, debit notes and balance. Leave cancelled documents out unless Cancelled is picked, and show a cancelled GRN as owing nothing. |
| D-223 | Low | PO register | Dates read as dates | Expected date shows as 2026-12-16 | Its renderer prints the raw value | Format it. |
| D-224 | Low | PO and GRN registers | A register row opens its document | The numbers are plain text | The API returns no ids | Return the id and link the number to the PO or GRN. |
| D-225 | Medium | GRN register | The Status filter covers every GRN | It offers Draft (no GRN is ever a draft), Confirmed and Cancelled. Imported GRNs are "posted", so they can't be picked, and picking Confirmed hides them. | The options are hard-coded | Offer Received (confirmed), Imported (posted) and Cancelled. |
| D-226 | Medium | Vendor payable ageing | Days owed shown, totals for each age bucket, ages in the business's own calendar | Only the bucket shows, with no day count and no bucket totals. Ages come from the database clock (UTC), so before 5:30 am in India every GRN is a day younger and can sit in the wrong bucket. Draft GRNs would count. | `CURRENT_DATE` in SQL; the page shows only the total outstanding | Use the business date (`business_today()`), leave draft and cancelled GRNs out, and add a Days column and one card for each bucket. |

### 11.52 Pages 124–127: stock summary, stock movement, material lot register, stock ageing

**Harness:** `qa-evidence/harness/inventory-reports.mjs`. It is read-only: it compares each report with the Stock page (`/inventory/balance`) and the transaction log on QA Co A's existing data.

| ID | Page | Case | Result |
|---|---|---|---|
| IR01 | 124 | Total stock value equals the Stock page | **Fail** (D-227: ₹1,36,313.55 vs ₹1,05,975.84) |
| IR02 | 124 | One row per SKU and warehouse | **Fail** (D-227: 11 rows by product vs 26 by SKU) |
| IR03 | 124/126 | Type / Material options are the types in use; unknown values refused; types readable | **Fail** (D-228) |
| IR04 | 124/127 | Isolation; no report access → 403 | Pass |
| IR05 | 125 | Every movement in the period is listed | **Fail** (D-230: 50 of 325 this month) |
| IR06 | 125 | Type options are real movement types; type readable | **Fail** (D-230) |
| IR07 | 126 | Product / SKU shown; the lot number opens the lot | **Fail** (D-231) |
| IR08 | 127 | Value equals the batches' cost; dates readable; CSV; failed load shown | **Fail** (D-232) |
| IR09 | 127 | Quantity equals stock on hand | Explained, not a defect: ageing lists batches that still hold stock, so an untracked negative balance (−2 m of QA Fabric 30s SJ R2, left by an earlier test) can't be aged and the totals differ by that much |
| IR10 | All | No console errors | Pass |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-227 | High | Stock summary | The same quantities and value as the Stock page, per SKU | ₹1,36,313.55 against the Stock page's ₹1,05,975.84. One row per product, so a T-shirt's sizes and colours are lumped together and the SKU column shows the product code. | Value = balance × the product's catalogue cost price, not the cost of the stock held; grouped by product | Group by SKU (variant) and warehouse, and value it as the Stock page does: Σ quantity × direction × unit cost. |
| D-228 | Medium | Stock summary, material lot register | Filter options are the types in use | Stock summary has no Packing option, and its labels don't match the product kinds ("Raw Material" is the kind shown elsewhere as "Other"). The lot register offers only Yarn, Fabric and Trim, while lots also exist for packing and finished goods. Unknown values are accepted (200, empty). Types read "Finished_good". | Hard-coded options; any string accepted; raw codes shown | Real options with readable labels; only real values accepted (422 otherwise). |
| D-229 | High | Stock summary, material lot register, stock ageing | Costs and stock value only for users with `inventory.value`, as on the Stock page and every inventory screen | Anyone with `reports.view` sees stock value and unit costs | The report endpoints never check `inventory.value` | Without it, leave the money fields out (null) and hide those columns and totals. |
| D-230 | High | Stock movement report | Every movement in the period | Only the latest 50 (of 325 this month); totals and CSV cover only those. The Type options are Purchase Receipt, Material Issue, Production Output, Delivery and Transfer, none of which exist (the types are Stock In, Stock Out, Transfer In/Out, Adjustment, Receipt and Batch split), so picking them gives nothing. Types read "Stock_in". | The report reads `/inventory/transactions`, which pages at 50, and fetches once; the options were written against old names | Let `ReportPage` fetch every page; use the real types with labels. |
| D-231 | Medium | Material lot register | Each lot's product and SKU, a link to the lot, the date it was received | The product isn't shown (the API returns it). The lot number isn't a link. The date is when the record was made, as a UTC date. | Columns never added; `created_at::date` | Add Product and SKU columns and link the lot number. Use the received date, else the creation date in IST. |
| D-232 | Medium | Stock ageing | Value as on the Stock page, readable dates, CSV/PDF, a clear error, ages in the business calendar | The value uses each batch's average receipt cost (₹1,06,007.42 vs ₹1,05,975.84), so it disagrees with the Stock page. First Receipt shows 2026-12-14. There is no export. A failed load looks like no stock. "Today" is the server's UTC date. Rows are per product, so SKUs are lumped together. | Hand-built page; `date.today()`; average cost | Rebuild on `ReportPage` with the cards and charts kept, plus Warehouse and Age filters. Make rows per SKU and batch, valued at Σ quantity × direction × unit cost, with ages from `business_today()`. |

### 11.53 Pages 128–131: production report, lot costing register, material consumption, job-work outstanding

**Harness:** `qa-evidence/harness/production-reports.mjs`. It is read-only and runs on QA Co A's lots, material issues and challans.

| ID | Page | Case | Result |
|---|---|---|---|
| PP01 | 128 | Cancelled lots left out | Pass (QA Co A has none; the query doesn't filter them, see D-233) |
| PP02 | 128 | An "In production" count, period filter, search, CSV, readable dates, links, error state | **Fail** (D-233) |
| PP03 | 129 | LOT/26/0028's cost per piece, total cost and profit equal the lot page's | Pass (₹200 / ₹8,000 / ₹3,500) |
| PP04 | 129 | Unknown status refused; lot number opens the lot | **Fail** (D-234) |
| PP05 | 129 | Customer dropdown (options, search, Clear); status options are the lot statuses; readable dates | Pass |
| PP06 | 130 | MIS00007's line (5 issued, 1 returned) shows 4 used, ₹472 | **Fail** (D-235: 5, ₹590) |
| PP07 | 130 | SKU and returned columns; issue number opens the issue | **Fail** (D-235) |
| PP08 | 131 | Stage options are the stage types; unknown stage refused | **Fail** (D-236) |
| PP09 | All | No report access → 403; no console errors | Pass |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-233 | Medium | Production report | Like the other reports, with a count of everything in production | It has no period, search, export or error state. Dates read 2026-12-16 and lot numbers aren't links. The "Cutting" card counts only lots at cutting (18 of the 20 in production). Cancelled lots count toward "Total lots". The lot date is the UTC date. | Hand-built page; the query takes every lot | Rebuild on `ReportPage` with the cards and chart kept, a period (lot date in IST) and a Status filter, and cancelled lots only when picked. Make the card "In production" (cutting + checking + packing). |
| D-234 | Low | Lot costing register | An unknown status refused; each lot links to its page; dates in IST; every lot in the period | Unknown statuses give 200 with nothing. Lot numbers are plain text. The lot date is `created_at.date()` in UTC. Only the newest 1,000 lots are read before the period filter, so older ones drop out silently. | `status: str`; no id; `list_lots(page_size=1000)` then filtered in Python | Accept only real statuses; return the id and link it; read the lots in the period (IST date) in the query; leave cancelled lots out unless picked. |
| D-235 | High | Material consumption | What was used: issued − returned, at its cost (as the lot costing does) | Returned material still counts: MIS00007 shows 5 kg and ₹590 although 1 kg came back (4 kg, ₹472 used). The report total disagrees with the lots' material cost. There is no SKU or returned column, and issue and lot numbers aren't links. | The query sums `issued_qty` and `total_cost` | Return issued, returned, wastage and used (issued − returned), with cost = used × unit cost. Show them, with SKU, and link the issue and the lot. |
| D-236 | Medium | Job-work outstanding | Stage options are the lot stage types; ages in the business calendar | It offers Stitching, Checking, Ironing and Trimming, which no stage has (stages are cutting, making, qc, finishing and packing), so picking them gives nothing; Making and QC are missing. Unknown stages are accepted. Age uses the database's `CURRENT_DATE` (UTC). There are no links. | Hard-coded options; `CURRENT_DATE` | Use the real stage types with the lot page's names; accept only those; count ages from `business_today()`; link the challan's lot. |

### 11.54 Pages 132–136: sales summary, order book, invoice register & AR ageing, quotation register, sales by product

**Harness:** `qa-evidence/harness/sales-reports.mjs`. It is read-only and runs on QA Co A's invoices (29 credit notes), orders and quotations, all time.

| ID | Page | Case | Result |
|---|---|---|---|
| SR01 | 132 | Total − Paid − Credit notes = Outstanding for every customer | **Fail** (D-237: 9 customers off, e.g. QA CN Cust 97841 ₹420 − ₹168 vs ₹105 owed) |
| SR02 | 132 | Search, totals, CSV; Credit notes column | **Fail** (D-237) |
| SR03 | 132–136 | From after To refused; no report access → 403; customer type readable | Pass |
| SR04 | 133 | Cancelled orders only when asked; real status options; unknown refused; Status column; links | **Fail** (D-238) |
| SR05 | 133 | Customer dropdown: options, search, pick filters, Clear | Pass |
| SR06 | 134 | Invoices not yet due read "Not due" | **Fail** (D-239: 26 invoices due 15 Jan 2027 show "0-30 days") |
| SR07 | 134 | Total − Paid − Credit notes = Balance; readable dates; links; unknown status refused | **Fail** (D-239) |
| SR08 | 135 | Real status options; unknown refused; readable dates; links to the quotation and its order | **Fail** (D-240) |
| SR09 | 136 | Quantity equals the order book's live orders; revenue before GST; header | **Fail** (D-241: 266 vs 240 pieces) |
| SR10 | All | No console errors | Pass |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-237 | Medium | Sales summary | Columns that add up; search, totals, export and errors like the other reports; cancelled invoices left out | There is no credit-note figure, so Total − Paid ≠ Outstanding for 9 customers. There is no search, totals row, CSV, PDF or error state. Cancelled invoices are counted. | Hand-built page; the query has no credit notes and no status filter | Build it on `ReportPage` with the chart kept, add a Credit notes column (non-cancelled credit notes against each invoice), and leave cancelled invoices out. |
| D-238 | Medium | Sales order book | Cancelled orders left out of the totals unless picked; the real statuses | 14 cancelled orders are listed and added to the total order value. The Status options are "In Production" and "Partially Delivered" (no order has them); "Processing" and "Part delivered" (`partial`) are missing. Unknown statuses are accepted. There is no Status column and no link to the order. Expected delivery isn't formatted. | Hard-coded options; no status column or id; no default status filter | Use the real statuses with labels and accept only those. Leave cancelled orders out unless picked. Add a Status column, link the order and format the date. |
| D-239 | High | Invoice register & AR ageing | Invoices not yet due shown as Not due; ages in the business calendar; credit notes shown | 26 invoices due 15 Jan 2027 are bucketed "0-30 days", which reads as overdue. Ages come from the database clock (UTC). There is no credit-note figure (12 invoices don't add up). Due dates show as 2027-01-15. Unknown statuses are accepted. Invoice numbers aren't links. A cancelled invoice would still show a balance. | The bucket CASE has no "not due" branch; `CURRENT_DATE`; no credit notes, id or validation | Add a "Not due" bucket (and days overdue ≥ 0), use `business_today()`, add a Credit notes column, format dates, validate the status and link the invoice. Leave cancelled invoices out unless picked, owing ₹0. |
| D-240 | Medium | Quotation register | The real statuses; readable dates; links | The options are Accepted, Declined and Expired (none exist); Approved, Rejected and Converted are missing, so a quotation in those states can't be found. Unknown statuses are accepted. Valid until shows as 2026-11-01. Neither the quotation nor the order it became is a link. | Hard-coded options; no ids | Use the real statuses; accept only those; format the date; link the quotation and the converted order. |
| D-241 | Medium | Sales by product | Live orders only, revenue before GST | Cancelled orders are counted (266 pieces vs 240 on live orders). "Revenue" includes GST. The column headed SKU holds the product code (rows are per product). | No status filter; sums `total_amount` | Leave cancelled (and draft) orders out; report taxable value as revenue with GST and total alongside; head the column "Code". |

### 11.55 Pages 137–141: receipt, payment, credit-note and debit-note registers, GST report

**Harness:** `qa-evidence/harness/finance-reports.mjs`. It is read-only and runs on QA Co A's data. The GST report is compared with the GST page's own APIs for this month.

| ID | Page | Case | Result |
|---|---|---|---|
| FR01 | 137/138 | Mode options are the payment modes; unknown modes refused | **Fail** (D-242: "Card" offered, "Other" missing; 200 for an unknown mode) |
| FR02 | 137/138 | The number opens the receipt / payment | **Fail** (D-242) |
| FR03 | 137/138 | Customer / Vendor dropdown: search, pick filters, Clear; mode readable; no access → 403 | Pass |
| FR04 | 139/140 | The note opens; its invoice / GRN links; the credit note's taxable and GST shown | **Fail** (D-243) |
| FR05 | 141 | Output and input tax equal the GST page's | Pass on local data. This holds only because no cancelled invoices or draft/cancelled GRNs exist here; the query counts them (D-244). |
| FR06 | 141 | Credit notes reported as on the GST page | **Fail** (D-244: ₹0 vs ₹69.50 this month) |
| FR07 | 141 | Readable month, net payable, CSV, failed load shown | **Fail** (D-244) |
| FR08 | All | From after To refused; no console errors | Pass |

| ID | Severity | Page | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-242 | Medium | Receipt and payment registers | Mode options are the modes a payment can have; each row opens its document | "Card" is offered (payments can't be recorded as card), and "Other" is missing, so payments recorded as Other can't be picked. Unknown modes are accepted (200). The receipt or payment number isn't a link. | Hard-coded options; `payment_mode: str`; no id | Use `PAYMENT_MODES` (Cash, Cheque, NEFT, RTGS, UPI, Other) with its labels; accept only those; return the id and link it. |
| D-243 | Low | Credit-note and debit-note registers | Each note opens; its invoice or GRN opens; the GST on a credit note shows; cancelled notes don't count | Nothing is a link. The credit note's taxable value and GST aren't shown, though they reduce output tax. A cancelled note would still be listed and totalled. | No ids; the columns were never added; no status filter | Return the ids and link the note and its invoice or GRN. Add Taxable and GST to the credit-note register. Leave cancelled notes out. |
| D-244 | High | GST report | The same figures as the GST page: output tax less credit notes, input tax, net payable | Credit notes are missing (₹69.50 this month on the GST page), so output tax is overstated. Cancelled invoices and draft or cancelled GRNs are counted. There is no net-payable figure. Months read "2026-12". There is no CSV, PDF or error state. | Its own query, written before the GST page fixes (§44) | Leave out cancelled invoices and draft/cancelled GRNs and add the credit notes by month. Rebuild the page on `ReportPage` with a monthly summary (output, credit notes, input, net) plus the Sales, Credit notes and Purchases tabs. Format months. |

### 11.56 Page 146: Dashboard

**Harness:** `qa-evidence/harness/dashboard.mjs`. It is read-only and runs on QA Co A plus its viewer (no `reports.view`). The ground truth comes from the app's own lists: invoices, credit notes, payable ageing, lots and material lots. The Today's Activities pop-up is CRM, so it is deferred with the CRM pages.

| ID | Case | Result |
|---|---|---|
| DB01 | Revenue this month = invoiced this month before GST, less credit notes | **Fail** (D-245: ₹0 on screen; ₹10,430 expected) |
| DB02 | Receivable = every open invoice's balance | Pass on local data, but only because every local invoice is from this year (D-246) |
| DB03 | Payable = what the payable ageing report says is owed | **Fail** (D-246: ₹19,044 vs ₹20,300) |
| DB04 | Open lots = lots in cutting, checking or packing | **Fail** (D-247: 18 vs 20) |
| DB05 | A recent lot opens that lot | **Fail** (D-247: 12 links all go to the Production hub) |
| DB06 | Pipeline: yarn and fabric lots with stock; Dispatch has a figure | **Fail** (D-248: yarn 3 vs 2, fabric 83 vs 72, Dispatch "—") |
| DB07 | Trend chart: each month carries its own figures | **Fail** (D-249) |
| DB08 | A failed load says so; a user without report access isn't shown ₹0 | **Fail** (D-250) |
| DB09 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-245 | High | Revenue this month | This month's sales | Always ₹0. Even when it worked it would count GST and ignore credit notes, unlike the sales reports. | It keeps GST months that are `>= "2026-12-01"`, but months are `"2026-12"`, and `"2026-12" < "2026-12-01"` as strings, so nothing is kept. | Work the figure out on the server for the business month: invoice taxable value (not cancelled) less credit-note taxable value. Say "before GST, less credit notes". |
| D-246 | High | Receivable, Payable | Everything customers owe us and we owe vendors | Both use the summaries for this year only, so on 1 January every unpaid invoice and GRN from last year drops off. Payable nets overpaid GRNs (old invalid QA data: GRN00002, GRN00004, GRN00014) against what is owed, giving ₹19,044, while payable ageing shows ₹20,300. | It reuses the year-to-date summary reports for all-time balances. | Receivable = the balance of every open invoice, any date (as AR ageing). Payable = what each GRN still owes, any date (as payable ageing). |
| D-247 | Medium | Open lots, recent lots | Lots being made, and the latest lots, each opening its page | The card counts only lots in cutting (18), though it says "In planning or production"; 2 in packing are missed. It reads the production report, which now defaults to this month (§49), so a lot started last month would drop off. Every recent lot links to the Production hub. | Reuses the production report; filters one status; no lot id in the link | Count lots in cutting, checking or packing, any date. List the 8 newest lots, each linking to `/production/lots/{id}`. |
| D-248 | Medium | Pipeline | Yarn and fabric lots in stock; orders waiting to ship | Yarn 3 and fabric 83 count every lot ever received, including used-up ones (2 and 72 have stock). Dispatch is always "—". Production and QC link to the hub. | Uses the lot list's total count; no Dispatch source | Count lots with stock left; Dispatch = sales orders confirmed, processing or part delivered, linking to Sales Orders; Production and QC link to Production Lots. |
| D-249 | Medium | Revenue vs Purchase chart | Each month shows that month's figures | Every month shows the previous month's figures, so December shows November's (₹0 here) and January shows nothing. Revenue counts GST and ignores credit notes. | Month keys are made with `toISOString()`, which turns local midnight on the 1st (IST) into the last day of the previous month in UTC. | Return the monthly series from the server, zero-filled, keyed by business month; revenue before GST less credit notes, purchases before GST. |
| D-250 | Medium | Every card | A failed load says so; a user without access to a figure doesn't see it | A failed load shows ₹0 and "No sales data yet". The viewer without `reports.view` sees ₹0 revenue, receivable and payable (the 403s are swallowed). | No error handling; no permission check | Show "Couldn't load" with Try again. Leave out the sections a user may not see. |

### 11.57 Page 147: AI Assistant

**How it was tested:**
- Each assistant tool was called directly against QA Co A's data.
- The chat API was tried four times through the configured LLM provider: QA data only, a few calls to keep provider usage down.
- The page was checked in the browser.

The assistant sends a question to one of five specialists, chosen by keywords: inventory, sales, production, finance or purchase. Each specialist calls tools that query the database and hand the rows to the LLM.

| ID | Case | Result |
|---|---|---|
| AI01 | Every tool runs against the real tables | **Fail** (D-251: 4 of 10 crash) |
| AI02 | "Which production lots are in progress?" (a suggestion on the page) answers | **Fail** (D-251: 500; the page says "check the backend is running") |
| AI03 | A user sees only data their role allows | **Fail** (D-252: the viewer, with no finance, sales or report rights, was told revenue is ₹12,831) |
| AI04 | Figures match the app: outstanding invoices, revenue, vendor payables | **Fail** (D-253) |
| AI05 | Each suggestion reaches the right specialist | **Fail** (D-254: "What purchase orders are pending?" goes to Sales) |
| AI06 | An empty or very long message is refused; a provider failure is explained | **Fail** (D-255: an empty message is sent to the LLM; a failure gives a generic 500) |
| AI07 | Conversations are private to their user and company; no console errors | Pass (Redis key per company and user) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-251 | High | Assistant tools | Each tool answers from the database | These 4 tools fail with a SQL error, so the whole chat returns 500: <ul><li>recent stock movements (`t.reference_number`)</li><li>sales orders (`so.delivery_date`, `c.name`)</li><li>production lots (`pl.lot_date`, `s.style_code`, `s.style_name`)</li><li>purchase orders (`po.po_date`, `po.expected_delivery`)</li></ul>Three of the six suggestion chips fail. | The queries were written against column names the tables never had, and nothing tests them. | Use the real columns: `reference_type`, `expected_delivery`, `legal_name`, `created_at`, `name` / `code`, `order_date`, `expected_date`. Leave out deleted POs. A failing tool returns an error message to the model instead of breaking the chat. Add a test that runs every tool. |
| D-252 | High | Permissions | The assistant shows only data the user's role can see | The `permissions` list is passed to every specialist and never checked. A viewer with only master data, inventory, production and purchase rights was given revenue, receivables and payables. | No permission check per tool | Each tool needs the same permission as its page: stock and movements `inventory.view`, sales orders `sales.view`, outstanding invoices and revenue `finance.view`, vendor payables `finance.view` or `purchase.view`, POs `purchase.view`, lots `production.view`. Without it the tool answers "You don't have access to …", and the model is told to pass that on. |
| D-253 | Medium | Figures | The same figures as the reports | Outstanding invoices list the invoice total, not the balance, so credit notes and part payments aren't taken off, and they filter on a status, `overdue`, that doesn't exist. Revenue counts cancelled invoices and calls the GST-inclusive total "revenue", without credit notes. Vendor payables trust the stored `payment_status` (stale on older GRNs) and include draft GRNs. The tool descriptions list statuses that don't exist: dispatched and delivered for orders. | Queries written before the finance fixes | Outstanding = balance above zero on invoices that aren't cancelled, with days overdue from the business date. Revenue = before GST, less credit notes, cancelled left out, with the GST and the invoiced total shown beside it. Payables = what each confirmed or imported GRN still owes (as payable ageing). Tool descriptions list the real statuses. |
| D-254 | Medium | Routing | Each question reaches the specialist that can answer it | Keywords match inside words and in a fixed order: <ul><li>"purchase orders" is caught by "order" and goes to Sales, which can't see POs;</li><li>"report" contains "po" and goes to Purchase;</li><li>"receivable" and "payable" aren't keywords;</li><li>a question about products or customers goes to a general model with no data.</li></ul> | Substring matching, first category wins | Match whole words, and check phrases before single words ("purchase order" before "order"). Add receivable, payable, revenue and GST to finance. |
| D-255 | Medium | Chat API, page | Empty or oversized messages are refused; a provider failure is explained | An empty message, or one of any length, goes to the LLM (cost). A provider error, or a tool error, is a generic 500. The page then says "check the backend is running", whatever the cause. | No validation on `ChatRequest`; no error handling around the model | Messages must be 1–2,000 characters after trimming, and the conversation id is limited to 64. If the provider fails, return 503 "The AI assistant is unavailable right now. Try again in a minute." The page shows the server's message and keeps the question so it can be sent again. |

### 11.58 Page 1: Login

**Harness:** `qa-evidence/harness/login.mjs`, run locally.
- It uses the QA viewer account for wrong-password checks: never more than two in a row, so it can't lock the account.
- It clears the local login rate-limit counter between checks.
- Lockout itself is tested in the backend tests, on throwaway users.

| ID | Case | Result |
|---|---|---|
| LG01 | Wrong password → 401 "Invalid credentials" | Pass |
| LG02 | A wrong password is counted, and 5 lock the account for 15 minutes | **Fail** (D-256: the count stays 0) |
| LG03 | Wrong password in the page: the message stays, the email stays | **Fail** (D-257: the page reloads; message and email are gone) |
| LG04 | Oversized password refused | **Fail** (D-258: 500) |
| LG05 | An unknown email can't be told apart from a known one | **Fail** (D-259: 3 ms vs 174 ms) |
| LG06 | Empty form and bad email format are blocked in the page, with no request | Pass |
| LG07 | Labels belong to their fields; a signed-in user opening /login goes to the dashboard | **Fail** (D-260) |
| LG08 | Right password → dashboard; a success clears the count; no console errors | Pass (after a fresh page load) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-256 | High | Account lockout | 5 wrong passwords lock the account for 15 minutes | The failed count never rises: still 0 after wrong attempts. Only the per-IP limit of 10 a minute slows a password guesser. Latent issue: once a lock expired, the count would still be 5 or more, so a single wrong password would lock the account again. | The count is written and then an HTTP 401 is raised; the request's session rolls back on any exception, so the write is lost. | Commit the count before refusing. Start again from 0 once a lock has expired. Say how long the lock lasts and that a password reset is the way out. |
| D-257 | High | Login page | A wrong password shows "Invalid credentials" and keeps the email | The page calls `/auth/refresh` and then reloads `/login`, so the message flashes away and the email is cleared. If an earlier session's refresh cookie is still valid, the previous user's token is saved instead. | The API client treats every 401 as an expired session, including the sign-in call itself | Never refresh or redirect on the auth calls: login, 2FA verify, refresh, forgot and reset password. Show their error in place. |
| D-258 | Medium | Login API | An oversized password is refused | A 200,000-character password → 500 (passlib `PasswordSizeError` above 4,096). The same applies to the change- and reset-password fields. | No length limit on password fields | Passwords at most 256 characters everywhere (422). |
| D-259 | Medium | Login API | The response can't tell whether an email has an account | An unknown email answers in about 3 ms; a known one with a wrong password in about 174 ms, the time a bcrypt check takes. | The password check is skipped when no user matches | Check against a fixed dummy hash when no active user matches, so both take the same time. |
| D-260 | Low | Login page | Fields can be found by their labels; a signed-in user isn't shown the form again | The labels aren't tied to their inputs (no `htmlFor` / `id`), so clicking "Email" doesn't focus the field and screen readers don't announce it. A signed-in user opening /login sees the form. | Markup; no session check | Tie each label to its input. On load, if the saved session is still good (`/auth/me`), go to the dashboard. |

### 11.59 Pages 2–3: Forgot password, Reset password

These two pages are one flow: ask for a code, then set a new password with it. The tests ran locally, which is not in dev mode, so as in production the code isn't returned in the response; it was read from the local server log. They used the QA viewer account, and its password was never changed by a failed attempt.

| ID | Case | Result |
|---|---|---|
| FP01 | Wrong codes are limited; after a few, the code stops working | **Fail** (D-261: 25 wrong codes, then the real one was still accepted; no 429) |
| FP02 | The code is unpredictable | **Fail** (D-262: Python `random`) |
| FP03 | A new password that is too short is refused without using up the code | **Fail** (D-263: the code is consumed first; the retry says "Invalid or expired OTP") |
| FP04 | Same answer for known and unknown emails; forgot-password rate limit (5 per 5 minutes) | **Fail** (D-265: the wording differs). The rate limit passes. |
| FP05 | Labels; the email carried from the forgot page to the reset page; a success message on the sign-in page; server messages shown | **Fail** (D-264) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-261 | High | Reset password API | A reset code can't be guessed | Wrong codes are unlimited, and `/auth/reset-password` has no rate limit. A 6-digit code lives 10 minutes, so it can be guessed by trying codes, which takes over the account. | No attempt count on the code; no rate limit | After 5 wrong codes for an email, the code is void and a new one is needed. Rate-limit reset by IP (10 per 5 minutes). Compare in constant time. |
| D-262 | Medium | Reset code | Codes come from a secure random source | `random.choices`, which is predictable | Wrong module | Use `secrets`. |
| D-263 | Medium | Reset password API | A password that is too short is refused, and the code still works | The code is consumed before the length check, so the user has to ask for a new code. In production that means asking an administrator again. | Check order | Check the new password first, then the code. |
| D-265 | Medium | Forgot password API | The answer doesn't reveal whether an email has an account | A known email gets "…Contact your administrator if you do not receive it."; an unknown one gets "If that email exists, an OTP has been sent." | Two different messages | One message for every case. |
| D-264 | Low | Pages | Labels belong to their fields; the email carries over; the user is told the reset worked; server messages show | The labels aren't tied to their inputs. The reset page starts with an empty email. A successful reset goes to sign-in with no message. 422 and other error shapes show a generic message. "OTP" is shown to users. | Markup and error parsing | Tie the labels; pass the email in the link; show "Password changed. Sign in with your new password." on the sign-in page; use `parseApiError`; say "code", not "OTP". |

**Decided 17 Dec 2026: connect a mail provider (see §55).** Before that, there was no email sender in production, so `forgot-password` only writes the code to the server log, together with the email. Users have to ask an administrator to read it, and anyone who can read the logs can reset any account. Either connect a mail provider (SMTP or a transactional email service), or stop logging codes and have administrators set a temporary password from Admin → Users.

### 11.60 Page 4: Change password (forced, after a temporary password)

**Harness:** `qa-evidence/harness/change-password.mjs`, run locally.
- Each run makes a throwaway QA Co A user with a temporary password and switches it off afterwards.
- It uses the QA viewer to see the page as an ordinary user.

Finding for page 13: only a company owner made on the platform has to change their temporary password. Users an administrator creates keep the password the administrator chose, and are never asked to change it.

| ID | Case | Result |
|---|---|---|
| CP01 | A temporary password opens /change-password; every other API is 403 `PASSWORD_CHANGE_REQUIRED`; the dashboard sends back | Pass |
| CP02 | Too short, mismatch and keeping the temporary password are refused; a wrong temporary password's message stays; a 300-character password is a 422 | Pass |
| CP03 | Success → dashboard; the flag is cleared; the session keeps working | Pass |
| CP04 | Wrong current passwords are limited | **Fail** (D-266: 6 wrong in a row, all answered 400) |
| CP05 | A way to sign out from this page | **Fail** (D-267) |
| CP06 | An ordinary user opening /change-password isn't told they have a temporary password | **Fail** (D-268) |
| CP07 | Labels belong to their fields; server messages shown | **Fail** (D-269) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-266 | Medium | Change password API | Someone using a signed-in browser or a stolen session can't guess the current password and take over the account | Wrong current passwords are unlimited. A correct guess changes the password and signs out every other device, locking the owner out. | No count on wrong current passwords | 5 wrong current passwords in 15 minutes → 429 "Too many wrong passwords. Try again in 15 minutes." The count is per user. |
| D-267 | Low | Page | A user who has to set a password can still sign out, for example at the wrong account or on a shared computer | No sign-out on this page, and the app's sidebar isn't shown here | Page has no sign-out | Add "Sign out" (revokes the session and returns to /login). |
| D-268 | Low | Page | The page fits who is using it | An ordinary user who opens /change-password reads "You signed in with a temporary password", with a "Temporary password" field | The page assumes it's always the forced case | Users who don't have to change go to Settings → Security, where the everyday password change is (page 5). |
| D-269 | Low | Page | Labels belong to their fields; every server message shows | The labels aren't tied to their inputs, and 422 messages show as "Could not change the password." | Markup; own error parsing | Tie the labels; use `parseApiError`; limit fields to 256 characters. |

### 11.61 Page 5: Settings → Security (change password, two-factor authentication)

**Harness:** `qa-evidence/harness/security-settings.mjs`, run locally.
- Each run uses a throwaway QA Co A user, switched off afterwards, so no real QA account gets 2FA.
- Authenticator codes are computed in the harness from the secret the page shows.

| ID | Case | Result |
|---|---|---|
| SS01 | Change password: mismatch caught; wrong current password says so; success clears the fields | Pass |
| SS02 | Success says other devices were signed out (the server does sign them out) | **Fail** (D-272) |
| SS03 | The 2FA secret never leaves our servers | **Fail** (D-270: the QR image is fetched from `api.qrserver.com` with the secret in the URL) |
| SS04 | A wrong code is refused; the right one turns 2FA on; sign-in then asks for a code | Pass |
| SS05 | Turning 2FA off needs a current code as well as the password; wrong passwords are limited | **Fail** (D-271: the password alone turned it off; 6 wrong passwords all answered 400) |
| SS06 | Labels belong to their fields | **Fail** (D-272) |
| SS07 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-270 | High | 2FA setup | The authenticator secret is shown only to the user | The QR code is an image from `api.qrserver.com`; its URL holds the secret and the email (`otpauth://…secret=…`). That service, and anything logging the request, can generate this user's codes, which defeats 2FA. | The QR is drawn by an outside website | Draw the QR on our server (`segno`, SVG) and send it with the setup response as a data URI. Nothing leaves our servers. |
| D-271 | Medium | 2FA on / off | Only the account holder can change 2FA | <ul><li>Turning 2FA off needs only the password, and wrong passwords are unlimited.</li><li>Turning it on needs only an open session. Someone at an unlocked browser can add their own authenticator and lock the owner out.</li></ul> | No re-check of the person; no attempt limit | Setting up 2FA needs the password. Turning it off needs the password and a current code. Wrong passwords share the per-user limit used by change password (5 in 15 minutes → 429). |
| D-272 | Low | Page | Labels belong to their fields; the user knows what a change did; server messages show | <ul><li>The labels aren't tied to their inputs.</li><li>After a password change, the page doesn't say other devices were signed out.</li><li>2FA errors are always "Invalid code" or "Incorrect password", even for a 429.</li><li>The code box takes letters.</li><li>The header promises "session management" that isn't there.</li></ul> | Markup; fixed messages | Tie the labels; say "Other devices have been signed out"; use `parseApiError`; accept digits only; header "Password and two-factor sign-in". |

### 11.62 Page 6: Platform login

**Harness:** `qa-evidence/harness/platform-login.mjs`, run locally. Each run creates throwaway platform admins in the local database and switches them off afterwards; the real Platform Owner account is never used.

| ID | Case | Result |
|---|---|---|
| PL01 | A wrong password is counted; 5 lock the account; while locked even the right password waits | Pass. The counting is committed here, unlike company login before §54. |
| PL02 | The lock message says how long | **Fail** (D-276: "Invalid credentials" on the fifth, then "Account temporarily locked.") |
| PL03 | Once a lock runs out, one wrong password doesn't lock the account again | **Fail** (D-273: the count goes 5 → 6 and locks for another 15 minutes) |
| PL04 | An oversized password is refused | **Fail** (D-275: no limit; passlib raises above 4,096 characters. The test account happened to be locked, which hid the 500.) |
| PL05 | An unknown email can't be told apart | **Fail** (D-274: 2–3 ms vs 181 ms) |
| PL06 | Company users and company sessions can't use the platform; switched-off admins can't sign in | Pass |
| PL07 | Page: the wrong password's message stays with the email; the right one → Companies; 2FA: a wrong code says so, the right one signs in | Pass |
| PL08 | Labels; a way back from the code step; a signed-in admin is taken to Companies | **Fail** (D-276) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-273 | Medium | Platform login API | A lock lasts 15 minutes, then the count starts again | After a lock runs out the count stays at 5, so the next wrong password locks the Platform Owner out for another 15 minutes | The count isn't reset when a lock expires | As on company login: an expired lock starts the count from 0. |
| D-274 | Medium | Platform login API | The response doesn't reveal platform admin emails | An unknown email answers in 2–3 ms; a known one in about 180 ms | No password check when no admin matches | Check against a dummy hash. |
| D-275 | Medium | Platform login and 2FA API | An oversized password is refused | No length limit on platform passwords | `password: str` | 256 characters at most (422). |
| D-276 | Low | Platform login page | Labels; a clear lock message; a way back from the code step; no form for a signed-in admin | <ul><li>The labels aren't tied to their inputs.</li><li>The lock message doesn't say how long.</li><li>The code step has no way back.</li><li>A signed-in admin sees the form again.</li></ul> | Markup and messages | Tie the labels; say "locked for 15 minutes"; add "Back to sign in"; go to Companies when the saved session works. |

### 11.63 Page 7: Platform → Companies

**Harness:** `qa-evidence/harness/platform-companies.mjs`, run locally and read-only, signed in as a throwaway platform admin. The ground truth is the local database: 3 companies, none suspended. Suspending is tested with page 9.

| ID | Case | Result |
|---|---|---|
| PC01 | Every company listed, with active / total users and status matching the database | Pass |
| PC02 | Search by name narrows the list; no match says so | Pass |
| PC03 | `%` and `_` are searched literally | **Fail** (D-277: each matches all 3 companies) |
| PC04 | Status dropdown: All statuses / Active / Suspended; picking filters; Clear shows all; an unknown status → 422 | Pass |
| PC05 | Sort by name; a row opens the company | Pass |
| PC06 | A failed load says so, with Try again | **Fail** (D-278: an empty table) |
| PC07 | The search box is labelled | **Fail** (D-279) |
| PC08 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-277 | Low | Companies API | Search text is matched as typed | `%` or `_` matches every company | The LIKE pattern isn't escaped (the same issue as D-006) | Use `like_contains` with an escape. |
| D-278 | Low | Companies page | A failed load is shown as an error | The table just looks empty | The query's error isn't used | Pass the error and Try again to the table. |
| D-279 | Low | Companies page | The search box can be found by its label; typing doesn't send a request per key | No label; one request per keystroke | Markup | Add an aria-label; wait 300 ms after typing before searching. |

### 11.64 Page 8: Platform → New company

**Harness:** `qa-evidence/harness/platform-new-company.mjs`, run locally with a throwaway platform admin. The QA companies it creates ("QA Platform New …") are suspended afterwards. The first run crashed before its cleanup; its 8 companies (7 from the API checks, plus one the page created as "BAD-GSTIN") were suspended by hand.

| ID | Case | Result |
|---|---|---|
| NC01 | A blank name → 422; an admin email already in use → 409 | Pass |
| NC02 | Values longer than the database allows are refused | **Fail** (D-280: a 201-character name → 500) |
| NC03 | GSTIN, PAN, pincode, phone and company email in the right format | **Fail** (D-280: "GST1800BGSJJ", "ABC123", "60AB01", "call me maybe" and "not-an-email" each created a company) |
| NC04 | The same GSTIN can't be used by two companies | **Fail** (D-281: a second company with the same GSTIN was created) |
| NC05 | A valid company: state code from the GSTIN (33); the Administrator role has all 84 permissions; the first admin is owner and must change the password; starter units and stores; the temporary password signs in and asks for a new one | Pass |
| NC06 | Fields labelled; mistakes caught in the page before sending | **Fail** (D-282) |
| NC07 | Success shows the admin email and the temporary password once; Copy | Pass (checked in the retest) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-280 | Medium | New company / edit company API | Company details are checked before saving | <ul><li>A value longer than its column is a 500: name 200, city and state 100, phone 20, pincode 10, PAN 10, GSTIN 15.</li><li>Formats aren't checked at all.</li><li>The GSTIN gives the state code, which decides intra-state (CGST + SGST) or inter-state (IGST) tax, so a wrong GSTIN means wrong tax.</li></ul> | `CompanyFields` are plain strings | Limit lengths, and check formats: <ul><li>GSTIN: 2 digits, 5 letters, 4 digits, a letter, a digit or letter, Z, a digit or letter (upper-cased);</li><li>PAN: 5 letters, 4 digits, a letter, and the same as the GSTIN's PAN part when both are given;</li><li>pincode: 6 digits;</li><li>phone: digits, spaces, + and -, 7–20 characters;</li><li>email: a valid address;</li><li>website: http(s).</li></ul>The same rules apply when editing (page 9). |
| D-281 | Medium | New company / edit company API | One company per GSTIN | Two companies can have the same GSTIN | No check | 409 "Another company already has GSTIN …" when creating or editing. |
| D-282 | Low | New company page | Labels belong to their fields; mistakes are shown before sending | The labels aren't tied to their inputs. Only the name and email are checked in the page. | Markup | Tie the labels ("Admin email" for the admin's); check formats in the page with the same rules; show the server's message. |

### 11.65 Page 9: Platform → Company detail

**Harness:** `qa-evidence/harness/platform-company-detail.mjs`, run locally with a throwaway platform admin, on a QA company made for the run ("QA Platform Detail …") and suspended at the end.

| ID | Case | Result |
|---|---|---|
| CD01 | Shows the company, and its admin as Company Admin with Temporary password and the Administrator role | Pass. The harness first misread the badge's capital letter. |
| CD02 | Re-applying starter setup on a complete company adds nothing | Pass |
| CD03 | Suspend: the admin's open session stops at once (401); signing in → 403 "suspended"; Activate lets them back in | Pass |
| CD04 | The platform owner can help a locked-out Company Admin: a new temporary password, or 2FA turned off | **Fail** (D-283: no action for any user) |
| CD05 | An unknown company says so | **Fail** (D-284: stuck on "Loading…") |
| CD06 | Edit fields labelled; mistakes caught with a message | **Fail** (D-285) |
| CD07 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-283 | Medium | Company detail | A Company Admin who forgot the password or lost the phone can be helped | <ul><li>The platform owner can only look at users.</li><li>Until SMTP is set up, a forgotten password can only be reset from the server log.</li><li>A lost 2FA phone has no way back at all: the company's own Admin → Users can't turn 2FA off either (page 13).</li></ul> | Not built | <ul><li>For each user: "New temporary password" (shown once; must be changed at sign-in; lock cleared; every session signed out) and "Turn off 2FA".</li><li>Both are confirmed first and audited.</li></ul> |
| D-284 | Low | Company detail | An unknown company, or a failed load, says so | Stuck on "Loading…" for good | The query's error isn't shown | Show "Company not found", or the error with Try again. |
| D-285 | Low | Company detail | Edit fields labelled; mistakes shown before saving | Labels are plain text, not tied to the inputs; nothing is checked before saving | Markup | Tie the labels; use the same checks as page 8 (`companyFieldsError`). |

### 11.66 Page 10: Platform → Account

**Harness:** `qa-evidence/harness/platform-account.mjs`, run locally with a throwaway platform admin per run, switched off afterwards. Authenticator codes are computed in the harness.

| ID | Case | Result |
|---|---|---|
| PA01 | The platform admin can change their own password | **Fail** (D-286: there is no way to) |
| PA02 | Setting up 2FA needs the password | **Fail** (D-287: 200 without one) |
| PA03 | Turning 2FA off needs a current code; wrong passwords are limited | **Fail** (D-287: password only; 6 wrong all answered 400) |
| PA04 | Setup shows a QR drawn on our server; the code box is labelled; each step says what happened | **Fail** (D-288: the secret text only, no label, no success message) |
| PA05 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-286 | Medium | Platform account | The Platform Owner can change their password | The password is only ever the one seeded from the environment. It can't be changed, and there is no way to reset it. | Not built | Change password on the Account page (current, new and confirm; at least 12 characters). Other platform sessions are signed out. Wrong current passwords are limited (5 in 15 minutes). |
| D-287 | Medium | Platform 2FA | Only the Platform Owner can change their 2FA | Setup needs only an open session. Turning it off needs only the password, with unlimited guesses. | No re-check of the person; no limit (as D-271) | Setup needs the password; turning it off needs the password and a current code. Both share the limit above. |
| D-288 | Low | Platform account page | A QR to scan; labelled fields; clear outcomes | <ul><li>The setup shows only the secret text.</li><li>The fields have no labels.</li><li>Nothing says 2FA is now on or off.</li></ul> | Page | A QR drawn on our server (as D-270); labels; "2FA is on" / "2FA is off" messages. |

### 11.67 Page 11: Admin (hub)

**Harness:** `qa-evidence/harness/admin-hub.mjs`, run locally with three users: the QA Co A owner, the QA viewer (master data rights, no admin rights), and a throwaway user whose only right is `admin.users` (its role is removed afterwards).

| ID | Case | Result |
|---|---|---|
| AH01 | The owner sees the four areas, and each opens without an error | Pass |
| AH02 | The cards describe what's there | **Fail** (D-290) |
| AH03 | Each user sees only the areas they can open, on the page and in the menu | **Fail** (D-289: a users-only admin sees all four, and three answer "Permission required") |
| AH04 | Someone with master data rights but no admin rights can reach Master Data | **Fail** (D-289: there is no Admin menu for them, so Master Data can't be reached) |
| AH05 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-289 | Medium | Admin hub and menu | Show each area only to users who can open it; master data reachable with `master_data.view` | <ul><li>The hub's cards and the menu's Admin items are shown to anyone with any admin right, so three of four lead to "Permission required" for a users-only admin.</li><li>The Admin menu needs `admin.*`, so a store keeper with `master_data.view` has no way to reach Master Data.</li></ul> | No permission on the cards or menu items | Per item: Company Settings `admin.settings`, Master Data `master_data.view`, User Management `admin.users`, Roles `admin.roles`. The Admin menu shows for any of them. The hub shows only those cards, or a "no admin areas" message. |
| D-290 | Low | Admin hub | Cards say what each area holds | <ul><li>"Invite … user accounts": users are created with a password, not invited.</li><li>Master Data lists "units, categories, colours, sizes, warehouses, and HSN codes" but also holds brands, style parts and processes.</li></ul> | Copy | Correct the descriptions. |

### 11.68 Page 12: Admin → Company Settings

**Harness:** `qa-evidence/harness/admin-company.mjs`, run locally as the QA Co A owner. It saves QA Co A's settings first and restores them at the end (checked afterwards in the database).

| ID | Case | Result |
|---|---|---|
| CS01 | A 201-character name is refused | **Fail** (D-292: 500) |
| CS02 | Bad GSTIN, PAN, pincode, phone and email are refused | **Fail** (D-292: all saved, 200) |
| CS03 | The state code follows the GSTIN, and a state code that disagrees is refused | **Fail** (D-292: GSTIN 33… saved with state code 29) |
| CS04 | Another company's GSTIN is refused | **Fail** (D-292: saved) |
| CS05 | Fabric variance is limited (0–20%) and is used as the default wastage on a lot's cost | **Fail** (D-291: −5% and 500% saved; lots still apply a fixed 3%) |
| CS06 | No switch that does nothing | **Fail** (D-291: "Allow Negative Stock" is never read) |
| CS07 | Labels; a refused save says why | **Fail** (D-294: "Failed to save settings.") |
| CS08 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-291 | Medium | Company settings | Each setting changes what it says | <ul><li>**Fabric Variance %** is never read: a lot's cost applies a fixed 3% wastage (`DEFAULT_WASTAGE_PCT`), and stages with no tolerance use 3% too.</li><li>**Allow Negative Stock** is never read: stock issues always refuse to go below zero.</li></ul>Both look like they work. | Saved but never used | <ul><li>Fabric variance (0–20%) becomes the company's default wastage: on a lot's cost when its style has no fabric excess %, and on new lots' stages whose process has no tolerance.</li><li>Remove the Negative Stock switch from the page. Letting stock go negative would break FIFO costing; if it is wanted later it needs its own change.</li></ul> |
| D-292 | Medium | Company settings API | The same checks as the platform's company form (D-280 / D-281) | <ul><li>Lengths are unchecked (500), and so are the GSTIN, PAN, pincode, phone and email formats.</li><li>The State Code can disagree with the GSTIN, and it decides IGST vs CGST + SGST.</li><li>Another company's GSTIN is accepted.</li></ul> | `CompanyUpdate` is plain strings | Use the same field rules as page 8. The state code comes from the GSTIN, and a different one is refused. One company per GSTIN. |
| D-293 | Low | Bill alert job | "Bill pending for N days" counts business days in IST | It uses the database's `CURRENT_DATE` (UTC), so before 05:30 IST it counts from yesterday | Date source | Use the business date. |
| D-294 | Low | Company settings page | Labels; a refused save says why | The labels aren't tied to their inputs. Every refusal says "Failed to save settings." | Markup; fixed message | Tie the labels; check in the page with the same rules; show the server's message; show the state code as following the GSTIN. |

### 11.69 Page 13: Admin → Users

**Harness:** `qa-evidence/harness/admin-users.mjs`, run locally on QA Co A. It uses the owner, plus a throwaway users-only admin (a role with only `admin.users`). Every user it creates is switched off afterwards, and the role is deleted. Cleanup runs even if the harness fails.

**Incident during testing:** the first run checked that the owner's roles can't be changed by sending an empty list. The API accepted it and emptied the QA Co A owner's roles, and the run crashed before its cleanup. The Administrator role was restored by hand, and the check now sends the owner's current role unchanged. This is D-295 happening for real.

| ID | Case | Result |
|---|---|---|
| AU01 | A one-character password is refused; a new user must change the password the admin set | **Fail** (D-296) |
| AU02 | A users-only admin can't make themselves or anyone Administrator, or create one | **Fail** (D-295: all 200 / 201) |
| AU03 | The owner's roles can't be changed here | **Fail** (D-295) |
| AU04 | An admin can't switch themselves off | **Fail** (D-298) |
| AU05 | A switched-off user's open session stops at once | Pass |
| AU06 | The Company Admin can give a locked-out user a new temporary password, or turn off their 2FA; a users-only admin can't reset the owner | **Fail** (D-297: no such actions) |
| AU07 | Another company's role → refused; an unknown role, a 300-character name, a phone with letters → refused | Another company's role is refused (404). The rest **fail** (D-299: 500, 500, 201). |
| AU08 | "Add user" (no invitations exist); labelled form; server reasons shown | **Fail** (D-300) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-295 | High | Users API | Managing users can't be used to gain more access | <ul><li>Anyone with `admin.users` can give any role to anyone, including Administrator (every permission) to themselves.</li><li>They can create new Administrators.</li><li>They can change or empty the owner's roles.</li></ul>This is privilege escalation, and it applies in production too. | Role assignment checks only `admin.users` | <ul><li>A user may give only roles whose permissions they hold themselves. The owner may give any.</li><li>The same rule applies to creating, switching off and resetting a user: only users whose access is within yours.</li><li>The owner's roles are never changed here; the owner always keeps Administrator.</li><li>Every role must belong to this company.</li></ul> |
| D-296 | Medium | New user | A new user chooses their own password | The password the admin typed stays theirs forever, so the admin knows it. Any length is accepted, even 1 character. | `must_change_password` not set; no minimum | The admin's password is a temporary one (at least 8 characters, 256 at most); the user must change it at first sign-in. |
| D-297 | Medium | Users | A Company Admin can help a user who can't sign in | No new temporary password and no way to turn 2FA off. Until SMTP is set up, a forgotten password can only be fixed from the server log; a lost phone, never. | Not built (also flagged under pages 4 and 5) | "New temporary password" (shown once; must change; lock cleared; sessions ended) and "Turn off 2FA", within the D-295 rule. |
| D-298 | Medium | Users API | An admin can't lock themselves out | An admin can switch off their own account | No check | Refuse switching off yourself. |
| D-299 | Low | Users API | Bad input is refused | An unknown role id → 500; a name of 300 characters → 500; any text accepted as a phone | No limits; a foreign-key error isn't caught | Name at most 200; phone digits, spaces, + and - (7–20); role ids checked first (422). |
| D-300 | Low | Users page | Clear words and messages | <ul><li>The button says "Invite User", but no invitation is sent.</li><li>The form's labels aren't tied to their inputs.</li><li>Errors are read from `.detail`, which this API doesn't use, so every failure says "Failed to create user." / "Failed to update roles."</li><li>Switching a user on or off fails silently.</li></ul> | Copy and error parsing | "Add user"; tie the labels; `parseApiError`; show switch errors; say the password is temporary. |

### 11.70 Pages 14–15: Admin → Roles, Role permissions

**Harness:** `qa-evidence/harness/admin-roles.mjs`, run locally on QA Co A. It uses the owner, plus a throwaway roles-only admin (a role with only `admin.roles` and `sales.view`). Every role and user it makes is removed or switched off at the end, even after a failure, and it then checks the owner's Administrator role is untouched.

| ID | Case | Result |
|---|---|---|
| RL01 | A blank name and a 101-character name are refused; the same name in another case is refused | **Fail** (D-302: blank → 201; 101 characters → 500; "qa role …" accepted next to "QA Role …") |
| RL02 | A role that users have isn't deleted silently | **Fail** (D-303: deleted; its holder lost it, through the cascade) |
| RL03 | Delete asks first | **Fail** (D-303: one click deletes) |
| RL04 | A roles-only admin can't give their own role, or any role, permissions they don't have, and can't edit a role holding more than they do | **Fail** (D-301: they gave their own role every permission, 200) |
| RL05 | An unknown permission is refused; renaming to another role's name is refused | Not reached in the first run, because the role had already been deleted (RL02). Checked in the retest. |
| RL06 | The Administrator (system) role can't be changed, and is shown read-only | Pass |
| RL07 | Labelled form; saving says it saved | **Fail** (D-304) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-301 | High | Role permissions API | Editing roles can't be used to gain more access | Anyone with `admin.roles` can put any permission on any custom role, including their own, and so give themselves every permission. This is the same kind of escalation as D-295, and it applies in production. | Only `admin.roles` is checked | <ul><li>A user may put only permissions they hold themselves on a role, and may edit only roles whose permissions are all within theirs.</li><li>The Company Admin (owner) may do anything.</li><li>Unknown permission ids → 422.</li></ul> |
| D-302 | Medium | Roles API | Role names are real and unique | <ul><li>A blank name is saved.</li><li>Over 100 characters → 500.</li><li>Names differing only in case are both saved.</li><li>A duplicate in the same case → 500, from the unique index.</li></ul> | No validation | Name 1–100 characters (trimmed), description up to 500; unique per company ignoring case (409), on create and rename. |
| D-303 | Medium | Delete role | Deleting a role in use doesn't silently take access away | One click deletes. Everyone with the role loses it without warning, through the `user_roles` cascade. Delete errors aren't shown. | No check; no confirmation | Refuse while users have the role (409 "N user(s) have this role…"); confirm before deleting; show errors. |
| D-304 | Low | Roles pages | Labelled forms; clear outcomes | The new-role form's labels aren't tied to their inputs, and saving permissions shows nothing | Markup | Tie the labels; "Permissions saved"; show errors; show permissions the user can't give as locked. |

### 11.71 Page 16: Admin → Master Data

**Harness:** `qa-evidence/harness/admin-master-data.mjs`, run locally on QA Co A. It sends each master's API bad input, then checks the page. Every row it creates is "QA MD …" and is removed at the end (checked in the database).

| ID | Case | Result |
|---|---|---|
| MD01 | A 300-character name is a clear 4xx in every master | **Fail** (D-305: 500 in all 8) |
| MD02 | A colour hex code that isn't one is refused | **Fail** (D-305: 500) |
| MD03 | Unit type, warehouse material type, process band (min ≤ max, not negative, tolerance ≤ 100%) and size sort order are checked | **Fail** (D-306: all saved) |
| MD04 | An HSN code is 2, 4, 6 or 8 digits, and its GST rate is a real slab | **Fail** (D-306: "abc", 7% and −1% saved) |
| MD05 | Unit abbreviation and warehouse code are unique ignoring case | **Fail** (D-307: both saved twice) |
| MD06 | Deleting a colour that products use → 409 with a reason; duplicate names refused (already handled) | Pass |
| MD07 | Every section is reachable; no console errors | Pass |
| MD08 | The add and edit inputs are labelled | **Fail** (D-308: none) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-305 | Medium | Master data API | Values too long for the database are refused | A long value → 500 in every master: names of 20–200 characters by table, codes, a hex code of 7 | No length limits on the request models | Limit each field to its column (sizes 20, units 50, abbreviation 10, warehouse name 200 and code 20, others 100, HSN description 500); hex must be `#RRGGBB`. |
| D-306 | Medium | Master data API | Only real values are saved | <ul><li>Unit types other than weight / length / piece.</li><li>Warehouse material types that don't exist.</li><li>A process with min above max, a negative rate, or a tolerance of 250%.</li><li>A negative size sort order.</li><li>HSN "abc", and GST 7% or −1%.</li></ul> | No checks | Allowed lists for unit type and material type. Process rates ≥ 0, min ≤ max ≤ …, planned within the band, tolerance 0–100. Sort order ≥ 0. HSN as 2/4/6/8 digits. GST from the slabs 0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28 and 40; cess 0–100. |
| D-307 | Medium | Units, warehouses | One unit per abbreviation; one warehouse per code | The same abbreviation or code twice, in another case, is accepted. Stock and SKU screens then show two "kg" units or two "WH-YARN" stores. | No check ignoring case | 409 for a duplicate, ignoring case and spaces at the ends. |
| D-308 | Low | Master data page | Add and edit inputs labelled | The inputs have placeholders only | Markup | `aria-label` from each field's label. |

### 11.72 Pages 18–19: Purchasing → Vendors, Vendor detail

**Harness:** `qa-evidence/harness/vendors.mjs`, run locally on QA Co A. The vendors it creates are "QA Vend …"; they are switched off at the end and marked "(QA)".

| ID | Case | Result |
|---|---|---|
| VN01 | Too-long code (50+) and name (300) are refused | **Fail** (D-309: 500) |
| VN02 | Blank code, bad GSTIN / PAN / pincode, negative payment terms, a contact phone or email that isn't one, and a bad IFSC are refused | **Fail** (D-309: all saved) |
| VN03 | Editing to a bad GSTIN, or payment terms of 400 days, is refused | **Fail** (D-309) |
| VN04 | The same code in another case is refused | **Fail** (D-310) |
| VN05 | `%` and `_` searched literally; page size capped | **Fail** (D-311: `%` matched all 48) |
| VN06 | A valid vendor is created; its page opens; no console errors | Pass |
| VN07 | Search box and form fields labelled; an unknown vendor says so | **Fail** (D-312) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-309 | Medium | Vendor API | Vendor details are checked | <ul><li>A long code or name → 500.</li><li>A blank code is saved.</li><li>GSTIN, PAN, pincode, contact phone and email, and IFSC formats aren't checked.</li><li>Payment terms can be negative or 400 days.</li></ul>The vendor's GSTIN (its state) decides intra- or inter-state GST on its GRNs. | `VendorCreate` / `VendorUpdate` check only some lengths | The same GSTIN, PAN and pincode rules as company details (PAN matching the GSTIN). Code 1–50 characters; name up to 200. Phone digits, spaces, + and - (7–20). A real email. IFSC as 4 letters, 0, then 6 letters or digits. Payment terms 0–365 days. |
| D-310 | Medium | Vendor API | One vendor per code | Codes differing only in case are both saved ("QV558E" / "qv558e"). Codes can't be changed after creation, so only creation matters | Exact-match check | Unique ignoring case and spaces at the ends (409). |
| D-311 | Low | Vendor list API | Search matches what is typed; pages are bounded | `%` and `_` match everything; `page_size` has no limit | No escaping; no bound | `like_contains` with an escape; `page_size` 1–200. |
| D-312 | Low | Vendor pages | Labelled fields; an unknown vendor says so | The search box and form fields aren't labelled (the shared `Field` puts the label beside the input, not around it). An unknown vendor shows an empty page. | Markup | Label the search; have `Field` wrap its input; show "Vendor not found". |

### 11.73 Pages 20–22: Sales → Customers, New customer, Customer detail

These three routes show the CRM customer pages (`/crm/customers…`) for the same Sales customer records that quotations, orders and invoices use. They are tested here; the fixes also apply to the deferred CRM customer rows.

**Harness:** `qa-evidence/harness/customers.mjs`, run locally on QA Co A. The customers it creates are "QA Cust …"; they are switched off at the end and marked "(QA)".

| ID | Case | Result |
|---|---|---|
| CU01 | A too-long code (31) or legal name (301) is refused | **Fail** (D-313: 500) |
| CU02 | A blank code or legal name; bad PAN, mobile, email or address pincode; negative credit limit or days; discount 150%; negative TDS; rating 9 are all refused | **Fail** (D-313: all saved) |
| CU03 | An address state code that disagrees with the GSTIN is refused | **Fail** (D-313) |
| CU04 | Editing to an unknown customer type ("martian"), or a 500% discount, is refused | **Fail** (D-313: saved; the type decides how GST applies) |
| CU05 | The same code in another case is refused | **Fail** (D-314) |
| CU06 | `%` searched literally; page size capped | **Fail** (D-315: `%` matched all 80) |
| CU07 | A valid customer (GSTIN upper-cased) is created; its page opens; an unknown customer says "Customer not found"; no console errors | Pass |
| CU08 | The list's search box and the new-customer form's fields are labelled | **Fail** (D-316) |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-313 | Medium | Customer API | Customer details are checked on create and edit | Only the GSTIN format (and the type on create) is checked. Long values → 500. Blank code or name, bad PAN, phones, emails and pincodes, and out-of-range money, days, percentages and rating are all saved. Editing accepts any customer type. | Plain fields in `CustomerCreate` / `CustomerUpdate` | <ul><li>Lengths limited to the columns.</li><li>Code and legal name not blank.</li><li>PAN, pincode, mobile, WhatsApp and landline, and email checked with the shared rules; PAN matching the GSTIN.</li><li>Credit limit and opening balances ≥ 0; credit and due days 0–365; discount, TDS and commission 0–100%; rating 0–5.</li><li>Customer type domestic, export or SEZ on edit too.</li><li>An address state code must match the GSTIN.</li></ul> |
| D-314 | Medium | Customer API | One customer per code | Codes differing only in case are both saved | Exact-match check | Unique ignoring case and spaces at the ends (409). |
| D-315 | Low | Customer list API | Search matches what is typed; pages bounded | `%` and `_` match everything; `page_size` has no limit | No escaping; no bound | `like_contains` with an escape; `page_size` 1–200. |
| D-316 | Low | Customer pages | Search box and form fields labelled | Neither is labelled | Markup | Label the search; tie the form's labels to their inputs. |

### 11.74 Pages 28–32: Purchasing hub, Purchase orders, PO detail, GRNs, GRN detail

**Harness:** `qa-evidence/harness/purchase-pages.mjs`, run locally on QA Co A. It makes one QA PO to open its page and deletes it at the end; GRNs are only read.

| ID | Case | Result |
|---|---|---|
| PP01 | The hub links Vendors, Purchase Orders and Goods Receipt | Pass |
| PP02 | Status tabs show only that status | Pass |
| PP03 | An unknown status is refused; page size is capped (PO and GRN lists) | **Fail** (D-317: 200 with an empty list; any page size) |
| PP04 | POs can be searched by number or vendor, and filtered by vendor; GRNs searched by GRN number, invoice or vendor | **Fail** (D-318: status tabs only; the API ignores `search`) |
| PP05 | A failed PO list load says so | **Fail** (D-319: an empty table) |
| PP06 | A PO opens with its number, vendor and lines; a GRN opens | Pass |
| PP07 | An unknown PO or GRN says "not found" | **Fail** (D-319: "could not be loaded", with a Download PDF button for nothing) |
| PP08 | No console errors | Pass |

| ID | Severity | Area | Expected | Actual | Root cause | Recommended fix |
|---|---|---|---|---|---|---|
| D-317 | Low | PO and GRN list API | Unknown statuses refused; pages bounded | `status=banana` → 200 with nothing; any `page_size` | Plain `str` / `int` params | Allowed statuses (422 otherwise); `page` ≥ 1, `page_size` 1–200. |
| D-318 | Medium | PO and GRN lists | A PO or GRN can be found without paging through everything | Only status tabs, 50 to a page, newest first. A PO can't be found by number or vendor, nor a GRN by its number, the vendor's invoice number or the vendor. | No search or vendor filter | `search` on PO number or vendor name (POs), and on GRN number, invoice number or vendor name (GRNs), with `%` and `_` literal. A vendor filter on both. A search box and a Vendor dropdown on both pages. |
| D-319 | Low | PO and GRN pages | Clear states | A failed PO list load looks empty. An unknown PO or GRN says "could not be loaded" and still offers Download PDF. | Error state unused; 404 not told apart | The table's error with Try again; "Purchase order not found" / "GRN not found" for a 404 (not retried), with no PDF button. |
| D-320 | Low | GRN form and GRN edit | Every product can be picked | The product pickers load the first 200 products only | `page_size=200` | Load up to 1,000, as the stock-movement page does. |

## 12. Fixes for pages 1–3 (approved 14 Dec 2026)

All 22 defects from pages 1–3 are fixed. Each was retested in the browser (`qa-evidence/fix-verification/`, 18 of 18 checks; D-012 is checked by the tests below), and the backend suite passes (120 of 120, including 8 new tests in `backend/tests/test_qa_fixes.py`). Not yet committed or deployed.

| ID | Fix |
|---|---|
| D-001 | Products: Active / Inactive / Any status filter (`status` on `GET /products`). A switched-off product can be found and switched back on. Merged products stay under Merge History. |
| D-002 | Merge refuses products of different kinds (`product_merge.py`); the target list offers only the same kind. |
| D-003 | Shared DataTable moves back to the last existing page when results shrink (every table in the app). |
| D-004 | New SKUs are trimmed; a SKU that differs only by case or spaces is refused. |
| D-005 | Without edit rights a product opens read-only as "Product Details" (inputs disabled, no Save). |
| D-006 | Product and HSN search take `%` and `_` literally (`app/utils/search.like_contains`). Other list searches still need checking page by page. |
| D-007 | Message reads "SKU 'X' already exists". |
| D-008 | Empty messages fit the situation: "No products match." for a search or filter; the Add hint only for people who can add. |
| D-009 | The list loads up to 1,000 products and shows the true total ("Showing N of M — search to narrow" past that). |
| D-010 | Sidebar shows the signed-in user's name (or email), their initial and their company. `/auth/me` now returns `full_name`. |
| D-011 | Below desktop width the sidebar becomes a slide-in menu (☰ in the top bar) that closes after choosing a page; pages get the full width. |
| D-012 | Product create, edit (changed fields with before and after) and switch-off are written to `audit_logs`. |
| D-013 | Migration 086: HSN codes record the company that added them. A company may change or delete only its own codes that no other company uses (checked by a database function, so it holds with row-level security on). Existing codes are read-only for companies; Master Data shows them as "Shared". |
| D-014 | The merge target list loads separately (same kind, active), whatever the table is showing. |
| D-015 | Migration 086 gives the 5 default categories their kind; new companies get them with a kind. |
| D-016 | Warehouse panel shows "Couldn't load stock by warehouse. Try again" instead of ₹0. |
| D-017 | No warehouses: "No warehouses yet. Add one under Master Data…". |
| D-018 | A warehouse tile opens Stock Balance filtered to that warehouse (`?warehouse_id=`). |
| D-019 | Hub has cards for Fabric Stock, Fabric Dyeing and Fabric Reports; Products card wording updated. |
| D-020 | Signing out and signing in clear the whole query cache. Session expiry already reloads the page. |
| D-021 | Stock Balance (and any DataTable given `error`) shows the load error with Try again, not "No records found." |
| D-022 | Filter product lists include switched-off products, marked "inactive". |

**Test-suite fix:** 22 places in 7 test files picked "the first user" without an order, so they broke once the QA users' rows moved. They now take the oldest user.


## 13. New feature: edit and delete POs and GRNs (requested 14 Dec 2026)

Not a QA defect: added on request ("Give options to Edit/Delete GRN, PO as well once created").

**When each action is allowed**

| Action | Allowed when | Otherwise |
|---|---|---|
| Edit PO (vendor, dates, notes, lines) | Draft or Approved, nothing received, no GRN made against it, no yarn sent to a knitter | Refused with the reason; use Cancel or Close |
| Delete PO | The same, and also when Cancelled | Refused with the reason |
| Edit GRN | As before (permission `purchase.grn_edit`) | — |
| Delete GRN | No payment or debit note against it, and none of its stock issued, moved, adjusted or reserved | Refused with the reason |

- An approved PO edited by someone who can't approve goes back to Draft for approval again.
- Deleting a GRN removes its stock-in rows and batches and lowers its PO lines' received quantity. The PO status follows (for example, Received back to Partial or Approved).
- A deleted PO is kept in the database (`deleted_at`) and hidden from lists. A deleted GRN is removed. Both are written to the audit log.
- PO and GRN numbers now continue from the highest number used, so a deleted number is never given out again.
- New permission `purchase.delete` (migration 087), given to every Administrator role. Other roles can be given it in Roles & Permissions.

**Where the buttons are:** PO list rows (Edit, Delete), PO page (Edit PO, Delete PO), GRN list rows (Edit opens the GRN page with its edit form, Delete), GRN page (Delete GRN next to Edit GRN). The buttons show only to users with the permission, and only while the action is allowed.

**Checks:** 6 backend tests (`tests/test_purchase_edit_delete.py`) and a browser run (`qa-evidence/harness/po-grn-edit-delete.mjs`, 14 of 14 passed, on local QA Co A data).


## 14. Fixes for page 4, `/inventory/transactions` (approved 14 Dec 2026)

| Defect | Fix |
|---|---|
| D-023 | The page asks the server for one page of 50 at a time and shows the true total, "Showing 51–58 of 58" and Previous / Next. Filters and search run on the server, so they cover every movement, not just the loaded ones. |
| D-024 | A failed load shows the error with Try again; the count shows "—". |
| D-025 | New Product and Warehouse dropdowns (SearchableSelect), From / To dates and a search box (product name, SKU or notes; `%` and `_` taken literally). A "Clear filters" link resets them. API: new `q` parameter. |
| D-026 | Tabs: the five base kinds plus any other kind the company has (new `GET /inventory/transaction-types`), e.g. "Batch Split". |
| D-027 | Reference column: a readable label ("GRN", "Manual entry", "Material issue"…) and the document number linked to its page. API: `reference_id`, `reference_number`, `reference_link` (`backend/app/services/stock_references.py`, 13 kinds of document). |
| D-028 | Dates as "14 Dec 2026", quantity with its unit ("+1 pcs"), heading "By". |
| D-029 | Unit Cost and Total columns are hidden for users without `inventory.value`. |

**Retest (14 Dec 2026):** 23 of 23 passed (`qa-evidence/harness/transactions-retest.mjs`): 17 page cases and 6 dropdown cases (product list and SKU search, filtering by product, no other company's products, warehouse combined with product, clearing, date range). Backend test `test_transaction_log_pages_searches_and_names_its_documents` checks paging, search, the GRN reference and link, the unit, the kinds list and company isolation.

**Not changed:** `/reports/inventory/stock-movement` reads the same API without paging, so it also stops at 50 rows. It is left for its own page test.


## 15. Change: record a lot's output by SKU, and cost it fairly (requested 15 Dec 2026)

Not a QA defect: raised from LOT/26/0002 ("there will be many SKUs after production… here we can only enter 1 as a whole").

**What was wrong**
- Record Output took one product and at most one SKU per save, so a lot with many sizes and colours needed one save per SKU.
- The lot's cost per piece is its actual cost ÷ first-quality pieces recorded *so far*. The first output saved carried the whole lot's cost (LOT/26/0002: ₹7,17,494 ÷ 100 pcs = ₹7,174.94 a piece). Outputs recorded later got a lower cost, but the earlier ones kept the high one.

**What changed**
- Record Output is now a table, one row per SKU: SKU, colour, size, planned, first quality, rejected, with a totals row.
  - The product defaults to the lot's style product. The unit defaults to the product's unit, else pieces; the warehouse to the only warehouse, if there is one.
  - Only the lot's colours and sizes are shown, in colour then size order; "Show all N SKUs" lists the rest. There is a search by SKU, size or colour.
  - "Fill planned quantities" copies the lot's planned pieces per colour and size.
  - Saving is blocked with no quantity or a negative one. The button shows the total ("Record 30 pcs").
- One save makes one output (and one stock batch) per SKU with pieces: new `POST /production/outputs/batch` (`production.create`). The old single-output endpoint still works.
- **Costing:** with the unit cost left blank, every SKU is valued at the lot's actual cost ÷ all first-quality pieces recorded, including the ones being saved. Each time more output is recorded, earlier outputs whose stock hasn't moved are re-valued to the new cost per piece (output, stock row and batch). Stock that has already been sold, issued or moved keeps the cost it went out at. A unit cost typed in is kept and never re-valued (new column `production_outputs.cost_is_manual`, migration 088; existing outputs count as automatic).
- The lot page's output list now shows each output's SKU.

**Checks**
- Backend test `tests/test_lot_outputs.py`: refused cases (nothing entered, a SKU from another product, the same SKU twice, no SKU on a product that has SKUs); 2 SKUs at ₹10,000 ÷ 100; a moved batch keeps its cost; untouched batches follow; a typed cost is kept; product cost price follows.
- Browser run `qa-evidence/harness/record-output.mjs` on local QA Co A (style with 3 colours × 3 sizes, lot planned for 2 colours, ₹12,000 cost): all 20 checks passed (15 page, 3 dropdown, no console errors, no server errors), the dropdown checks being (warehouse list and search, unit default, product list of finished goods only). Saving Black-S 10 (2 rejected) and White-M 20 made 2 outputs at ₹400; then 30 more pcs re-valued all three to ₹200, and the product cost price to ₹200.

**For LOT/26/0002 on the live site:** its 100-pc output stays at ₹7,174.94 until the next output of that lot is recorded after this goes live. Then, if those pieces are still untouched in stock, they are re-valued with the rest. The lot's cost per piece also falls as more pieces are recorded.

**Not changed (open):** costs added after an output is saved (later stage bills, additional costs) reach existing outputs only when the next output of the lot is recorded. Re-valuing on every cost change, or when the lot is closed, is a possible follow-up.


## 16. Fixes for page 5, `/inventory/stock-movement` (approved 15 Dec 2026)

| Defect | Fix |
|---|---|
| D-030 | The API takes only positive quantities for stock in, stock out, transfer, add and reduce. A Replace count can be 0, but never negative. The page shows "Enter a quantity of 0 or more" and Submit stays disabled. |
| D-031 | A stock-out of 0 is refused with a message (422), not a 500. The stock-out service also refuses 0 for any other caller. |
| D-032 | New SKU dropdown for products with colour, size or dia SKUs (searchable, clearable; blank = general stock). The stock goes in and out under that SKU, and the balance shown is that SKU's. The API refuses a SKU of another product or a switched-off SKU. |
| D-033 | The Material Type dropdown is gone. The stock's kind is taken from the product ("Kind: Fabric" under the product), and the API ignores any kind sent. |
| D-034 | The unit is the product's own unit, shown read-only. The API refuses any other unit ("… is kept in kg. Enter the quantity in kg."). There is no unit conversion, so a product with no unit set still lets you pick one. |
| D-035 | After saving, the current balance, Stock Balance and Transaction Log reload. |
| D-036 | The form lists switched-on products only. The API refuses stock into a switched-off product. The report filters still list switched-off products (D-022). |
| D-037 | **Decision: no future dates.** The date picker stops at today and the API refuses later dates. "Today" is today in India time, so early-morning entries aren't refused because the server runs on UTC. Shared check in `backend/app/utils/dates.py`, for reuse on other pages (D-051). |
| D-038 | To Warehouse no longer offers the From warehouse; changing From clears a clashing To. The Unit Cost box is gone from Transfer, because stock moves at its own batch cost. |
| D-039 | **Decision: one permission per movement type.** Stock In needs `inventory.receive`, Stock Out `inventory.issue`, Transfer `inventory.transfer`, Adjust `inventory.adjust`. The page shows only the tabs a user may use and opens with any one of them. Migration 089 gives all four to every role that had `inventory.create`, so nobody loses access; take any away in Roles & Permissions. `inventory.create` still covers dyeing. |

**Retest (15 Dec 2026):** 25 of 25 passed (`qa-evidence/harness/stock-movement-retest.mjs`, local QA Co A). This covers each defect through the API and the page. The dropdown checks: SKU list and search, switched-off products hidden, To Warehouse without From. Also checked: no console errors and no server errors. The test stock-in of 0.5 kg was reversed with a stock-out.

Backend tests `tests/test_stock_movement.py` (4): positive quantities and the 0 stock-out; kind, unit, switched-off product and future date; stock under its SKU and a foreign SKU refused; each permission allows its own type only, and `inventory.create` alone no longer moves stock.


## 17. Fixes for page 6, `/inventory/fabric-stock` (approved 15 Dec 2026)

| Defect | Fix |
|---|---|
| D-040 | `/inventory/batches`, `/inventory/stock-by-sku`, `/inventory/batches/{id}` and `/inventory/fifo-sources` send costs and values only to users with `inventory.value`; for others they are blank. The page hides the FIFO value card, the cost and value columns, and the costs in the batch window. |
| D-041 | A failed load shows "Couldn't load the stock" with Try again, in the list and in the batch window. Letters in the GSM box show "GSM is a number" and are not sent, so the list isn't emptied. |
| D-042 | Clicking a SKU opens only that SKU's batches (new `variant_id` filter; `none` = the item's stock with no SKU). "all SKUs of this item" goes back to the whole item. |
| D-043 | New Packing tab. |
| D-044 | `%` and `_` typed in search, colour, count or fabric type are taken literally. |
| D-045 | In the batch window, each movement's document number links to its page (GRN, material issue, fabric production, dyeing…), as do the source GRN, its PO and the garment lot. |
| D-046 | The Transfer / Adjust button shows only to users who may transfer or adjust, and opens the Transfer tab (Adjust if they can only adjust). |


## 18. Fixes for page 7, `/inventory/dyeing` (approved 15 Dec 2026)

| Defect | Fix |
|---|---|
| D-047 | The dyeing list and detail send grey cost, rate, dyeing charge and cost per kg only to users with `inventory.value`. The page hides the Cost column and costs in the detail. |
| D-048 | Clicking a dyeing opens it. **Correct** reopens the form filled in: saving takes the dyeing's stock back and books it again from the new figures, under the same number. **Cancel dyeing** (with an optional reason) returns the grey fabric and removes the dyed batches; the record stays, marked Cancelled, with who, when and why. Both are refused once any dyed fabric has been used, moved or reserved ("record a stock adjustment instead"). Each create, correction and cancel is written to the audit log. API: `PUT /inventory/dyeings/{id}`, `POST /inventory/dyeings/{id}/cancel`; migration 090 adds the status columns. |
| D-049 | **Decision: at most a 10% weight gain.** More is refused by the API and flagged in the form with Save disabled ("500 kg received from 0.5 kg sent is more than a 10% gain, at most 0.55 kg"). Losses are not limited. |
| D-050 | A failed load shows "Couldn't load the dyeings" with Try again. |
| D-051 | Future dates are refused (same India-time check as page 5); the date picker stops at today. |
| D-052 | The Dyer list offers job workers and the company's own vendor types, not suppliers, transporters or agents. The API refuses those too. |
| D-053 | Dates as "15 Dec 2026". The list is paged (50 at a time, "Showing x–y of N") with search (number, fabric, SKU, dyer, notes), fabric, status and date filters, and Clear filters. |

**Retest (15 Dec 2026):** 37 of 37 passed (`qa-evidence/harness/p6-p7-retest.mjs`, local QA Co A, owner and viewer): 14 on page 6, 21 on page 7, plus no console errors and no server errors. Dropdowns checked: warehouse filter, Dyer list (job workers only), status and fabric filters. Each run records one 1 kg dyeing, corrects it and cancels it in the browser, so QA Co A's grey stock is unchanged and cancelled test dyeings stay in its list. A job worker "QA Dyeing Works" was added to QA Co A for the Dyer check.

Backend tests: `tests/test_fabric_stock_qa.py` (costs hidden, SKU filter, literal search, document links) and `tests/test_dyeing_qa.py` (3: gain limit, future date and supplier refused; correct and cancel with stock and audit checks, and refused once dyed fabric is used; costs hidden and list search/paging).

**Also fixed while doing this:** the audit-log helper (`app/services/audit.py`) failed when a field was in the new values but not the old; and migration 089's id was longer than the 32 characters `alembic_version` allows, so it was renamed `089_inventory_move_perms` before it was ever deployed.

## 19. Fixes for page 8, `/inventory/fabric-reports` (approved 15 Dec 2026)

| Defect | Fix |
|---|---|
| D-054 | Without `inventory.value`, the server leaves the money columns and totals out of every report. This applies to the screen, Excel and PDF alike (`hide_money` in `app/services/fabric_reports.py`). The viewer still sees quantities, ages and batch details. |
| D-055 | Valuation, ageing and the yarn report take the item and SKU from the stock rows, not from the batch. Batches with no item linked are now valued. The Fabric Stock page's batch query has the same fix. On the local PERFECT APPAREL copy, valuation now equals stock on hand: 1,691.5 kg of yarn and 1,936.25 kg of fabric. **The two unlinked batches were not changed.** |
| D-056 | **Decision: full yarn layout.** The yarn report is now "Yarn Purchase & Consumption" with these columns: Opening (stock and FIFO value at From), Bought, Other in, Used in fabric, Issued to lots, Other out, Closing (stock and FIFO value at To). Every movement falls in exactly one column, so opening + in − out = closing. Batch splits and transfers move stock inside the company and are left out. |
| D-057 | Cost per Kg counts Made, Bought, Dyed and Other batches, with a Dyed / kg column. A batch's quantity is what it first received, including opening splits. Batches that only moved stock are left out, so no row shows 0 kg with a price. |
| D-058 | Consumption by Lot adds Net used and Net value (issued less returned). The totals are Issued, Returned, Net used and Net value. |
| D-059 | A failed report list shows the error with Try again. An unknown report shows "Report not found" with a button to open the valuation. A failed report has Try again. |
| D-060 | "As of" and the default range use India time. As-of exports are named "…_as_of_20261215". The From and To dates are kept in the URL, so a reload, a shared link or a switch to another report keeps them. The To date stops at today, and a typed future date is pulled back to today. The date bar is shared with the Retail reports, so they get the same limit. |
| D-061 | Fabric Production and Wastage list only started or finished work: no drafts and no pending steps. An unknown export format is refused with 422. |

**Retest (15 Dec 2026):** 28 of 28 passed (`qa-evidence/harness/fabric-reports-retest.mjs`, local QA Co A, owner and viewer, read-only). It covers:
- the viewer seeing no costs, in the API, the screen and Excel;
- valuation matching Fabric Stock;
- the new yarn, cost-per-kg and lot columns;
- the as-of date and file names;
- the range kept on reload and on switching reports;
- the future To date;
- the error states with Try again;
- no unexpected console errors.

The yarn and fabric-production reports were also checked read-only on the local PERFECT APPAREL copy. All 6 yarns reconcile, and the 3 draft productions are no longer listed.

Backend test: `tests/test_fabric_reports_qa.py`. It covers:
- a batch with no item linked is valued and listed;
- the yarn report reconciles (opening 20, out 5, closing 15; ₹1,000 → ₹750);
- the viewer gets no money columns, in JSON or Excel;
- the India-time as-of date and file name;
- the unknown format is refused.

## 20. Fixes for page 9, `/inventory/lots` (approved 15 Dec 2026)

| Defect | Fix |
|---|---|
| D-062 | Each lot's stock is its ins less its outs. "Qty received" (the first receipt, not counting transfers) and "In stock" are shown for every type, yarn included; "Used up" when nothing is left. The lot API (`GET /materials/lots`, `/materials/lots/{id}`) returns `stock_qty`, `received_qty` and `received_date`. |
| D-063 | Search runs on the server, over every lot. It matches lot number, item name or code, SKU, colour, invoice, supplier, supplier batch and specification; typed % and _ are literal. The header counts the matches, and paging restarts at 1. |
| D-064 | One server pager, "Showing 1–50 of 72", with Previous / Next. The table no longer pages again inside it. A Sort dropdown (Newest first, Oldest first, Lot number A–Z / Z–A) sorts on the server. |
| D-065 | Without `inventory.value`, the list, the lot API and the link-item response leave `unit_cost` blank, and the Rate column is hidden. A rate of 0 shows as "—". |
| D-066 | A failed load shows the error with Try again, never the "No lots" text. A user without `materials.view` who opens the page directly sees "You don't have access to material lots." |
| D-067 | `page` must be at least 1, and `page_size` between 1 and 200 (422 otherwise). |
| D-068 | Tabs for Packing and Finished goods; labels from one map ("Finished good"); new subtitle. |
| D-069 | New columns: Item / SKU, Warehouse, Received date, Supplier. Quantities carry the item's unit; if the item has none, the unit recorded on its stock rows is used. The empty text now says where lots come from (GRN, Stock In or the Create menu), and a search with no match says so. |

**Retest (15 Dec 2026):** 26 of 26 passed (`qa-evidence/harness/material-lots-retest.mjs`, local QA Co A, owner and viewer, read-only). It covers:
- every lot's stock against the ledger;
- no rates without `inventory.value`;
- bad paging;
- one pager, both pages;
- the Sort dropdown: options, search, and sorting across all lots;
- search by a page-2 lot, item name and SKU, and the no-match text;
- the Packing and Finished goods tabs and labels;
- FAB00005 received 2 kg, in stock 0.5 kg;
- the new columns and units;
- the error state with Try again;
- the no-access message;
- opening a lot, the phone layout, and no unexpected console errors.

Backend test: `tests/test_material_lots_qa.py`. It covers:
- stock after 10 in and 4 out is 6;
- server search by item name, with "_" taken literally;
- rates hidden in the list and on one lot without `inventory.value`;
- bad paging refused;
- the sort.

## 21. Fixes for page 10, `/inventory/lots/[id]` (15 Dec 2026)

From this page on, fixes go ahead without a separate approval (user, 15 Dec 2026: "Whatever you find, fix them all and then move to next page").

| Defect | Fix |
|---|---|
| D-070 | **"This lot" card** shows Received, In stock ("Used up" at 0), Warehouse, Received on, Supplier, Brand, Invoice No. and date, and Rate per unit (only with `inventory.value`).<br>**"Source and movements" card** (with `inventory.view`) shows where the lot came from, with a link: the GRN and PO, the fabric production, or the dyeing / output / manual entry with its note. It also shows the garment lots it was used in, what it was made into, its reservations, and every movement with links.<br>The view is a shared component (`components/inventory/batch-history.tsx`), now used by both this page and Fabric Stock's batch window. |
| D-071 | 404 or a bad id: "Lot not found". 403: "You don't have access to material lots". Anything else: the error with Try again. It doesn't retry on 403 / 404 / 422. |
| D-072 | "Linked item" card for every lot type ("Linked yarn / fabric / trim / packing / finished good"), listing items of that type. The existing rule stays: a lot that has stock can only point at the item its stock is under. |
| D-073 | Options show the item code, and search matches it. There's a clear (×) when unlinking is allowed. "Linked to X." / "Unlinked." confirm the save, and errors show in red. |
| D-074 | Rate labelled per the item's unit ("Rate / kg"). Invoice date as "10 Dec 2026". Type labels shared with the list ("Finished good"). "Back to lots" is a link to `/inventory/lots`. |

**Retest (15 Dec 2026):** 26 of 26 passed (`qa-evidence/harness/lot-detail-retest.mjs`, local QA Co A). It covers:
- **FAB00002 (from a GRN):** 20 kg received, 18 in stock, Fabric Store, QA Vendor One, the GRN link and 2 movements.
- **FAB00005:** its source is "Dyed · Dyeing DY00002" with a link.
- **FG-00001:** its source is production output OUT00001 with a link.
- **PKG-00001:** shows "Used up", and has the link card offering only its own packing item.
- **Link dropdown:** code shown and searchable, link and unlink both confirmed.
- **Error states:** server error with Try again, unknown and bad ids, and the viewer's no-access message.
- **Back link** on a direct visit.
- **Fabric Stock's batch window** still shows source and movements.
- **Phone layout,** and no unexpected console errors.

This page needed no backend change: the lot API fields came with D-062 and the link API already accepted every lot type.

## 22. Fixes for page 11, `/production` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-075 | The hub has all 7 Production pages, in three groups:<br>• **Set up:** Styles, Size Charts.<br>• **Make:** Yarn to Fabric, Production Lots.<br>• **Records:** Material Issue Slips, Production Output, Dashboard. |
| D-076 | The workflow strip is Style → Yarn to fabric → Production lot → Material issue → Output, each a link. The descriptions say where things are done: issues and output are recorded from the lot page. The fragments are keyed. |

**Retest (15 Dec 2026):** all checks passed (`qa-evidence/harness/production-hub.mjs`, output in `qa-evidence/production-hub-retest/`). It covers 7 of 7 pages carded, 5 of 5 workflow steps linked, every card opening a working page, the phone layout, no console errors and the viewer.

## 23. Fixes for page 12, `/production/styles` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-077 | New Style only with `production.create`; the edit pencil column only with `production.edit`. The empty text offers to create a style only to those who can. |
| D-078 | A failed load shows the error with Try again; the count shows "—". |
| D-079 | `GET /production/styles` adds `product_name` and `product_code`. The list has a "Finished item" column ("Not linked" in amber when there is none), a line "N active styles have no finished item linked", and Active / Inactive / All tabs (Active by default). Search also matches the item name and code. |

**Retest (15 Dec 2026):** 21 of 21 passed (`qa-evidence/harness/styles-list.mjs`, output in `qa-evidence/styles-list-retest/`). Backend test: `tests/test_styles_list_qa.py`, which checks the item name and code on the list and that Company A doesn't see B's styles.

## 24. Fixes for page 13, `/production/styles/new` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-080 | The form uses `parseApiError`. `parseApiError` now names the field of a validation reply ("Fabrics row 1, consumption: should be 0 or more"); this helps every form. |
| D-081 | The save error shows in the sticky save bar, in place of the size / colour summary. |
| D-082 | Create and update refuse a name or code another style of the company has (any case, spaces trimmed). A product is linked only if no other style makes it, whether picked or matched by code. Copies get "(Copy)", "(Copy 2)", … |
| D-083 | `StyleCreate` and its row schemas have limits: amounts, quantities, rates and wastage 0 or more; tolerance and blend % up to 100; pieces per box 1 or more. Fabric source must be yarn or purchased; output unit one of Pieces, Dozen, Sets, Boxes (any case). Text lengths match the database. Blank text becomes empty. The form caps name, code, garment type, season and counts. |
| D-084 | A size or colour sent twice is kept once. |
| D-085 | A notice with Try again when any pick list fails to load. |

**Data:** the bad test styles the first run saved in QA Co A were removed (local only). No real company has a duplicate style name or code, or two styles on one product, so the new rules don't block any existing style.

**Retest (15 Dec 2026):** all passed. Browser: 52 of 52 (`style-form.mjs`, output in `qa-evidence/style-form-retest/`). It adds a check that a negative target price is refused with "Target price: should be 0 or more" in the save bar. API: 14 of 14 (`style-form-api.mjs`). Backend test: `tests/test_style_form_qa.py` checks the refused values, the duplicate name, code and product rules, that a matching unlinked item is still linked, that a style can be saved with its own name and code, and the copy names.

## 25. Fixes for page 14, `/production/styles/[id]` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-086 | "Style not found" for 404/422, "No access" for 403, else the server's message with Try again, each with a link back to the styles. No retries on 403/404/422. |
| D-087 | The style API (`GET`, create, update, clone) sends `size_name`, `colour_name` on sizes, colours, part colours and fabrics, `party_vendor_name` on costs, and `skus` (SKU and active flag). The page uses these; the master colours list is read only for the colour dots. |
| D-088 | A failed Clone shows the server's message under the header. |
| D-089 | `PATCH /production/styles/{id}/active` with `production.edit`. The style page has Deactivate (asks first) / Reactivate and says when a style is inactive. The New Lot pickers (Production Lots page and the Create menu) leave inactive styles out. Creating a lot from an inactive style is refused: "The style … is inactive. Reactivate it on its page to make a lot from it." |
| Also | The back arrow is a link labelled "Back to styles". Fabric source reads "From yarn" / "Purchased" instead of the raw value. |

**Retest (15 Dec 2026):** all passed. Browser: 37 of 37 (`style-detail.mjs`, output in `qa-evidence/style-detail-retest/`). It adds Deactivate → Inactive note → left out of the New Lot picker → Reactivate. `production.view` only: 5 of 5 (`style-detail-prodview.mjs`). Backend test: `tests/test_style_detail_qa.py` checks the names and SKUs for a `production.view`-only token, the toggle's permission and isolation, and that a lot can't be made from an inactive style but can once it is reactivated.

**Full backend suite (after pages 10–14):** 141 of 141 passed, one test per process. The 55 tests that touch styles or lots were rerun after the page 14 API change.

## 26. Fixes for page 15, `/production/styles/[id]/edit` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-090 | An edit page whose style didn't load shows "Style not found" (404/422), "No access" (403) or the server's message with Try again, plus Back to styles. The form is never shown. Save refuses to run in edit mode until the style has loaded into the form ("The style hasn't loaded yet, so it can't be saved"). No retries on 403/404/422. |
| D-091 | Sub-process rows keep their notes: loaded with the style and sent back on save. |

**Retest (15 Dec 2026):** 12 of 12 passed (`style-edit.mjs`, output in `qa-evidence/style-edit-retest/`). A no-change save now leaves the style exactly as it was. The page 13 form harness was rerun on the same build with no failures.

## 27. Fixes for page 16, `/production/size-charts` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-092 | `SizeChartCreate`: name trimmed, 1–100 characters; quantity 0 or more; a size listed twice kept once. The form caps the name at 100 and the quantity at min 0. |
| D-093 | Create and rename refuse a name another chart of the company has, ignoring case (422 `DUPLICATE_SIZE_CHART`), and the form shows the message. The page uses the shared `parseApiError`. |
| D-094 | Each row's size dropdown leaves out sizes chosen in other rows. |
| D-095 | Escape closes the form when no dropdown is open; the close button is labelled. |
| D-096 | A refused delete shows the server's message above the table. |
| D-097 | A failed load shows the error with Try again. The empty text invites creating a chart only for those who can. |
| D-098 | New Size Chart only with `production.create`; Edit only with `production.edit`, Delete only with `production.delete`; the column is hidden when neither is allowed. Buttons are labelled with the chart name. |
| D-099 | The size chart API (list, create, update) sends `size_name` with every size; the list uses it. |

**Retest (15 Dec 2026):** 24 of 24 passed (`size-charts.mjs`, output in `qa-evidence/size-charts-retest/`). Backend test: `tests/test_size_charts_qa.py` checks the refused values, the trimmed name, a repeated size kept once, the case-insensitive name rule on create and rename, size names in the list, and that Company A sees none of B's charts. No real company has a chart that breaks the new rules.

## 28. Fixes for page 17, `/production/fabric-production` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-100 | The style dropdown shows the code, or the name when a style has no code, with the name as the second line. The shared `SearchableSelect` search treats a missing label as empty text, so one bad option no longer breaks the search in any dropdown. |
| D-101 | With a filter on, the empty text names it: "No cancelled fabric productions." |
| D-102 | A failed load shows the error with Try again. |

**Retest (15 Dec 2026):** 19 of 19 passed (`fabric-production.mjs`, output in `qa-evidence/fabric-production-retest/`). Frontend only; no backend change.

## 29. Fixes for page 18, `/production/fabric-production/[id]` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-103 | The fabric GRN refuses a colour with no dyed kg back ("hasn't come back from the dyer yet") and more than its ready kg ("Only 27 kg of Black is ready; 500 kg entered…"). The GRN form flags "More than the N ready" and disables Save GRN. |
| D-104 | Compacting needs the dyed fabric back first. It refuses sending more than is left to send ("Only N kg … is left to send for compacting (… came back, … already sent)"), more back than was sent, and a date back before the date sent. Send to compacting shows only while some dyed fabric hasn't gone yet. Its kg defaults to what is left, and more is blocked. |
| D-105 | The dyed kg back can't exceed the kg sent plus extra rolls, can't drop below what is already at compacting, and can't be dated before it was sent. This applies on create and on edit. The form flags "More than the N sent" and disables Save. Edits are checked before anything changes. |
| D-106 | PO yarn can't exceed the line's ordered kg plus its tolerance, counted across productions that aren't cancelled. The PO yarn dropdown shows "left N kg", and the form blocks more. |
| D-107 | The page shows "Fabric production not found", "No access", or the error with Try again, each with Back to fabric productions. 403 and 404 aren't retried. |
| D-108 | Messages appear in a notice at the bottom of the screen, which stays in view wherever you are on the page (`Notice` in `_parts.tsx`, rendered into the page body). A success fades after 4 seconds; an error stays until dismissed. |
| D-109 | One `RemoveButton` asks "Remove? Yes / No". It is used for fabric rows, PO yarn, knitting, colour lines, compacting, process steps and attachments, and each is labelled with what it removes. |
| D-110 | The knitter, dyer, compacting, delivered-to and job worker dropdowns offer active vendors only (keeping one already chosen) and can be cleared. |
| D-111 | The header shows the style name when the style has no code; Back is labelled. |

**Retest (15 Dec 2026):**
- **API:** 50 of 50 passed (`fabric-production-detail-api.mjs`, output in `qa-evidence/fabric-production-detail-api-retest/`).
- **Browser:** 60 of 60 passed (`fabric-production-detail.mjs`, output in `qa-evidence/fabric-production-detail-retest/`). The browser test now also checks compacting defaults and limits, clearing a vendor, and that Yes removes a step.
- **Backend test:** `tests/test_fabric_stages_qa.py` covers every new rule. It also checks that another production can't take PO yarn already used, but can once the production that used it is cancelled.
- **Existing tests:** the 5 tests in `tests/test_fabric_stages.py` still pass.

## 30. Fixes for page 19, `/production/lots` (15 Dec 2026)

| Defect | Fix |
|---|---|
| D-112 | The page fetches every page of lots (200 at a time) and shows the count ("· 53 lots"). |
| D-113 | Lot create and edit refuse bad values. Planned qty, size quantities, planned weight, target and actual selling price, cost amounts and rates must be 0 or more. Pieces per box must be at least 1. Text is trimmed and capped at its column (lot number 50, order ref 100, season 50, cost description 200). A cost needs a description, and blank text is stored as nothing (a blank lot number is generated). The form caps the text and sets min 0 on weight. |
| D-114 | Both lot modals show the server's message through `parseApiError`, naming the field (e.g. "Planned weight kg: should be 0 or more"). |
| D-115 | A failed load shows the error with Try again. Empty text depends on the case: "No cancelled lots.", "No production lots yet." or "No lots match …". |
| D-116 | Search by lot, style, order ref or season; every column sortable; delivery dates as "20 Dec 2026". |
| D-117 | Escape closes the New Lot modal unless a dropdown is open. The close button and each cost row's × are labelled. |
| (D-100 follow-up) | The shared `SearchableSelect` add-new check also treats a missing label as empty text. |

**Retest (15 Dec 2026):** 34 of 34 passed (`lots-list.mjs`, output in `qa-evidence/lots-list-retest/`).
- With `min=0`, the browser itself stops a negative rate or weight before saving, with its own message.
- A server refusal was simulated and is shown naming the field.

**Backend test:** `tests/test_lots_list_qa.py` checks:
- every refused value on create;
- blank text stored as nothing, with a generated lot number;
- the same limits on edit;
- that the list reports its total, so every page can be fetched.

## 31. Fixes for page 20, `/production/lots/[id]` (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-118 | The lot query no longer retries a 403, 404 or 422. The page shows "Lot not found", "No access" or "Could not load this lot" with the server's reason, Back to lots, and Try again (except when not found or no access). |
| D-119 | `StageCreate` / `StageUpdate`: name trimmed, 1–100 characters; planned, rate, sent, received and rejected 0 or more. |
| D-120 | `StageEntryCreate`: pieces and weights 0 or more, operator ≤ 200, machine ≤ 100. `add_stage_entry` refuses an entry when the stage's good + rejected + missing would exceed its pieces in, across all entries ("Good + rejected + missing (11) can't be more than the 10 pieces recorded in at …"). |
| D-121 | 0 or more on: size QC; cost, trim, fabric, yarn and packing actuals; lot materials; material issue planned qty and unit cost, with issued qty above 0; material returns; fabric processing rate, output and bill, with input above 0; challan received, rejected, missing and bill; worker daily rate. Challan out qty at least 1; expected return days 0 or more. Worker name ≤ 200, phone ≤ 20, role ≤ 100. |
| D-122 | Mistake log: description required; process ≤ 100, staff name ≤ 200, problem type ≤ 100. The stage must be one of this lot's (BAD_STAGE) and the staff one of this company's workers (BAD_STAFF). |
| D-123 | Fabric processing refuses an out date before the in date on complete and on edit (BAD_DATE). A challan can't be received before it was sent. |
| D-124 | Each of the 11 actions shows the server's reason: in its modal, under the challan row (bill), or in a dismissible banner under the header (reopen, delete mistake log). |
| D-125 | The page uses the shared `parseApiError`, which names the field (e.g. "Target sp: should be 0 or more"). Edit Stage, Delete lot and Issue Material use it too. |
| D-126 | Deleting a mistake log asks "Delete? Yes / No". |
| D-127 | Close, Back to lots, Remove material, Remove line and Delete mistake log are labelled. The delivery date shows as "20 Jan 2027". Every number input has `min=0`. Season, cost description, machine, custom stage name, process, staff name and defect reason are capped at the server's limits. Vendor pickers also hide inactive vendors on the page side; the API already leaves them out. |

**Retest (16 Dec 2026):**
- API: 55 of 55 passed (`lot-detail-api.mjs`).
- Browser: 31 of 31 passed (`prod-lot-detail.mjs`, output in `qa-evidence/prod-lot-detail/`), with no console errors. A load failure and a failed delete were simulated to check the messages.
- Full backend suite: 144 of 144 passed, plus the new test.

**Backend test:** `tests/test_lot_detail_qa.py` checks:
- the stage, entry, cost, worker, challan and fabric processing limits;
- the running entry total;
- mistake-log stage and staff checks, including another lot's stage;
- both date-order rules;
- that another company can't read the lot or log an entry on it.

## 32. Fixes for pages 21–25: slips, outputs and the production dashboard (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-128 | `/production/lots`, `/production/mis` and `/production/outputs` take page ≥ 1 and page size 1–200; anything else is a 422 that names the field. |
| D-129 | The slips and outputs lists fetch every page, 200 at a time. The lot page asks for up to 200 slips and outputs per lot. |
| D-130 | Both lists show the server's reason with Try again on a failed load. Empty text: "No material has been issued to production yet.", "No production output recorded yet." or "No … match …". |
| D-131 | Both lists: search (number, lot, stage or product, SKU, warehouse), every column sortable, a count, dates as "16 Dec 2026" (new shared `formatDate`). |
| D-132 | Lowering a return issues the difference back out of the batch the return went into (`mis_return`, "Return lowered on MIS …"). If that stock has already been used, the change is refused: "The returned stock has already been used elsewhere, so the return can't be lowered by …". |
| D-133 | A field sent empty clears it; a field left out keeps its value (`model_fields_set`). |
| D-134 | Slip page: no retry on 403, 404 or 422; "Slip not found" / no access / error with Try again; the lot links to its page; SKU under each material; date formatted; unit cost with paise (new shared `formatRupees`); Back labelled. |
| D-135 | Outputs list: Product / SKU column; the description says output is recorded from the lot page. |
| D-136 | Output page: as D-134, plus the SKU under the product and "Entered by hand" for a typed-in cost. |
| D-137 | A lot's cost variance is empty (shown "—") until it has an actual cost. The total variance covers those lots only, and the card says "Cost Variance (costed lots)". |
| D-138 | ₹ on every money figure (variance shows −₹ when over plan); "Lots (not cancelled)"; every column sortable; search by lot, style, customer or status; error with Try again. |

**Retest (16 Dec 2026):**
- `mis.mjs`: 38 of 38. The return amounts now follow each slip line's size, because FIFO splits an issue across batches.
- `outputs.mjs`: 24 of 24.
- `prod-dashboard.mjs`: 14 of 14.
- No console errors on any page.

**Backend test:** `tests/test_production_lists_qa.py` checks:
- returns going up and down move the batch's stock by the difference;
- clearing a value, and the issued limit;
- lowering a return whose stock is gone is refused, and nothing changes;
- paging limits on all three lists;
- no variance on a lot without actual cost, and the total covers costed lots only;
- company isolation on the dashboard.

## 33. Fixes for pages 26–28: Sales hub and price lists (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-139 | Hub: Customers, Returns and Price Lists cards; a "Return (if any)" step in the workflow strip; keyed fragments. |
| D-140 | `PriceListCreate` / `Update`: name trimmed, 1–200 characters; valid-to can't be before valid-from, checked against the saved dates on a partial update. |
| D-141 | Saving a list as default clears the flag on the company's other lists. A duplicate name (any case) is refused with 409 "A price list named “…” already exists". A name can't be cleared on edit. |
| D-142 | Price items: unit price > 0, discount 0–100, min qty ≥ 0, max ≥ min, date order. The variant must be one of the product's (422). The customer must be the company's (404). On edit, product, price, min qty and discount can't be cleared (an empty value is ignored). |
| D-143 | The list header is a div with a separate labelled expand button. Edit and Delete are labelled. |
| D-144 | Shared `parseApiError` on every form. The delete modal stays open with the reason ("Deleting…" while it runs). Deleting a price asks Yes/No first. The list, prices and history show error states with Try again. The Add/Edit Price form blocks bad values with a message before saving. On edit, an emptied optional field is sent as null so it clears. |
| D-145 | Detail page: no retry on 403/404/422; "Price list not found" / no access / error with Try again; price with paise (`formatRupees`); Back labelled. |

**Retest (16 Dec 2026):**
- `sales-hub.mjs`: 10 of 10.
- `price-lists.mjs`: 45 of 45. The client checks now catch a 150% discount before saving. The script checks that, and uses a forced 422 to check that a server refusal is still shown.
- No console errors on either page.

**Backend test:** `tests/test_price_lists_qa.py` checks:
- list name, date, default and duplicate rules;
- every price-item limit, the variant and customer checks, and that required fields can't be cleared;
- company isolation.

**Cleanup:** the test price lists ("QA PL …", 9 lists, 12 prices) were removed from QA Co A after the retest.

## 34. Fixes for pages 55–56: quotations (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-146 | Convert builds proper order lines (in quotation order) and keeps the quotation's tax type unless told otherwise. New `QuotationConvert` body: order date not before the quotation date, expected delivery not before the order date. |
| D-147 | Line limits: qty > 0, price ≥ 0, discount and GST 0–100, HSN ≤ 8, description ≤ 500; at least one line; notes and terms ≤ 5000. The variant must be the product's ("Line n: …"). Valid until can't be before the date, on create or edit. |
| D-148 | Detail page shows the lines (product, SKU, qty, price, disc, GST, total) and the tax summary. Actions by status and permission: Edit, Mark as Sent, Approve, Reject (Yes/No), Convert to Order, View Sales Order. An action's refusal shows in a dismissible banner. The PDF refreshes after a change. New `POST /sales/quotations/{id}/reject` (`sales.approve`). |
| D-149 | 404 for an unknown quotation; 409 naming the current status for a wrong-state action; list paging page ≥ 1, size 1–200. |
| D-150 | List fetches every page, then filters, searches and sorts on screen; tab counts; dates formatted; error with Try again. |
| D-151 | New Quotation rebuilt on `ModalShell`: variant and Disc % per line, client checks, the server's reason on a refusal, running totals, product defaults (unit, HSN, GST), better price suggestion, all customers and products, opens the new quotation after saving. |
| D-152 | `PdfDocumentPage` gains `errorStatus`, `errorText`, `onRetry` and `backLabel`; shared `errorStatus` / `retryUnlessClientError` in `lib/api-error.ts`. |

**Retest (16 Dec 2026):**
- `quotations.mjs`: 75 of 75. This covers sending, editing, converting through the UI (it opens the new order) and the converted page's link to its order.
- No console errors.

**Backend test:** `tests/test_quotations_qa.py` checks:
- every line and date limit;
- paging;
- totals for intrastate and interstate quotations;
- 409 and 404 errors;
- reject;
- convert: the tax type is kept, the lines and SKU come across, the order links back, and a quotation converts only once;
- after converting, no edits;
- company isolation.

**Full backend suite:** 149 of 149 passed (one test per process).

**Test data:** QA Co A now has "QA Cust …" customers and their quotations (QT00011 onward), and the sales orders converted from them. QA Co B has "QA Cust B …" customers.

## 35. Fixes for pages 57–58: sales orders (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-153 | `SOItemCreate` / `SalesOrderCreate` limits as listed; the variant is checked ("Line n: …"). Convert now explains an old quotation line the order can't take ("Line n of this quotation can't go on an order (…). Fix the quotation first.") instead of failing. |
| D-154 | New `PATCH /sales/orders/{id}`; 404 / 409 errors with the order number and status; paging limits; stock-check quantity > 0. |
| D-155 | List fetches every page; search (order, customer, buyer PO, status); every column sortable; Buyer PO and Delivered % columns; tab counts; no Processing tab; error with Try again. |
| D-156 | New Sales Order on `ModalShell` with the shared line editor; PO quantity and tolerance checked; the stock check uses the variant; opens the new order after saving. |
| D-157 | Detail page as described in the table above, plus the not-found state and Back label (D-152). |

**Retest (16 Dec 2026):**
- `orders.mjs`: 69 of 69. This includes Edit, Cancel (asks first), and Create Delivery Challan opening the challan form with the order chosen.
- `quotations.mjs` rerun after moving to the shared editor: 75 of 75.

**Backend test:** `tests/test_sales_orders_qa.py` checks:
- every line and header limit;
- the PO tolerance;
- paging and stock-check limits;
- edit and its date check;
- cancel once, then 409, and no edits after;
- 404 for an unknown order;
- company isolation.

`tests/test_sku_coverage.py` was rerun and passes.

## 36. Fixes for pages 59–60: delivery challans (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-158 | `create_delivery` checks the order's status, the date, each line's order and product, and the pending quantity per order line before any stock moves. Messages: "Sales order SO… is completed, so nothing more can be delivered on it.", "Only 3 of that order line is left to deliver, but 5 was entered.", "Line 1 isn't a line of sales order SO…". |
| D-159 | Product, variant (SKU) and unit come from the order line; the price too unless sent. The form sends the variant. |
| D-160 | `DeliveryCreate` / `DeliveryItemCreate` limits; 404 for an unknown order; paging limits. Challans now carry `sales_order_number`. |
| D-161 | The order list offers confirmed and partial orders with something pending. Lines default to pending, 0 leaves a line, and stock is shown for the SKU. More than pending is blocked. |
| D-162 | List rebuilt (every page, search, Order/Purpose/Qty columns, purpose tabs, error state, labelled packing-slip button). The packing-slip download is shared (`components/sales/packing-slip.ts`). |
| D-163 | Modal on `ModalShell` with labels, limits, plain numbers, the shared error parser and shortage figures. |
| D-164 | Detail page: not-found state, Back label, order link, packing and weight summary, Packing Slip button, plain quantities. |

**Retest (16 Dec 2026):**
- `deliveries.mjs`: 52 of 52.
- `orders.mjs`: 69 of 69. Its Create Delivery Challan check opens this form with the order chosen.

**Backend test:** `tests/test_deliveries_qa.py` checks:
- refusals leave stock untouched;
- two challan lines can't add up past the pending quantity;
- the ordered SKU leaves (another variant doesn't) at the order line's price;
- the order goes partial, then completed;
- a completed or cancelled order takes nothing;
- paging limits;
- company isolation.

`test_cross_tenant_routes` was rerun and passes.

## 37. Fixes for pages 61–62: invoices (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-165 | `create_invoice_from_delivery` locks the order, then refuses goods already billed. Messages: "Challan DC… is already on invoice INV….", "Sales order SO… is already invoiced in full on INV….", "Sales order SO… is already being billed by challan (INV…). Invoice its other challans instead." Older challan invoices saved without their order are found through the challan. |
| D-166 | The customer comes from the challan (or order); a different one is refused. A challan from another order is refused. A challan invoice always records its order. |
| D-167 | A challan or an order is required; unknown ones are 404; a draft or cancelled order can't be invoiced whole. A challan's amounts are rounded to the paisa. |
| D-168 | `InvoiceCreate`: due date ≥ invoice date; notes ≤ 5,000. The service refuses an invoice dated before its challan (or order). |
| D-169 | List paging limits (page ≥ 1, size 1–200); status must be unpaid, partial, paid or cancelled. Invoices now carry `sales_order_number` and `delivery_number`. |
| D-170 | New Invoice: bill a challan or a whole order. Picking one fills in the customer and order. The lists follow the customer and leave out invoiced challans and cancelled, invoiced or challan-billed orders; the purpose is shown for non-sale challans. The taxable value, GST and total are shown before saving. The due date follows the customer's credit days (the customer list now returns `credit_days`) until set by hand. |
| D-171 | List rebuilt: every page, search (invoice, customer, order, challan), Order, Challan and Due columns, readable dates, overdue marked, tabs with counts (Overdue replaces the never-used Cancelled), error with Try again. |
| D-172 | Modal on `ModalShell`, labelled Close, shared `parseApiError`, the problem shown before saving; opens the new invoice after saving. |
| D-173 | Detail: not-found state, Back label, due date, paid, taxable and GST split, overdue note, notes, links to the order and challan. |
| D-174 | Invoice PDF lines for a challan use the order line's price, discount and HSN, so they add up to the taxable amount. |

**Retest (16 Dec 2026):** `invoices.mjs` 63 of 63, run twice.

**Backend test:** `tests/test_invoices_qa.py` checks:
- a challan bills qty × the order price, less discount, plus GST, and records its order;
- the refusals above (twice, wrong customer, wrong order, nothing to bill, dates, notes, unknown ids);
- an order is billed whole or by challan, once; a cancelled order can't be;
- only the good invoices are saved;
- the PDF line carries the discount;
- paging and status limits;
- company isolation.

`test_deliveries_qa`, `test_sales_orders_qa`, `test_quotations_qa`, `test_cross_tenant_routes`, `test_purchase_sku` and the six `test_sku_coverage` tests were rerun and pass.

## 38. Fixes for pages 63–64: sales returns (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-175 | `SalesReturnItemCreate.quantity` must be more than 0. The remaining check sums every line for the same challan line, in this return and earlier ones: "Only 1 of that challan line is left to return (delivered 3, already returned 2), but 2 was entered." |
| D-176 | `create_sales_return` locks the challan and checks everything before any stock moves. On a challan return every line must be that challan's ("Line 1 isn't a line of challan DC…"), and its product, SKU and unit come from the challan line (a different one sent is refused). The customer comes from the challan; a different one is refused. The date can't be before the challan. A challan line can't be used in a return with no challan. A return with no challan still needs a customer, product and unit, a variant of that product, and a warehouse to restock. |
| D-177 | Items min 1 (422); reason ≤ 500, notes ≤ 5,000, line notes ≤ 500; 404 for an unknown challan; paging limits. Returns carry `delivery_number`; the PDF shows "Against challan". |
| D-178 | List rebuilt: every page, search (return, customer, challan, reason), Challan, Qty and Disposition columns, readable dates, error with Try again, a labelled PDF button that marks a failure. |
| D-179 | Modal on `ModalShell` with labelled Close and the shared error parser (a field error no longer crashes it). Only challans with something left to return are offered, with the returnable count. Lines show Delivered / Returned / Left with plain numbers. More than is left is blocked with a reason. Disposition is a `SearchableSelect`. The variant is sent. Opens the new return after saving. |
| D-180 | Detail: not-found state, Back label, challan link, pieces and stock value, plain quantities, ₹ costs, notes. |

**Retest (16 Dec 2026):**
- `returns.mjs`: 55 of 55, run twice.
- `deliveries.mjs` 52 of 52 and `invoices.mjs` 63 of 63 rerun; they share the challan data.

**Backend test:** `tests/test_returns_qa.py` checks:
- refusals leave stock untouched: zero, negative, more than delivered, another challan's line, another product, a non-returnable line, the wrong customer, an early date, no lines, two lines adding up past the challan, an unknown challan;
- a return sent without the variant brings the delivered SKU back, not the plain product;
- scrap is recorded without stock, and nothing more than is left can come back;
- paging limits;
- company isolation.

`test_deliveries_qa`, `test_invoices_qa` and `test_cross_tenant_routes` were rerun and pass.

**D-181 (found while cleaning up page 61's test data), Medium:** sales and finance documents were numbered "count of rows + 1". After any row is removed, the next save reuses a number that still exists and fails with a 500 on the unique index, for good. Purchase already numbers after the highest number used. Sales (QT, SO, DC, SR, INV) and finance (REC, VPY, CN, DN) now do the same. `test_invoices_qa` deletes an invoice and checks the next one saves with a new, highest number; with the old rule that check fails.

**Follow-up on page 52:** the Sales hub's Returns card said returns come "with credit notes"; they don't (credit notes are raised in Finance). The text now reads "Goods customers send back against a challan — put back into stock or written off".

## 39. Fixes for pages 65–67: Finance hub and customer payments (16 Dec 2026)

Page 65 (the hub) had no defects.

| Defect | Fix |
|---|---|
| D-182 | `create_payment` checks everything before saving: the customer exists; each invoice is this customer's, not cancelled, dated on or before the receipt, and takes no more than its balance. The invoices are locked while the receipt is applied. `PaymentCreate`: amount > 0; each allocation > 0; an invoice only once; allocations no more than the amount. Message example: "Invoice INV… has only ₹110.00 left to pay, but ₹250.00 was applied." |
| D-183 | Amount 15,2; reference and bank account ≤ 100; notes ≤ 5,000; 404 for an unknown customer or invoice; paging limits. |
| D-184 | Receipt lines carry `invoice_number`; receipts carry `applied_amount` and `advance_amount`. The receipt PDF shows the applied and advance amounts when part is an advance. |
| D-185 | New Receipt form: customer (with what each owes), date, amount, mode (searchable), reference, bank account, notes. The customer's open invoices are listed oldest first with balance; the amount is applied oldest first, and can be changed per invoice ("Apply oldest first again" restores it). Applied and advance totals are shown. Over-balance, over-amount and invoices dated after the receipt are blocked with a reason. Opens the new receipt. A new `GET /finance/open-invoices` (finance.view) lets finance users without Sales access use it. |
| D-186 | List rebuilt: every page, search (receipt, customer, reference, invoice), Invoices and Advance columns, readable dates and modes, error with Try again. |
| D-187 | Detail: not-found state, Back label, reference, bank account, the invoices settled (linked) with amounts, the applied total and the advance, notes. |

**Retest (16 Dec 2026):**
- `payments.mjs`: 63 of 63, run twice.
- `finance-hub.mjs`: 9 of 9.

**Backend test:** `tests/test_payments_qa.py` checks:
- the refusals above leave every invoice unpaid;
- unknown invoice or customer → 404;
- part payment, then one receipt settling two invoices with an ₹80 advance;
- a paid invoice takes nothing more;
- open invoices for a finance-only user;
- paging limits;
- company isolation.

**Full backend suite (16 Dec 2026):** 153 of 153, one test per process. `test_size_charts_qa` failed once only because the backend was restarted while it ran, and passes on rerun. `test_payments_qa` and `test_cross_tenant_routes` were run after the Finance changes and pass.

## 40. Fixes for pages 68–69: vendor payments (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-188 | `create_vendor_payment` checks everything before saving: the vendor exists; each GRN is this vendor's, not cancelled or draft, dated on or before the payment, and takes no more than its balance. The GRNs are locked while the payment is applied. `VendorPaymentCreate`: amount > 0; each allocation > 0; a GRN only once; allocations no more than the amount. Message example: "GRN GRN00006 has only ₹210.00 left to pay, but ₹250.00 was applied." |
| D-189 | Amount 15,2; reference and bank account ≤ 100; notes ≤ 5,000; 404 for an unknown vendor or GRN; paging limits. |
| D-190 | Payment lines carry `entry_number`; payments carry `applied_amount` and `advance_amount`. The voucher PDF shows the applied and advance amounts when part is an advance. |
| D-191 | New Payment form, sharing one component with New Receipt (`components/finance/settle-payment-modal.tsx`): vendor (with what each is owed), date, amount, mode, reference, bank account, notes; the vendor's unpaid GRNs oldest first, applied oldest first and editable per GRN; applied and advance totals; blocks with a reason; opens the new payment. A new `GET /finance/open-bills` (finance.view) lists unpaid GRNs for finance users without Purchase access. |
| D-192 | List rebuilt as D-186, with a GRNs column. |
| D-193 | Detail: not-found state, Back label, readable mode, reference, bank account, the GRNs settled (linked) with amounts, the applied total and the advance, notes. |
| D-194 | GRN output, open bills, Purchase summary, GRN register, Payable ageing and the AI assistant's vendor-outstanding tool work out the balance as total − paid, and leave out cancelled GRNs. GRN create sets the balance; GRN edit updates the balance and payment status, and refuses to go below what's paid: "₹X is already paid against GRN N, so its value can't go below that…". |

**Retest (16 Dec 2026):**
- `vendor-payments.mjs`: 63 of 63, run twice.
- `payments.mjs`: 63 of 63 again, after the receipt form moved to the shared component.

**Backend test:** `tests/test_vendor_payments_qa.py` checks:
- the refusals above leave every GRN unpaid;
- unknown GRN or vendor → 404;
- a new GRN owes its total;
- part payment, then one payment settling two GRNs with a ₹30 advance;
- a paid GRN takes nothing more;
- a paid GRN can't be edited below what's paid;
- open bills for a finance-only user;
- Payable ageing and Purchase summary are right even when the stored balance is stale;
- paging limits;
- company isolation.

A mutation check confirmed the test fails if Payable ageing goes back to the stored balance.

## 41. Fixes for pages 70–71: credit notes (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-195 | `CreditNoteCreate`: total > 0; amounts ≥ 0; the total must be taxable + GST (to the paisa); IGST or equal CGST + SGST, not both. `create_credit_note` checks the customer exists and, against an invoice: this customer's, not cancelled, dated on or before the note, the same kind of GST as the invoice, and no more than it still owes. The invoice is locked while the note is saved. Message example: "Invoice INV… has only ₹168.00 left to pay, so a credit note against it can't be ₹420.00. Leave the invoice out to keep it as credit on the customer's account." |
| D-196 | Amounts 15,2; reason ≤ 500; notes ≤ 5,000; 404 for an unknown customer or invoice; paging limits. |
| D-197 | A credit note against an invoice takes its total off the invoice's balance and sets its status (partial, or paid when nothing is left). Receipts (`create_payment`) and `GET /finance/open-invoices` now use the stored balance, so they see credits. The invoice output carries `credited_amount` on its detail; the invoice page and PDF show "Credit notes" when there are any. |
| D-198 | Credit notes carry `invoice_number`; the PDF says "None — credit on account" when there's no invoice. |
| D-199 | New Credit Note form as recommended. The GST rate and type follow the invoice when one is chosen (worked out from its tax); otherwise the rate is a searchable dropdown with a CGST + SGST / IGST choice. `GET /finance/open-invoices` also returns each invoice's taxable amount and tax so the form can do this. |
| D-200 | List rebuilt: every page, search, Invoice/Reason/Taxable/GST/Total columns, readable dates, error with Try again. |
| D-201 | Detail: not-found state, Back label, invoice link, taxable and GST split, reason, notes. |

**Retest (16 Dec 2026):**
- `credit-notes.mjs`: 62 of 62, run twice.
- `payments.mjs`: 63 of 63 again, after receipts moved to the stored balance.

**Backend test:** `tests/test_credit_notes_qa.py` checks:
- the refusals above save nothing and leave the invoice at ₹210;
- unknown invoice or customer → 404;
- a ₹42 note leaves ₹168 owed, shown on the invoice and in open invoices;
- a receipt can then take only ₹168, which settles the invoice;
- a settled invoice can't be credited;
- a note on account saves and both show in the ledger;
- paging limits;
- company isolation.

`test_payments_qa` passes on the stored-balance change.

**Full backend suite (16 Dec 2026, before this page):** 155 of 155, one test per process, including `test_vendor_payments_qa`.

## 42. Change request: Send early from a production lot (16 Dec 2026)

**Request:** a client sometimes wants one SKU of a lot urgently, so the worker sends those pieces before the other SKUs are finished. The lot should stay open until every SKU has gone, and the price of the early pieces should be kept for the lot's ROI.

**Decisions (agreed 16 Dec 2026):**
- It is a lot dispatch, not a sales challan (most lots have no sales order).
- Once a lot has an early send, it can't be marked completed until every planned SKU is received or sent. Close early (with a reason) still overrides.
- Each send's own price counts for those pieces; the rest of the lot uses the lot price, else the sales order price or MRP.

**What changed:**

| Area | Change |
|---|---|
| Data | Migration `091_lot_dispatches` (additive): `lot_dispatches` (number LDS00001…, date, customer, warehouse, notes) and `lot_dispatch_lines` (output, product, SKU, quantity, selling price per piece, stock-out). Row security on both; both registered for the company guard. |
| Send | `POST /production/lots/{id}/dispatches`: the lot must be open; the customer must be this company's (else 404); lines need quantity > 0 and price ≥ 0, one per SKU, SKUs of the lot's product. Each line is recorded as the lot's output (`create_outputs`, same checks and costing), then issued straight out of that same batch (`reference_type = lot_dispatch`), so stock is unchanged and the ledger shows in and out. |
| Costing | `_cost_lot_outputs` treats a batch whose only other movement is its own early-send issue as untouched, so sent pieces (issue included) are re-costed as the lot's cost per piece settles. |
| Progress | `GET /production/lots/{id}/sku-progress`: per SKU, planned (colour × size from the part colours, largest part; else the lot's sizes), received (first quality + rejected), sent early, short. |
| Close gate | `advance_lot_status` to completed is refused while any SKU is short, on lots with an early send. Message example: "3 SKUs are still short: …-M-Black (0 of 10), … Record or send them, or use Close early." |
| ROI | `compute_lot_cost_summary`: revenue = sent pieces × their own price + the remaining first-quality pieces at the usual price. Price per piece is the weighted result. Source reads e.g. "Early sends + set on lot". `dispatched_qty` and `dispatched_revenue` added to the cost summary. |
| Lot page | "Send early" cart (customer with add-new, warehouse, date; per SKU Planned / Received / Sent / Left, Qty, Price per piece defaulting to the lot price; cart total; blocks with the reason; server errors shown). "Sent early" card listing each send with lines and amounts. "SKU progress" card with short rows highlighted. ROI panel line "Sent early: N pcs · ₹X". The completion refusal shows in the existing "Not ready to advance yet" box. |
| Other | A product with no unit falls back to the pieces unit, as Record Output does. Delete was already refused for a lot with output. `test_sku_coverage` now lists the two new line schemas (both carry product name and SKU). |

**Harness `lot-dispatch.mjs` (local QA Co A / B), 62 of 62, run twice.** It covers:
- API refusals (no lines, zero quantity, negative or missing price, a SKU of another product, a repeated SKU, long notes, huge quantity) saving nothing;
- 404 for an unknown customer, another company's customer, an unknown lot; company B can't send from, or read, A's lot; a view-only user gets 403;
- the cart: rows, default price, the customer dropdown (options, no other company's customers, search, add-new opens the customer form with the typed name, cancel, clear), the warehouse dropdown (all options, search), blocks with reasons, totals, the over-planned warning, a server error shown, nothing saved on failure;
- after a send: the card, SKU progress, output recorded, stock unchanged, ROI line;
- completing blocked with the short list, then allowed once the rest is recorded; ROI at close ₹287.50 a piece (10 × ₹250 + 30 × ₹300 over 40) against ₹200 cost;
- no Send early on a completed lot; the API refuses it; the lot can't be deleted.

**Backend test:** `tests/test_lot_dispatch.py`:
- `test_send_early_keeps_stock_price_and_lot_open`: net stock unchanged; the sent pieces re-costed from ₹333.33 to ₹125 as the rest comes in; ROI ₹281.25 (30 × ₹250 + 50 × ₹300 over 80) with source "Early sends + set on lot"; a foreign SKU, a repeated SKU, an unknown customer or lot are refused; completing refused while M is short, allowed after; no send from a completed lot; close early bypasses the gate on a second lot.
- `test_send_early_line_rules`: zero, negative or missing quantity and price, and an empty cart, are refused by the schema.
- Mutation check: removing the gate, or ignoring the send price in ROI, makes the test fail.

**Local QA data left in place:** lots LOT/26/0024–0028 ("QA Send Tee …" styles), sends LDS00001–LDS00006, customers "QA LDS Cust …" (A) and "QA LDS B Cust …" (B).

## 43. Fixes for pages 72–73: debit notes (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-202 | `create_debit_note` checks the vendor exists and, against a GRN: this vendor's, payable, dated on or before the note, and no more than it still owes. The GRN is locked while the note is saved. Message example: "GRN GRN… has only ₹210.00 left to pay, so a debit note against it can't be ₹420.00. Leave the GRN out to keep it on the vendor's account." |
| D-203 | `DebitNoteCreate`: total > 0 (15,2); reason ≤ 500; notes ≤ 5,000. 404 for an unknown vendor or GRN; paging limits. |
| D-204 | New `app/services/payables.py`: what's owed on a GRN = total − paid − debit notes (`OWED_SQL`, `owed_expr`, `owed`, `settle`). Used by the GRN list and detail, open bills, vendor payments (which set the GRN's balance and status), payable ageing, purchase summary, GRN register and the AI tool `query_vendor_outstanding`. The GRN edit guard now counts debit notes: "GRN N already has ₹X paid and ₹Y in debit notes against it, so its value can't go below ₹Z (this change makes it ₹T)." |
| D-205 | Debit notes carry `entry_number`. |
| D-206 | New Debit Note form as recommended; the GRN picker shows what's left and the bill number; the balance after the note is previewed. |
| D-207 | List rebuilt: every page, search, GRN/Reason/Amount columns, readable dates, error with Try again. |
| D-208 | Detail: not-found state (no retry on 4xx), Back label, GRN link, reason, notes. |

**Retest (16 Dec 2026):** `debit-notes.mjs` 55 of 55, run twice. `test_vendor_payments_qa`, `test_credit_notes_qa`, `test_payments_qa`, `test_purchase_sku` and `test_cross_tenant_routes` pass on the shared balance change.

**Backend test:** `tests/test_debit_notes_qa.py` checks:
- the refusals above save nothing and leave the GRN at ₹210;
- unknown GRN or vendor → 404;
- a ₹42 note leaves ₹168 owed on the GRN, in open bills and in payable ageing;
- a GRN edit below paid + debited is refused, naming the debit notes;
- a payment can then take only ₹168, which settles the GRN; a settled GRN can't be debited;
- a note on account saves and both show in the vendor ledger;
- paging limits; company isolation.

Mutation check: ignoring debit notes in what's owed makes the test fail.

**Full backend suite (16 Dec 2026, after pages 70–73 and Send early):** 158 of 158, one test per process; `test_debit_notes_qa` was added after and passes on its own.

## 44. Fixes for page 74: GST, and GST on GRNs (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-209 | Migration `092_grn_gst` (additive): `purchase_entry_items.gst_rate` and `purchase_entries.intrastate`; GRNs that already carry tax get their rate filled from their own amounts (imported GRNs locally have no lines, so none changed). A GRN line's GST % is the one given on the line, else the PO line's, else none. IGST or CGST + SGST follows the PO when it carries tax, else the vendor's GSTIN state against the company's, else CGST + SGST. The GRN's CGST/SGST/IGST are set and its total is taxable + GST, which is what's owed to the vendor. Editing a GRN works it out again (a line's GST % can be changed); a GRN with no lines keeps its amounts. GST % must be 0–100. The GRN output carries the tax split; the GRN form has a GST % per line (from the PO line; for a picked product, its GST rate when the vendor has a GSTIN, else 0) and Taxable / GST / GRN total; the GRN edit form has a GST % column and the three totals; the GRN page shows Taxable, GST and Total; the GRN PDF lists CGST/SGST/IGST. |
| D-210 | Cards show tax: Output tax (sales tax less credit-note tax, with the split underneath), Input tax credit (GST on GRNs), Net GST payable or Credit carried forward. While loading or after a failure they show "…" or "—", not ₹0.00. |
| D-211 | New `GET /finance/gst/credit-notes` (date, number, invoice, customer, GSTIN, taxable, CGST/SGST/IGST, total); a Credit notes tab; their tax comes off output tax. |
| D-212 | Period dropdown (the last 24 months, this month by default, and Custom range with From / To). Every GST endpoint refuses From after To (422). |
| D-213 | Registers in date order; cancelled invoices and credit notes, and draft or cancelled GRNs, left out; readable dates; search (number, party, GSTIN); a totals row; Download CSV; tabs "Sales (output tax)", "Credit notes", "Purchases (input tax)"; error with Try again. |

**Retest (16 Dec 2026):** `gst.mjs` 45 of 45, run twice. It also covers the GRN GST: ₹525 on a 5% PO, ₹1,120 with IGST on an interstate 12% PO, a rate given on a GRN line without a PO, rates below 0 or over 100 refused, an edit to 12% (₹112), the bill paid in full, and an edit that would take it below what's paid refused. No regressions: `po-grn-edit-delete.mjs` 13/13, `grn-sku.mjs` 8/8, `vendor-payments.mjs` 63/63, `debit-notes.mjs` 55/55; the 41 GRN-related backend tests pass.

**Backend test:** `tests/test_gst_qa.py` checks the GRN GST cases above (PO rate, IGST, a line rate over the PO's, no PO with and without a rate, bad rates, edit, paid guard, a GRN with no lines keeping its amounts), the registers (GRN tax in the purchase register, date order, From after To refused on all three, a credit note on account with its tax), company isolation and 403 without finance access. Mutation check: zeroing GRN tax makes it fail.

**What this changes for users:** from now on a GRN's total includes the vendor's GST, so the amount owed to the vendor, vendor payments and payable ageing include it too. GRNs saved before this change keep their amounts (no GST); a GST % can be added to them by editing the GRN.

## 45. Fixes for page 119: Reports hub (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-214 | Search matches title, description and category; the input is labelled "Search reports". |

**Retest (16 Dec 2026):** `reports-hub.mjs` 9 of 9, run twice (it now also checks that "finance" finds the finance reports). Frontend-only change, so no backend test.

## 46. Fixes for page 120: Purchase Report (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-215 | Local calendar dates (`todayString()`, local first of month) on the Purchase, Sales and GST reports, the dashboard, the lot page forms (9 places), the GRN form and the PO form. `ReportPage` already used local dates. |
| D-216 | `purchase_summary` returns `debited_amount` (debit notes not cancelled); the page shows a Debit notes column and card, so Total − Paid − Debit notes = Payable. |
| D-217 | `_period()` in `endpoints/reports.py`: every dated report (18 endpoints, plus the GST summary) answers 422 "The From date is after the To date." |
| D-218 | The page is built on `ReportPage`, with the chart kept between the totals and the table (new `extra` slot). `ReportPage` now has, for all its pages: a search box over the rows ("Search this report"; totals, CSV and PDF follow the search, and the PDF says what was searched); an error message with Try again (no retries on 403 / 404 / 422); readable dates for plain date columns and in the PDF subtitle; "Nothing matches …" when a search finds nothing. Vendor type reads "Supplier", not "supplier". |
| D-219 | Draft and cancelled GRNs are left out of the whole purchase summary. |

**Retest (16 Dec 2026):** `purchases-report.mjs` 18 of 18, run twice. It now also checks that search narrows to the vendor, that the cards follow the search (₹525 / ₹100 / ₹42 / ₹383), the Debit notes column and the no-match message. `report-pages-smoke.mjs` loads the 18 other non-CRM pages built on `ReportPage`: all load with the search box and no console errors. The invoice and quotation registers still show one ISO date column each (their own renderers, as before); that is left for pages 121+. Backend test `tests/test_reports_qa.py` (debit notes in the row, draft and cancelled GRNs left out, From after To refused on 8 reports, isolation, 403) passes; it fails with each fix removed (status filter, debit-note column, period check). Full backend suite before this change: 160 of 160.

## 47. Fixes for pages 121–123: PO register, GRN register, vendor payable ageing (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-220 | The PO register's Status options come from `PO_STATUS_LABEL`: Draft, Approved, Part received, Received, Awaiting close approval, Closed, Cancelled. |
| D-221 | The `status` parameter accepts only real statuses (PO: draft, approved, partial, received, close_requested, closed, cancelled; GRN: draft, confirmed, posted, cancelled); anything else is 422. |
| D-222 | Status column on both registers (labels and badges as on the PO list). The GRN register adds Paid, Debit notes and a payment-status badge, with cards for GRN value, paid, debit notes and balance. Cancelled POs and GRNs are left out unless Cancelled is picked; a cancelled GRN's balance is ₹0. |
| D-223 | Expected date is formatted. |
| D-224 | The registers and ageing return each row's id; the PO or GRN number links to the document. |
| D-225 | The GRN Status options are Received (confirmed), Imported (posted) and Cancelled. |
| D-226 | Ageing counts days from `business_today()` instead of the database's `CURRENT_DATE`, and leaves draft and cancelled GRNs out. It adds a Days column and a card for each bucket (0–30, 31–60, 61–90, 90+), showing the amount and GRN count. |

**Retest (16 Dec 2026):** `purchasing-reports.mjs` 48 of 48, run twice. That covers the three vendor dropdowns (options, search, pick, Clear), the status options, picking Part received, links, columns, totals and buckets. Backend test `tests/test_reports_qa.py::test_purchasing_registers_and_ageing` passes. It fails with each of six fixes removed in turn:
- cancelled GRNs hidden;
- a cancelled GRN owes ₹0;
- the business date;
- drafts left out of ageing;
- status validation;
- cancelled POs hidden.

The same `CURRENT_DATE` issue is in receivable ageing, job-work outstanding and lead ageing; each is handled with its own page.

## 48. Fixes for pages 124–127: inventory reports (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-227 | Stock summary: one row per SKU (variant) and warehouse, SKU = the variant SKU, value = Σ quantity × direction × unit cost. QA Co A now shows ₹1,05,975.84 in 26 rows, the same as the Stock page. |
| D-228 | Type and Material options come from the product kinds (`KIND_LABELS`: Yarn, Fabric, Trims, Packing, Other, Finished Good) and show those labels in the table. The API accepts only those kinds (422 otherwise). |
| D-229 | `_hide_value()`: without `inventory.value`, stock value (summary, ageing) and unit cost (lot register) come back empty. Those pages then drop the money columns, totals, CSV columns and value charts. The stock movement report also drops its cost columns (its API already left them out). |
| D-230 | `ReportPage` has a `paged` option that fetches every page (500 a time). The stock movement report uses it: 325 of 325 this month. Type options are the real movement types with the Transaction Log's labels. The CSV has an In / Out column. |
| D-231 | Lot register: Product and SKU columns, the lot number links to the lot, and the "Received" date (and the period filter) use the lot's received date, else its creation date in IST. |
| D-232 | Stock ageing is rebuilt on `ReportPage`, with the bucket cards and charts kept (charts only with `inventory.value`). It adds Warehouse and Age filters (server-side; unknown buckets are 422), search, CSV, PDF and an error state with Try again. Rows are per SKU, warehouse and batch, and the batch links to its lot. Value = Σ quantity × direction × unit cost; dates are formatted; ages count from `business_today()`. |

**Retest (16 Dec 2026):** `inventory-reports.mjs` 27 of 27, run twice. Ageing still differs from the Stock page by the three negative batch balances of QA Fabric 30s SJ R2 (−9 m, −₹912.57), left by earlier QA tests. Ageing lists only batches holding stock, so this is expected. Backend test `tests/test_reports_qa.py::test_inventory_reports_value_stock_like_the_stock_page` passes. It fails with each of seven fixes removed in turn:
- the catalogue-price value;
- the value gate;
- the received date;
- the business date;
- type validation;
- the bucket filter;
- the ageing value.

## 49. Fixes for pages 128–131: production reports (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-233 | The production report is rebuilt on `ReportPage` (period, Status filter, search, CSV, PDF, error state), with the cards, the planned-vs-actual chart and the efficiency gauge kept. The cards are Lots, In production (cutting + checking + packing), Completed and Avg efficiency. The API takes a period (the lot's IST date) and a status, leaves cancelled lots out unless asked, and returns the id; lot numbers link to the lot. |
| D-234 | The lot costing register reads the lots of the period in the query (IST date, customer, style, status; cancelled only when asked), not the newest 1,000. It accepts only real statuses and returns the id; the lot number links. |
| D-235 | Material consumption returns issued, returned, wastage and used (issued − returned), with cost = used × unit cost, matching the lot costing. The page shows SKU, Issued, Returned, Used and Cost of used, and links the issue and the lot. MIS00007's line now reads 4 kg, ₹472. |
| D-236 | Job-work Stage options are the real stage types: Cutting, Making (stitching, printing, fusing…), Checking (QC), Finishing (ironing), Packing. Only those are accepted. Ages count from `business_today()`, and the lot number links. |

**Retest (16 Dec 2026):** `production-reports.mjs` 27 of 27, run twice. That includes the Style dropdown on the lot costing register (options, search, Clear), and LOT/26/0028's costing equalling the lot page's. Backend test `tests/test_reports_qa.py::test_production_reports` passes. It fails with each of seven fixes removed in turn:
- the IST lot date (both reports);
- leaving cancelled lots out (both reports);
- the used cost;
- the business date;
- stage validation.

## 50. Fixes for pages 132–136: sales reports (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-237 | The sales summary is rebuilt on `ReportPage` (search, totals, CSV, PDF, error state), with the revenue chart kept. It adds a Credit notes column (non-cancelled credit notes against each invoice) and a card for it, and leaves cancelled invoices out (this also corrects the dashboard figure that reads the same API). Customer type is readable. |
| D-238 | Order book Status options: Draft, Confirmed, Processing, Part delivered, Completed, Cancelled; only those are accepted. Cancelled orders show only when picked. It adds a Status column, links the order number and formats the expected delivery date. |
| D-239 | AR ageing counts from `business_today()`. Invoices before their due date read "Not due" (0 days); overdue ones are 1–30 / 31–60 / 61–90 / 90+ days, with a Days overdue column. It adds a Credit notes column and cards for received and credit notes, a Status column, formatted due dates, status validation and a link to the invoice. Cancelled invoices show only when picked, owing ₹0. |
| D-240 | Quotation Status options: Draft, Sent, Approved, Rejected, Converted; only those are accepted. It formats Valid until, uses status badges, and links the quotation and the order it became. |
| D-241 | Sales by product counts live orders only (no drafts or cancelled). Revenue is before GST, with GST and Total columns and cards beside it, and the column is headed "Code". |

**Retest (16 Dec 2026):** `sales-reports.mjs` 31 of 31, run twice. That includes the order book's Customer dropdown (options, search, pick, Clear) and by-product quantity equalling the live order book (240 pieces).

The two "QA CN … 72695" customers are left out of the add-up checks. They carry the invalid credit notes made before the page 70–71 fixes: CN00001–CN00013, which include ₹0, −₹42 and more than owed, and CN00008 on another customer's invoice. The report adds those notes correctly, but they can't reconcile, and the validation from §41 now refuses notes like them.

Backend test `tests/test_reports_qa.py::test_sales_reports` passes. It fails with each of eight fixes removed in turn:
- cancelled invoices in the summary;
- the Not due bucket;
- the business date;
- cancelled orders in the order book;
- cancelled orders in by-product;
- revenue before GST;
- status validation;
- a cancelled invoice owing ₹0.

## 51. Fixes for pages 137–141: finance registers and GST report (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-242 | The receipt and payment registers offer the modes a payment can have (`PAYMENT_MODES`: NEFT, RTGS, UPI, Cheque, Cash, Other) and show them by name. The API accepts only those (`PaymentMode`), so "card" or a typo is a 422. Each row returns its id, and the number opens the receipt (`/finance/payments/{id}`) or the vendor payment (`/finance/vendor-payments/{id}`). |
| D-243 | Cancelled credit and debit notes are left out of both registers. Each note links to itself, and to its invoice or GRN; a note with neither reads "On account". The credit-note register adds Taxable and GST columns, with cards for taxable, GST and total. |
| D-244 | The GST report uses the GST page's rules: output tax leaves out cancelled invoices, input tax leaves out draft and cancelled GRNs, and non-cancelled credit notes are added by month. The API returns `summary` per month (output, credit notes, net output, input, net payable) with `output`, `credit_notes` and `input`. The page is rebuilt with these parts. Cards: output GST, less credit notes, input GST, and net GST payable (or "credit" when input is higher). A monthly net-output vs input chart. Tabs: Summary, Sales (GSTR-1), Credit notes and Purchases (ITC). Months read "Dec 2026". A CSV of the tab shown, and a failed load with Try again. The dashboard reads the same `output` / `input` lists, so it no longer counts cancelled documents either. |

**Retest (16 Dec 2026):** `finance-reports.mjs` 28 of 28, run twice. It covers the Customer and Vendor dropdowns (search, pick filters, Clear), the mode options, every link, and the GST report against the GST page: output ₹611.00, credit notes ₹69.50, input ₹1,070.00, so net output is ₹541.50 and the month has a ₹528.50 credit.

Backend test `tests/test_reports_qa.py::test_finance_reports` passes. It fails with each of seven fixes removed in turn:
- cancelled invoices in output tax;
- draft GRNs in input tax;
- a net that ignores credit notes;
- cancelled credit notes in the GST report;
- cancelled credit notes in the register;
- cancelled debit notes in the register;
- any payment mode accepted.

## 52. Fixes for page 146: Dashboard (16 Dec 2026)

There is a new endpoint, `GET /reports/dashboard`, which works out every dashboard figure on the server in the business calendar. Each section is returned only to users who may see it: money needs `reports.view`, lots and runs need `production.view`, material lots need `materials.view`, and orders to ship need `sales.view`. Any other section comes back as null.

| Defect | Fix |
|---|---|
| D-245 | Revenue this month = invoices this business month before GST (not cancelled), less credit notes (not cancelled). The card says "Invoiced before GST, less credit notes" and opens the sales report. |
| D-246 | Receivable = the balance of every open invoice, any date, counting only balances above zero (as AR ageing). Payable = what each confirmed or imported GRN still owes, any date, above zero (as payable ageing): ₹20,300, equal to the ageing report. Each card opens its ageing report. |
| D-247 | Open lots = lots in cutting, checking or packing, any date (20). Recent lots are the 8 newest lots that aren't cancelled, each opening `/production/lots/{id}`. "All lots" and "View all" open Production Lots. |
| D-248 | Yarn and fabric count lots with stock left (2 and 72). Dispatch = sales orders confirmed, processing or part delivered (59), and opens Sales Orders. Production shows lots in cutting; QC & Pack shows lots checking or packing. |
| D-249 | The chart takes the server's monthly series: January to this month, zero-filled, keyed `YYYY-MM` and labelled from that key, so no time-zone shift. Revenue is before GST less credit notes; purchases are GRNs before GST. |
| D-250 | A failed load shows the error with Try again; the money cards don't show ₹0. A user without `reports.view` sees no money cards, chart or customer panels, just "You don't have access to reports", but still sees lots and the pipeline. The customer panels have their own Couldn't load / Try again. |

**Retest (16 Dec 2026):** `dashboard.mjs` 15 of 15, run twice. Every figure equals the app's own lists:
- revenue ₹10,430 (₹12,220 invoiced − ₹1,790 credit notes);
- receivable ₹8,524;
- payable ₹20,300;
- open lots 20;
- yarn 2 and fabric 72 lots in stock;
- 59 orders to ship.

The chart's December point carries December's figures. A lot link lands on its lot. The failed load and the viewer (no `reports.view`) behave as above, with no console errors.

The ₹710 gap between receivable netted with negatives (₹7,814) and above-zero balances (₹8,524) comes from the invalid pre-fix credit notes (CN00001–CN00013, see §50). The payable gap (₹19,044 vs ₹20,300) comes from overpaid GRNs made before the payment and debit-note checks: GRN00002, GRN00004 and GRN00014.

Backend test `tests/test_reports_qa.py::test_dashboard` passes. It fails with each of nine fixes removed in turn:
- revenue counted with GST;
- credit notes ignored;
- receivable for this year only;
- receivable netting negative balances;
- payable netting overpaid GRNs;
- open lots as cutting only;
- material lots counted without stock;
- cancelled orders to ship;
- the money section shown without `reports.view`.

## 53. Fixes for page 147: AI Assistant (16 Dec 2026)

| Defect | Fix |
|---|---|
| D-251 | All 10 tools run against the real columns: <ul><li>`reference_type`</li><li>`expected_delivery`</li><li>`legal_name`</li><li>`created_at` as "started on"</li><li>style `code` / `name`</li><li>`order_date`</li><li>`expected_date`</li></ul>Deleted POs are left out. Stock and movements show the SKU. Every tool runs through `run_tool` in a savepoint, so a failing query becomes an error message to the model and the rest of the chat still works. A `limit` from the model is clamped to 1–20, even when it isn't a number. Name searches take `%` and `_` literally. |
| D-252 | `TOOL_PERMISSIONS` gives each tool its page's rights: <ul><li>stock and movements need `inventory.view`;</li><li>sales orders need `sales.view`;</li><li>outstanding invoices need `finance.view` or `sales.view`;</li><li>revenue needs `finance.view` or `reports.view`;</li><li>vendor payables need `finance.view` or `purchase.view`;</li><li>POs need `purchase.view`;</li><li>lots need `production.view`.</li></ul>Without the right, the tool returns "The user doesn't have access to this information", and every specialist's prompt tells the model to say so and never guess. |
| D-253 | These now follow the report rules: <ul><li>**Outstanding:** the open balance on invoices that aren't cancelled, with days overdue from the business date. It totals ₹8,524, equal to the dashboard and AR ageing.</li><li>**Revenue:** before GST, less credit notes, cancelled left out: ₹10,430, with GST and the invoiced total beside it.</li><li>**Vendor payables:** what each confirmed or imported GRN still owes, ₹20,300, equal to payable ageing.</li></ul>Tool descriptions list the real statuses for orders, lots and POs. |
| D-254 | Routing matches whole words. Phrases come first: purchase order, sales order, credit note and so on. Finance takes receivable, payable, outstanding, revenue, GST and owe. All six suggestions reach the right specialist; "summary report" goes to the general assistant. |
| D-255 | A message must be 1–2,000 characters after trimming, and the conversation id at most 64 (422 otherwise). If the model provider or the agent fails, the API returns 503 "The AI assistant is unavailable right now. Try again in a minute." The page shows the server's message in red and puts the question back in the box. The input is limited to 2,000 characters. Enter doesn't send while an IME is composing. The input, Send and New conversation are labelled. |

**Retest (16 Dec 2026):** `ai-assistant.mjs` 12 of 12, run twice. It made two real model calls per run:
- "Which production lots are in progress?" was answered with the real open lots (previously a 500).
- The viewer asked for revenue and was told they don't have access; no figure was given (previously ₹12,831).

It also checked validation, a mocked provider failure, the kept question, New conversation and console errors. Every tool was also run directly on QA Co A, and the figures matched the dashboard and ageing reports.

Backend tests in `tests/test_ai_assistant_qa.py` (3; no model is called):
- `test_questions_reach_the_right_specialist`
- `test_tools_follow_the_report_rules_and_permissions`
- `test_chat_refuses_bad_messages_and_explains_a_failure`

They fail with each of eleven fixes removed in turn:
- the old sales columns;
- no permission check;
- no savepoint;
- outstanding as the invoice total;
- cancelled invoices outstanding;
- revenue without credit notes;
- draft GRNs in payables;
- deleted POs listed;
- substring routing;
- no message limits;
- no 503.

The existing chat-history test still passes.

## 54. Fixes for page 1: Login (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-256 | A wrong password's count is committed before the 401, so 5 in a row lock the account for 15 minutes. The fifth answer, and any sign-in during the lock, say "Too many wrong passwords. This account is locked for 15 minutes; try again later or reset your password." A lock that has run out starts the count again from 0, and a successful sign-in clears it. |
| D-257 | The API client no longer refreshes or redirects for the auth calls (login, 2FA verify, refresh, forgot and reset password). A wrong password now shows "Invalid credentials" in place, keeps the email, and can't pick up an earlier session's token. The page shows any server message through `parseApiError`, including 422 and 429. |
| D-258 | Passwords are at most 256 characters on login, change password, reset password, turning off 2FA and creating a user, so longer ones are a 422, not a 500. The login field is limited to 256 too. |
| D-259 | When no active user matches, the password is checked against a fixed dummy hash. An unknown email now takes the same time as a known one: about 170 ms each, against 3 ms vs 174 ms before. |
| D-260 | The Email, Password and Authentication Code labels are tied to their inputs. A signed-in user whose session still works goes straight from /login to the dashboard. |

**Retest (17 Dec 2026):** `login.mjs` 13 of 13, run twice back to back. The harness now clears the local rate-limit counter through the backend's own Redis settings. Its first reset method used `redis-cli` without the password and silently did nothing.

Backend tests in `tests/test_login_qa.py`:
- `test_wrong_passwords_lock_the_account`
- `test_oversized_password_and_unknown_email`

Both use throwaway users. They fail with each of five fixes removed in turn:
- the count not committed;
- an expired lock keeping its count;
- no login password limit;
- no reset password limit;
- no dummy hash check.

The platform login has the same count-then-roll-back pattern; it is checked with page 6.

## 55. Fixes for pages 2–3: Forgot password, Reset password (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-261 | Each email's wrong codes are counted; on the fifth, the code is void and the answer says "After 5 wrong tries a code stops working; ask for a new one". A new code starts the count again. Codes are compared in constant time. `/auth/reset-password` is rate-limited to 10 per 5 minutes per IP (429). |
| D-262 | Codes come from `secrets.randbelow`. |
| D-263 | The new password's length is checked before the code, so a password that is too short leaves the code usable. |
| D-264 | The labels are tied to their inputs. The forgot page's link passes the email, which fills in the reset form. The code must be 6 digits. A successful reset opens `/login?reset=1`, which says "Password changed. Sign in with your new password." Server messages show through `parseApiError`. Users see "code", never "OTP". A "Need a new code?" link is added. Passwords are limited to 256 characters. |
| D-265 | Known and unknown emails get the same answer: "If that email has an account, a reset code has been sent. Contact your administrator if you do not receive it." |

**Retest (17 Dec 2026):** `forgot-reset.mjs` 17 of 17, run twice, with codes read from the local server log. It covered:
- the same answer for both kinds of email;
- a short password keeping the code;
- 5 wrong codes voiding it;
- the 11th attempt answered 429;
- labels, the carried email, digit and confirm checks, and the server message for a wrong code;
- a successful reset, the notice on the sign-in page, and signing in.

The one successful reset set the viewer's existing password again.

Backend tests in `tests/test_password_reset_qa.py`:
- `test_codes_come_from_a_secure_source`
- `test_reset_rules`

They fail with each of five fixes removed in turn:
- `random` codes;
- no void after 5;
- length checked after the code;
- no rate limit;
- different forgot messages.

**Email delivery (decided 17 Dec 2026: connect a mail provider):** reset codes are emailed through any SMTP provider, such as Gmail or Google Workspace (app password), Zoho, Brevo, SendGrid or Amazon SES.
- **Settings:** `SMTP_HOST`, `SMTP_PORT` (587 STARTTLS or 465 TLS; empty means 587), `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_FROM`, declared in `render.yaml` with no values. The code is in `app/services/mailer.py`.
- **How it sends:** the email goes after the response, so a slow or failing mail server neither delays the answer nor reveals the account. When email is configured the code is never written to the log, and a failure is logged without it.
- **Until the settings are filled in on Render,** the previous log fallback stays, so resets keep working.
- **Test:** `tests/test_password_reset_qa.py::test_reset_code_is_emailed` sends through a local SMTP server, then resets with the emailed code. It fails if the code is also logged, if nothing is sent, if a pasted `smtp://` host isn't cleaned, if a failure logs the code, or if a failure isn't caught.

## 56. Fixes for page 4: Change password (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-266 | Wrong current passwords are counted per user in Redis (`record_failure` / `failure_count`). The fifth within 15 minutes, and any try after it in that window, including the right password, answer 429 "Too many wrong passwords. Try again in 15 minutes." This covers Settings → Security too, which uses the same endpoint. |
| D-267 | A "Sign out" button under the form ends the session (`/auth/logout`), clears the cached data and returns to /login. Signing in again still asks for a new password. |
| D-268 | A user who doesn't have to change their password is sent from /change-password to Settings → Security. |
| D-269 | The Temporary, New and Confirm labels are tied to their inputs. Server messages show through `parseApiError`. Fields are limited to 256 characters. |

**Retest (17 Dec 2026):** `change-password.mjs` 19 of 19, run twice, each time with a fresh throwaway user (switched off afterwards). It covered:
- the forced redirect and the 403 on other APIs;
- page validation, keeping the temporary password, and the wrong-password message;
- the limit: 400 three times after one wrong attempt in the page, then 429, even for the right password;
- signing out and back in;
- success, with the flag cleared;
- the ordinary user being sent to Settings → Security.

Backend test `tests/test_change_password_qa.py::test_wrong_current_passwords_are_limited` fails with each of three fixes removed in turn: the check before the password, failures not recorded, and the temporary password kept.

## 57. Fixes for page 5: Settings → Security (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-270 | `/auth/2fa/setup` draws the QR on our server with `segno` (added to `requirements.txt`) and returns it as an SVG data URI in `qr`. The page shows that image, so the secret no longer goes to `api.qrserver.com` or any other outside service. |
| D-271 | **Setting up 2FA** first asks for the password ("Your password, to set up 2FA"). **Turning it off** needs the password and a current authenticator code; a wrong code is refused. One helper, `_confirm_password`, checks the password for change password, 2FA setup and 2FA off, with a shared per-user limit: 5 wrong in 15 minutes → 429. |
| D-272 | <ul><li>All fields are labelled.</li><li>A password change says "Other devices have been signed out."</li><li>Messages come from the server (`parseApiError`), 429 included.</li><li>Code boxes take only digits, and the buttons wait for 6 of them.</li><li>The header reads "Your password and two-factor sign-in".</li></ul> |

**Retest (17 Dec 2026):** `security-settings.mjs` 18 of 18, run twice, plus a third run with a render check (19 of 19). Each run used a fresh throwaway user, switched off afterwards. It covered:
- password change messages;
- setup needing the password;
- the QR drawn locally (a data URI, 265 px, no outside request) and confirmed visually;
- wrong and right codes, and sign-in asking for a code;
- turning 2FA off needing a code, with a wrong code refused;
- the shared password limit;
- turning it off.

Backend test `tests/test_two_factor_qa.py::test_two_factor_needs_the_account_holder` fails with each of four fixes removed in turn: setup without the password, an outside QR, turning off without the code check, and turning off without the password check. The change-password test still passes with the shared limit.

**For page 13 (`/admin/users`):** a user who loses their phone can't sign in, and an administrator has no way to turn their 2FA off. Add "Reset 2FA" there.

## 58. Fixes for page 6: Platform login (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-273 | A lock that has run out starts the count again from 0, as on company login. |
| D-274 | When no active admin matches, the password is checked against the same dummy hash company login uses. Unknown and known emails now both take about 180 ms. |
| D-275 | Platform passwords on login and turning 2FA off are at most 256 characters (422). |
| D-276 | <ul><li>The fifth wrong password, and any sign-in while locked, say "This account is locked for 15 minutes…".</li><li>The Email, Password and Authentication code labels are tied to their inputs.</li><li>The code step has "Back to sign in".</li><li>A signed-in admin opening /platform/login goes to Companies.</li></ul> |

**Retest (17 Dec 2026):** `platform-login.mjs` 18 of 18, run twice, using throwaway admins that it switches off afterwards. It covered:
- counting, locking and the lock message;
- an expired lock starting again;
- an oversized password checked on an unlocked admin;
- equal timing for known and unknown emails;
- company users and company sessions shut out;
- the page and the 2FA step.

Backend test `tests/test_platform_login_qa.py::test_platform_login_rules` fails with each of four fixes removed in turn: an expired lock keeping its count, the vague lock message, no length limit, and no dummy check.

## 59. Change request: sub-processes on a production lot (17 Dec 2026)

**Asked for:**
- Sub-processes can be set in style creation; they should also be addable during the production lot workflow (optional).
- A stage can have several sub-processes, each with its own min and max price.

**Decided:**
- **Rate:** each sub-process on a lot's stage gets its own actual rate per piece, and the stage's cost is the sum of rate × pieces.
- **Copy:** the lot gets its own copy of the style's sub-processes, which can then be edited, added to or removed.
- **Out-of-band rates:** a rate outside min–max is allowed with a reason, and stays flagged.

**Built:**
- **Data:** migration `093_stage_sub_processes` adds `production_stage_sub_processes`:
  - columns: name, band (min / max / planned), actual `rate_per_pc` and `rate_reason`, and a link to the style sub-process it came from;
  - `company_id` with the tenant policy.
  - Existing lots got a copy of their style's current sub-processes, unpriced, so no cost changed. Locally that was 39 sub-processes on 34 stages.
- **Lot creation:** each stage gets its own copy of the style's sub-processes. Later style edits leave running lots alone.
- **API:**
  - `POST /production/stages/{id}/sub-processes`, `PATCH …/{sub_process_id}` and `DELETE …/{sub_process_id}`, under `production.edit`.
  - Refused: a closed lot, a duplicate name in the stage, min above max, and a rate outside the band without a reason (3+ characters). Moving back inside the band drops the reason.
  - Another company gets 404.
- **Cost:**
  - Once any of a stage's sub-processes has a rate, the stage's rate per piece is their total, and the change is audited. Its bill, lot costing, wages and ROI all follow from that one figure.
  - Clearing the last rate clears the stage's rate.
  - The stage's own rate can't then be set directly; the Edit stage dialog shows it locked, with the reason.
- **Lot page:** each stage has a Sub-processes table showing name ("added on lot" for extras), band, planned rate, actual rate, and amount (rate × the stage's accepted pieces).
  - A rate outside the band turns amber and asks for a reason before Save.
  - "Add sub-process" adds one; Remove asks for confirmation.
  - Closed lots show the table read-only.
  - The old "estimated split" line shows only while no sub-process has a rate.

**Verified (17 Dec 2026):**
- `stage-sub-processes.mjs` 13 of 13, run twice, on a QA lot's Knitting stage, which it restores afterwards. It covered:
  - the copied sub-processes;
  - a rate inside the band making the stage's rate;
  - out-of-band needing a reason, then flagged;
  - adding one on the lot;
  - a duplicate name refused;
  - the locked stage rate;
  - the style unchanged;
  - removing one;
  - no console errors.
- The layout was checked in a screenshot.
- Backend test `tests/test_stage_sub_processes.py::test_stage_sub_processes` fails with each of seven parts removed in turn:
  - the copy at lot creation;
  - the stage-rate sync;
  - the reason rule;
  - duplicate names;
  - closed lots;
  - the stage-rate lock;
  - clearing the last rate.

## 60. Fixes for page 7: Platform → Companies (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-277 | The company search uses `like_contains` with an escape, so `%` and `_` are matched as typed (name, city, admin email, GSTIN). |
| D-278 | A failed load shows the server's message with Try again in the table. |
| D-279 | The search box is labelled "Search companies" and searches 300 ms after typing stops. |

**Retest (17 Dec 2026):** `platform-companies.mjs` 16 of 16, run twice. Backend test `tests/test_platform_qa.py::test_company_search_is_literal` fails with the unescaped pattern.

## 61. Fixes for page 8: Platform → New company (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-280 | `CompanyFields`, used for both new and edit, now checks every field before it reaches the database: <ul><li>lengths fit the columns (name 200, address 500, city and state 100, phone 20, pincode 10, website and email 200; admin full name 200);</li><li>GSTIN is upper-cased and must look like 33ABCDE1234F1Z5;</li><li>PAN like ABCDE1234F, and the same as the GSTIN's PAN part when both are given;</li><li>pincode is 6 digits;</li><li>phone is digits, spaces, + and -, 7–20 characters;</li><li>email is an email address;</li><li>website starts with http(s)://.</li></ul>Each mistake is a 422 naming the field, never a 500. |
| D-281 | One company per GSTIN: creating, or editing to, a GSTIN another company has → 409 "Another company (…) already has GSTIN …". |
| D-282 | The labels are tied to their inputs; the admin's fields read "Admin email" and "Admin full name". The page makes the same checks before sending (`companyFieldsError` in `shared.tsx`, reused by page 9). `platformError` now reads field-validation messages too, using the shared `parseApiError`. |

**Note:** the local copy of PERFECT APPAREL has the GSTIN "GST1800BGSJJ", which isn't valid. Editing that company will ask for a correct GSTIN before other changes can be saved.

**Retest (17 Dec 2026):** `platform-new-company.mjs` 23 of 23, run twice. Each run suspends the 2 QA companies it creates. Backend test `tests/test_platform_qa.py::test_company_details_are_checked` fails with each of seven parts removed in turn: the GSTIN format, the name length, the pincode check, the PAN/GSTIN match, the duplicate GSTIN check on create and on edit, and upper-casing.

## 62. Fixes for page 9: Platform → Company detail (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-283 | Each user on the company page has two actions, both confirmed first and written to the platform audit log: <ul><li>**New temporary password**: `POST /platform/companies/{id}/users/{user_id}/temporary-password` issues a new password, shown once with Copy. The old one stops working, any lock is cleared, every session is signed out, and they must choose their own at sign-in.</li><li>**Turn off 2FA**: shown when 2FA is on; `POST …/turn-off-2fa` clears the secret.</li></ul>The users table also shows "Locked" and "2FA on" badges. A user of another company, or an unknown company or user → 404. Company sessions can't call these. |
| D-284 | An unknown company says "Company not found…" (a 404 isn't retried). Any other failed load shows the error with Try again. |
| D-285 | Edit labels are tied to their inputs, with the same length limits and checks as page 8 before saving (`companyFieldsError`). |

**Retest (17 Dec 2026):** `platform-company-detail.mjs` 16 of 16, run twice, on a QA company made for each run (suspended afterwards). It covered:
- details and badges;
- an edit refused for a bad pincode, then saved;
- starter setup;
- suspend signing the admin out at once, then activate;
- a locked-out admin given a new temporary password that signs in and must be changed, with the old password refused;
- 2FA turned off;
- the unknown company message.

Backend test `tests/test_platform_qa.py::test_platform_owner_can_help_a_locked_out_user` fails with each of five parts removed in turn: the lock not cleared, sessions not ended, not must-change, another company's user allowed, and the 2FA secret kept.

This also covers the 2FA recovery noted under page 5. A company's own Admin → Users gets the same actions with page 13.

## 63. Fixes for page 10: Platform → Account (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-286 | The Account page has a Password section: current, new (at least 12 characters) and confirm. `POST /platform/auth/change-password` refuses the same password again and signs out every other platform session (this one stays), and it is audited. |
| D-287 | One check, `_confirm_password`, guards change password, 2FA setup and 2FA off, with a limit of 5 wrong in 15 minutes → 429. Setup needs the password; turning 2FA off needs the password and a current code. |
| D-288 | Setup shows a QR drawn on our server (`segno`, a data URI), with the key underneath for typing by hand. Every field is labelled. Each step says what happened: "2FA is on…" / "2FA is off." / "Password changed. Other sessions have been signed out." |

**Retest (17 Dec 2026):** `platform-account.mjs` 12 of 12, run twice, with a throwaway admin per run. Backend test `tests/test_platform_qa.py::test_platform_account_password_and_2fa` fails with each of five parts removed in turn: other sessions kept, setup without the password, turning off without a code, no limit, and a short password allowed.

## 64. Fixes for page 11: Admin hub (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-289 | Each admin area has its own permission in the menu and on the hub: Company Settings `admin.settings`, Master Data `master_data.view`, User Management `admin.users`, Roles & Permissions `admin.roles`. The Admin menu shows for any of them, so a store keeper with master data rights now reaches Master Data. The hub shows only the cards the user can open, or "Your role doesn't include any admin areas". |
| D-290 | The card descriptions match the pages: company details and defaults; the full master data list; users added with a temporary password. |

**Retest (17 Dec 2026):** `admin-hub.mjs` 11 of 11, run twice:
- the owner sees all four, and each opens;
- the viewer sees only Master Data, on the hub and in the menu;
- a users-only admin sees only User Management;
- no console errors.

The fix is frontend only; the API already refused each area without its right, so no backend test was needed.

## 65. Fixes for page 12: Admin → Company Settings (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-291 | **Fabric Variance %** (0–20%) is now the company's default wastage. It applies on a lot's cost when the style gives no fabric excess %, with the note "company default — N% fabric variance", and as the tolerance on new lots' stages whose process has none. It is read through `ProductionService.default_wastage_pct` in all five cost-summary callers. The **Allow Negative Stock** switch is removed from the page; the API ignores it (the column stays). It was never read, and letting stock go negative would need its own change. |
| D-292 | **Shared rules:** the company field rules moved to `app/schemas/company_details.py`. The platform's company form and Company Settings both use them: lengths, GSTIN, PAN, pincode, phone, email, website, and PAN matching the GSTIN. **State code:** taken from the GSTIN; a different one is refused, and it can be entered by hand only when there is no GSTIN. **GSTIN:** one company per GSTIN (409). Fields sent as blank are cleared, except the name (required) and the operational defaults (kept). |
| D-293 | The scheduled jobs (bill alert, overdue invoices, late lots) count from the business date (IST), not the database's UTC `CURRENT_DATE`. |
| D-294 | **Page:** labels are tied to their inputs, and the same checks run in the page (`lib/company-fields.ts`, shared with the platform pages). **Messages:** a refused save shows the server's reason. **State code:** shown as "(from the GSTIN)" when there is one. The page saves and redisplays what the server stored. |

**Retest (17 Dec 2026):** `admin-company.mjs` 17 of 17, run twice; it restores QA Co A's settings afterwards (checked). After moving the rules, the platform company tests (4) and the `platform-new-company` (23 of 23) and `platform-company-detail` (16 of 16) harnesses still pass. Backend test `tests/test_admin_qa.py::test_company_settings_are_checked_and_used` fails with each of eight parts removed in turn: plain fields, a free state code, the state code not derived, the duplicate GSTIN check, an unbounded variance, negative stock changeable, stage tolerance not defaulted, and the cost ignoring the variance.

## 66. Fixes for page 13: Admin → Users (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-295 | **Giving roles:** a user may give only roles whose permissions they hold themselves (`_may_grant`). This applies when creating a user and when changing roles; the Company Admin (owner) may give any. **Managing users:** switching off, changing roles and resetting a password or 2FA are allowed only for users whose access is within the actor's own (`_may_manage`). **The owner:** their roles can't be changed here (they always keep Administrator), and only the platform owner manages their account. **Roles:** every role must belong to this company (422). |
| D-296 | A new user's password is a temporary one: at least 8 characters, and must be changed at first sign-in. The form calls it "Temporary password". |
| D-297 | **New temporary password:** `POST /admin/users/{id}/temporary-password` issues one, shown once with Copy. The user must change it, any lock is cleared and their sessions are signed out. **Turn off 2FA:** `POST …/turn-off-2fa`, shown when 2FA is on. Both are confirmed first and follow D-295; nobody can use them on themselves (that's Settings → Security). The table shows Company Admin / Temporary password / Locked / 2FA on badges. |
| D-298 | An admin can't switch off their own account (403). |
| D-299 | Name at most 200 characters; phone as digits, spaces, + and -, 7–20 characters; blank means none. Unknown role ids → 422, not 500. |
| D-300 | <ul><li>"Add user" instead of "Invite User".</li><li>The labels are tied to their inputs.</li><li>Every error shows the server's reason (`parseApiError`), including switching a user on or off.</li><li>The role dialog starts from the user's role ids.</li></ul> |

**Retest (17 Dec 2026):** `admin-users.mjs` 20 of 20, run three times. Its cleanup now runs even when a check fails, and afterwards the owner still has Administrator, with no throwaway roles or users left active. Backend test `tests/test_admin_qa.py::test_user_management_cannot_gain_access` fails with each of eight parts removed in turn: the grant rule, the manage rule, the owner's roles changeable, switching yourself off, not must-change, no minimum password, an unknown role causing a 500, and the lock not cleared.

## 67. Fixes for pages 14–15: Admin → Roles, Role permissions (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-301 | `_may_edit_role`: a user may edit only roles whose permissions are all within their own, and add only permissions they hold. This covers permissions, renaming and deleting. The Company Admin (owner) may do anything. Unknown permission ids → 422. In the page, permissions the user doesn't hold are locked, with a tooltip saying why. |
| D-302 | Role names are 1–100 characters (trimmed) and descriptions up to 500. Names are unique per company ignoring case (409 "A role called … already exists"), on create and rename. |
| D-303 | A role that users still have can't be deleted: 409 "N user(s) have this role. Give them another role first…". Delete asks first ("Keep" / "Delete"), and errors are shown. |
| D-304 | The new-role form's labels are tied to their inputs. Each permission checkbox is labelled with its code. Saving shows "Permissions saved" or the server's reason. |

**Retest (17 Dec 2026):** `admin-roles.mjs` 22 of 22, run twice. Its cleanup checks afterwards that the owner still has Administrator with every permission. Backend test `tests/test_admin_qa.py::test_roles_cannot_be_used_to_gain_access` fails with each of six parts removed in turn: the new-permission rule, the edit-within-your-own rule, case-sensitive names, deleting a role in use, blank names, and unknown permissions.

**Known limit (not changed):** permissions travel in the sign-in token, so taking a permission away takes effect at the user's next token refresh, within 15 minutes. Switching a user off takes effect at once.

## 68. Fixes for page 16: Admin → Master Data (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-305 | Every master request model is limited to its column: categories, brands, style parts, colours and processes 100; sizes 20; units 50 with abbreviation 10; warehouse name 200, code 20 and address 500; HSN description 500. The hex code must be `#RRGGBB` or blank. Too long is a 422, never a 500. |
| D-306 | <ul><li>Unit type: weight, length or piece.</li><li>Warehouse material type: from the product kinds, or blank.</li><li>Process defaults (`_ProcessBand`): rates ≥ 0, min ≤ max, planned within the band, tolerance 0–100%.</li><li>Sort order ≥ 0.</li><li>HSN / SAC: 2, 4, 6 or 8 digits.</li><li>GST rate: one of the slabs 0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28 or 40%; cess 0–100.</li></ul> |
| D-307 | Unit abbreviations and warehouse codes are unique per company, ignoring case and spaces at the ends (409), on create and edit. |
| D-308 | The add and edit inputs carry `aria-label`s from their field labels, and number inputs start at 0. |

**Retest (17 Dec 2026):** `admin-master-data.mjs` 25 of 25, run twice. Everything it creates is removed (checked). Backend test `tests/test_admin_qa.py::test_master_data_rules` fails with each of seven parts removed in turn: the hex check, abbreviation case, warehouse code case, the GST slab (checked on an unused HSN code, so a duplicate can't hide it), the process band, unit type, and HSN digits.

The older test `test_qa_fixes.py::test_shared_hsn_codes_are_read_only_for_companies` used a 7-digit HSN code, which isn't a real HSN length. It now uses 8 digits, and the full suite passes (187 of 187).

## 69. Fixes for pages 18–19: Purchasing → Vendors, Vendor detail (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-309 | Vendors are checked with the same field rules as company details (`clean_gstin`, `clean_pan`, `clean_pincode` and the PAN/GSTIN match, now in `app/schemas/company_details.py` for reuse): <ul><li>code 1–30 characters, trimmed, not blank;</li><li>name up to 300;</li><li>payment terms 0–365 days;</li><li>contact phone digits, spaces, + and - (7–20), and email a real address;</li><li>IFSC like SBIN0001234 (upper-cased).</li></ul>Each is a 422 naming the problem, never a 500. |
| D-310 | Vendor codes are unique ignoring case and spaces at the ends (409). |
| D-311 | The vendor search uses `like_contains` with an escape. `page` ≥ 1 and `page_size` 1–1,000; pickers such as dyeing and yarn-to-fabric ask for up to 500 vendors. |
| D-312 | The search box is labelled "Search vendors". The shared `Field` now wraps its input in the `<label>`, so contact, bank and address fields are named. The create and edit forms' other inputs carry `aria-label`s, and payment terms are capped at 365 in the page. An unknown vendor says "Vendor not found…" at once (a 404 isn't retried). |

**Retest (17 Dec 2026):** `vendors.mjs` 22 of 22, run twice; the vendors it creates are switched off afterwards. Backend test `tests/test_partners_qa.py::test_vendor_details_are_checked` fails with each of seven parts removed in turn: the GSTIN check, open payment terms, case-sensitive codes, search wildcards, unbounded pages, the contact phone check, and IFSC.

**Note:** vendors already saved with bad data (for example from earlier QA runs) keep it until they are edited. An edit that sends a bad GSTIN is then refused, with the reason.

## 70. Fixes for pages 20–22: Sales → Customers (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-313 | `_CustomerRules` checks create and edit alike: <ul><li>lengths limited to the columns; code and legal name not blank (trimmed);</li><li>PAN, mobile, WhatsApp, landline, email and address pincode with the shared rules, and PAN matching the GSTIN;</li><li>credit limit and opening balances ≥ 0; credit and due days 0–365; discount, TDS and agent commission 0–100%; rating 0–5;</li><li>customer type domestic, export or SEZ (now also on edit);</li><li>an address state code must match the GSTIN;</li><li>contacts and extra details limited too.</li></ul> |
| D-314 | Customer codes are unique ignoring case and spaces at the ends (409). |
| D-315 | The customer search uses `like_contains` with an escape. `page` ≥ 1 and `page_size` 1–1,000, for pickers. |
| D-316 | The search box is labelled "Search customers". The customer forms' `Field` wraps its input in the `<label>`, on both the new and the detail page. |

**Retest (17 Dec 2026):** `customers.mjs` 25 of 25, run twice; the customers it creates are switched off afterwards. Backend test `tests/test_partners_qa.py::test_customer_details_are_checked` fails with each of seven parts removed in turn: the type unchecked on edit, a free address state code, an unbounded discount, case-sensitive codes, search wildcards, unchecked phones, and a blank name.

## 71. Fixes for pages 28–32: Purchasing hub, POs, PO detail, GRNs, GRN detail (17 Dec 2026)

| Defect | Fix |
|---|---|
| D-317 | The PO and GRN lists accept only real statuses (PO: draft, approved, partial, received, close_requested, closed, cancelled; GRN: draft, confirmed, posted, cancelled), else 422. `page` ≥ 1 and `page_size` 1–200. |
| D-318 | `search` on POs matches the PO number or vendor name; on GRNs, the GRN number, the vendor's invoice number or vendor name. `%` and `_` are literal. Both pages have a search box and a Vendor dropdown (all vendors, active or not), in the shared `PurchaseListFilters`. The search waits 300 ms after typing; a search that matches nothing says so. |
| D-319 | **Lists:** a failed load shows the error with Try again. **Detail pages:** an unknown PO or GRN says "…was not found. It may have been deleted, or it belongs to another company." at once (a 404 isn't retried). **PDF button:** `PdfDocumentPage` hides Download PDF when the document couldn't be loaded. |
| D-320 | The GRN form and GRN edit load up to 1,000 products for their pickers. |

**Retest (17 Dec 2026):** `purchase-pages.mjs` 19 of 19, run twice; the QA PO it makes is deleted afterwards. Backend test `tests/test_partners_qa.py::test_purchase_lists_search_and_bounds` fails with each of five parts removed in turn: a free status, the PO search ignored, the GRN invoice search, an unbounded GRN page, and wildcards.

**Caught in the full suite:** an older test asked for 500 POs a page, and two pages (dyeing, yarn to fabric) ask for 500 vendors. POs and GRNs stay at a maximum of 200 (the test now asks for 200). Vendors and customers allow up to 1,000, so the pickers keep working.

**Open, wider than these pages:** other pickers still load the first 200 products: styles, price lists, CRM quotes and leads, retail coupons, and Add Yarn. A searchable picker that asks the server as you type would remove the limit everywhere. Today no company has more than 56 active products locally.

## 72. Change request: Order Booking Form, phase 1: header, price list, tax (21 Dec 2026)

The client books every buyer order as an **Order Booking Form (OBF)**, numbered by the buyer's PO number. It is built on the existing Sales Order, so challans, invoices, returns and lot links keep working. The plan has six phases:
1. header, price list and tax;
2. SKU picker;
3. discounts, complement items and totals;
4. buyer order import;
5. packing list;
6. work copy and cost per SKU.

**Migration `094_order_booking_form`** only adds things:
- **Sales orders:**
  - ship-to address, agent and commission, transport, destination, price list;
  - `intrastate`, filled from the existing IGST;
  - round-off, received amount, total qty and boxes.
- **Order lines:** free (complement) flag, pieces per box, boxes, line number, share of order-level discounts.
- **Price lists:** a kind, wholesale or retail.
- **A unique index on the buyer PO number** per customer, ignoring case, among orders that aren't cancelled. There are no local duplicates; check production read-only before deploying.

| Item | What changed |
|---|---|
| Number | `POST /sales/orders` (`OrderFormCreate`) requires the buyer PO number (1–100 characters, trimmed). The same PO for the same customer, in any case, is refused: "Buyer PO … is already booked for …". A cancelled form frees its number. An edit can't clear it or duplicate it. `SO…` stays as the internal order ref. Quotation conversion takes an optional buyer PO. |
| Dates | Create date and due date. The due date can't be before the create date, on create or edit. |
| Ship-to | Must be one of the customer's addresses (422). Left out, it is the customer's shipping address, else its default, else its first. |
| Tax | Left out, `intrastate` comes from the company's state code against the ship-to's: CGST + SGST unless both are known and differ. The form ticks IGST the same way when the ship-to changes, and the user can untick it. Edits never change the tax type. |
| Price list | Defaults to the customer's list. `PricingService.get_price(price_list_id=…)` and `/sales/price-lists/resolve?price_list_id=` use the given list instead. The form re-prices suggested rates when the list or customer changes; typed rates stay. MRP isn't shown. |
| Agent | Defaults to the customer's agent and commission. The agent is a user, as on the customer master (the plan said vendors; the customer master uses users). Clearing the agent clears the commission. |
| Lines | HSN is filled from the product master when blank. Pieces per box come from the product's style. Boxes are qty ÷ pieces per box unless typed. Lines are numbered and shown in entry order. |
| Form defaults | `GET /sales/orders/form-context?customer_id=` returns: <ul><li>the customer's price list, agent and commission;</li><li>its addresses and default ship-to, and the tax type;</li><li>the transport and destination of its last order form;</li><li>its unpaid invoices;</li><li>the company's users, as agents.</li></ul> |
| List | Titled "Order Forms" (nav and Sales hub too). Columns: <ul><li>Buyer PO No. (order ref under it), customer;</li><li>created, due;</li><li>qty, boxes, packed %;</li><li>Invoiced (Not yet / Part / Invoiced, from `invoiced_amount`);</li><li>status, net total.</li></ul>`search` on the API matches buyer PO, order ref or customer, with `%` and `_` taken literally. |
| Form | "New Order Form": <ul><li>customer, with unpaid invoices shown, and buyer PO no.;</li><li>create and due dates;</li><li>ship-to, price list (with its kind) and the IGST tick;</li><li>agent and commission, transport, Goods To;</li><li>tabs for Items, Other details (PO quantity and tolerance) and Notes;</li><li>a footer with count, qty and net total.</li></ul> |
| Detail / PDF | **Detail:** numbered by the buyer PO, showing the order ref, ship-to, agent, transport, goods to, price list, tax type, qty and boxes. Lines show HSN and boxes. **Edit:** ship-to, agent, commission, transport and destination. **PDF:** titled "Order form", numbered by the buyer PO, with a Ship to party and the agent, transport, destination and price list. |
| Price lists | Each list has a kind, wholesale or retail, picked on the form ("For") and shown on the list. Any other kind is a 422. |

**Tests:**
- `tests/test_obf_header.py` passes.
- It fails with each of six parts removed in turn:
  - the state rule;
  - the duplicate PO check;
  - the ship-to check;
  - the customer's price list default;
  - HSN from the master;
  - the price list given to pricing.
- Six older tests now send a buyer PO number: `test_sales_orders_qa`, `test_invoices_qa`, `test_deliveries_qa`, `test_returns_qa`, `test_payments_qa`, `test_credit_notes_qa`.
- One SKU test does too: `test_sku_coverage::test_purchase_sales_and_stock_lines_carry_name_and_sku`.
- In `test_sales_orders_qa` the default body now carries a PO, so its "bad line → 422" checks still test the line and not the missing PO.

**Harness:** `obf-header.mjs` passes 44 of 44, run twice.
- **API checks:**
  - a missing PO and a due date before the create date are refused;
  - another company's customer gets a 404 on the form defaults, both ways.
- **Pages:**
  - the list and nav say Order Forms;
  - the customer dropdown: options, isolation, search, add-new;
  - the ship-to dropdown: default, options, IGST on and off, clear;
  - the price list dropdown: default, kinds, search, and re-pricing from 111 to 222;
  - the agent dropdown: default with commission, options, isolation;
  - HSN from the master, the blocked save with its reason, tabs, footer;
  - save, then the detail page;
  - edit, with a blank PO blocked;
  - the duplicate PO message;
  - the last transport and destination offered;
  - the price list kind.
- **Cleanup:** it cancels its order forms, removes its lists and switches its customer off.

**Local QA logins:** the QA users' password file was lost with the old scratchpad. The four local QA users (`qa-a-*`, `qa-b-*`) were given a new random password in the local database only.

**Found, not fixed (CRM is deferred):** converting a CRM lead to an order (`crm.py`) builds a `SalesOrderCreate` with no lines, which the schema has always refused. That conversion fails before this change and after it.

## 73. Change request: Order Booking Form, phase 2: SKU picker (21 Dec 2026)

"Select products" on the order form picks many SKUs at once.

**Backend**
- `POST /sales/sku-picker` (`app/services/sku_picker.py`, permission `sales.create`) takes filters as JSON:
  - search over product name, code or SKU (`%` and `_` literal, ≤ 100 characters);
  - brand, category, sub-category, colours (≤ 200), sizes (≤ 200), customer, price list and date.
- It returns one row per active variant, and one per product with no variants; switched-off variants are left out. Each row carries:
  - the rate and its source;
  - stock in hand, what open order forms hold, and free stock (the difference);
  - pieces per box from the product's style;
  - HSN and GST from the master.
- Rows are sorted by product, colour, size order. At most 1,000 come back, with `truncated` and `total` so the page can say "narrow the filters".
- **Facets:** each filter's choices come from the SKUs matching every *other* filter, so a category narrows the colours and sizes, a colour narrows the sizes, and so on. A chosen value stays in its own list.
- `POST /sales/sku-picker/rates` prices the chosen SKUs at their quantities, in one call, so price breaks apply when they're added.
- **Pricing:** `PricingService.get_prices` resolves many lines in a fixed number of queries. `get_price` (and `/price-lists/resolve`) now calls it, so the picker and the line suggestion always agree. When several list prices fit, the choice is fixed, where before it was whichever row the database returned first:
  1. the customer's own price;
  2. then the SKU's own price;
  3. then the highest quantity break that applies.
- The tenant guard checks `colour_ids` and `size_ids` like `colour_id` and `size_id`. Another company's brand, colour or product is a 404.

**Frontend** (`components/sales/sku-picker.tsx`)
- **Filters:** a Product search, then Brand, Category and Sub Category (SearchableSelect each). Colour and Size are multi-pick: a SearchableSelect adds a chip, and each chip has a labelled remove button.
- **Grid:** Product / SKU, Colour, Size, Qty, Rate, Stock (free; hovering shows in hand and held), Pcs / box, Boxes. There's no MRP column. A qty over free stock turns amber.
- **Footer:**
  - selected SKUs, total selected qty, boxes;
  - "Add N to order".
- **Behaviour:**
  - picked quantities survive filter changes;
  - a negative qty blocks adding, with the reason;
  - the same SKU adds to its existing line;
  - new SKUs become lines carrying rate, HSN, GST and pieces per box.
- **Order lines:** the order form's line editor gains Boxes (qty ÷ pieces per box, editable; typed boxes are kept) and Amount columns. The footer adds boxes.

| Defect | Fix |
|---|---|
| D-321 | Escape closed every open dialog at once. Escape in a dialog opened from another (quick-add customer, or Select products over an order form) also closed the form underneath and lost what was typed. `ModalShell` now keeps a stack, and only the newest dialog answers Escape. |

**Tests:**
- `tests/test_sku_picker.py` passes. It covers:
  - rows and sort, and switched-off SKUs left out;
  - each filter, the facet narrowing, and size order;
  - rates from the customer's own price, the SKU's own price, the product's price and the master wholesale price, plus another list;
  - free stock net of an open order, pieces per box, HSN and GST;
  - rates at quantity with a price break, equal to `/price-lists/resolve` for each line;
  - limits and isolation.
- It fails with each of seven parts removed in turn:
  - facets narrowed by their own filter;
  - free stock not net of orders;
  - switched-off SKUs offered;
  - size order by name;
  - the lowest price break chosen;
  - open orders not counted;
  - the colour filter ignored.
- While writing it, a filter in the picker turned out never to change anything (a product with variants can't yield a variant-less row), and it was removed.

**Harness:** `obf-picker.mjs` passes 33 of 33, run twice.
- **Picker and filters:**
  - Escape closes only the picker, and the form keeps the PO;
  - search;
  - rates of 100, 120 and 55, free stock of 30, no MRP column;
  - Brand: options, isolation from B's brand, search, filter, clear;
  - Category, and Sub Category narrowed by it;
  - Colour chip and its remove button; Size narrowed by colour; Colour narrowed by size.
- **Adding to the order:**
  - the footer total;
  - a negative qty blocked with the reason;
  - quantities kept across filter changes;
  - three lines added with their rates and no blank line;
  - the same SKU merges into its line (12 + 8);
  - the Boxes column;
  - saved with 29 pieces.
- **API:**
  - B sees nothing of A's, and B naming A's brand gets a 404;
  - a zero qty is refused.
- **Cleanup:** it cancels the order form, removes the list, switches off its products and customer, and reverses its stock.

## 74. Change request: Order Booking Form, phase 3: other entries, free items, totals, advance (21 Dec 2026)

**What changed:**
- **Migration `095_order_charges`** (adds only):
  - a `sales_order_charges` table (with the `tenant_isolation` policy, and listed in `tenant.py`);
  - `payments.sales_order_id`;
  - `invoices.round_off`.
- **Other entries:** an order form can carry up to 20 named discounts or charges.
  - Each one is a % of the priced items or a fixed amount.
  - The server works out what each comes to. It then shares it over the priced lines in proportion to their value, before tax.
  - The last line takes the paise left over, so the lines add up to each entry exactly. Each line keeps its share (`order_discount_amount`).
  - Refused:
    - a fixed discount above the items' value;
    - discounts that together take a line below zero;
    - an entry with nothing priced to apply to.
- **Coupons:** a retail coupon code can be an entry.
  - It is checked with the retail rules: switched on, in its dates (as of today), not used up, its minimum purchase, the products and categories it covers, and its cap.
  - A coupon kept for one retail customer, or limited per customer, is refused on an order form (`COUPON_RETAIL_ONLY`).
  - Uses on order forms that aren't cancelled count towards the coupon's uses. A cancelled order form frees its use.
- **Free (complement) items:** a line can be marked Free.
  - It has no rate, discount or tax: a rate sent with it is refused.
  - It counts in qty and boxes, is picked and packed like any line, and is left out of the PO quantity tolerance.
- **Totals:**
  - Sub total, discount (line and order) and charges;
  - taxable value and tax;
  - **round-off** to the nearest rupee (half up, so it stays within ±0.50);
  - **net total**.
- **Received amount:**
  - An advance given with the order is saved as a receipt (mode and reference), dated the order date and linked to the order.
  - More than the net total is refused.
  - When the order is invoiced (whole or by challan), the advance settles the invoice up to its balance.
- **Invoices:** an invoice for the whole order carries its discount and round-off. A challan's invoice already carries the lines' share of the entries; rounding of challan invoices comes with the packing list (phase 5).
- **The form's totals come from the server:**
  - `POST /sales/orders/totals` works them out exactly as saving would, and saves nothing.
  - The New Order Form calls it as lines and entries change, so the footer, each entry's amount and any refusal (an expired coupon, too big a discount) show before saving, and Save stays off until they are fixed.
  - This replaces the planned copy of the calculation in the browser, so the form and the saved order can't disagree.
- **Errors:** `POST /sales/orders` now returns refusals as `{error: {code, message}}`, through the global handler. Before, it turned them into plain text. The messages are the same.
- **Screens:**
  - New Order Form: a **Free** tick under each line's rate, and an **Other entries** tab. The tab holds the entry table (name, Type, By, value, amount), a coupon box with Apply, and Received Amount with Mode and Reference. The footer shows Count, Qty, Boxes, Sub Total, Discount, Charges, Tax, Round Off and Net Total.
  - Order detail: Free lines, each line's share of the entries, the entries, round off, net total, and the amount received with the order.
  - Order form PDF: each line's amount before entries, then the items total, the entries, taxes, round off and received. Free lines read "Free".
  - Invoice page and PDF: round off.

**Left as they are (noted, not changed):**
- Lines and entries are fixed once the order form is saved, as lines already were.
- Cancelling an order form leaves its advance receipt with the customer, on account.
- There is still no way to apply an on-account receipt to an invoice after the fact; only advances linked to the order are applied automatically.

**Tests:**
- `tests/test_obf_totals.py` passes, 4 tests:
  - the worked example: 10% trade discount, ₹50 freight and a free carry bag come to ₹2,007.00 with −0.23 round-off;
  - 200 random orders whose entries add up exactly, with no negative lines and the round-off within ±0.50;
  - the entry rules;
  - the API: bad entries, a free line with a rate, too big a discount and too much received are all refused with nothing saved; the totals preview matches the save; six coupon refusals by code, a duplicate coupon, the cap, used up, and freed by cancelling; the advance receipt; the invoice with round-off and the advance applied; both PDFs; isolation.
- It fails with each of nine parts removed in turn:
  - the last line taking the rounding;
  - half-up round-off;
  - GST cleared on free lines;
  - cancelled orders not counted for coupon use;
  - per-customer coupons allowed;
  - the negative-line check;
  - the advance applied only when dated before the invoice;
  - charges added rather than taken off;
  - the received-amount check.
- These also pass: the phase 1 and 2 tests, the sales, invoice, delivery, return, payment, credit note, quotation and price list tests, the retail tests (coupon use now counts order forms), and the tenant and RLS tests (the new table has its policy).

**Harness:** `obf-totals.mjs` passes 32 of 32, run twice. `obf-header.mjs` (44) and `obf-picker.mjs` (33) still pass.
- **Lines:**
  - three lines from the picker, with 333.33 from the list;
  - Free locks the rate, discount and GST at 0, and the amount reads Free;
  - the footer from the server before any entries (₹2,170.00).
- **Other entries:**
  - an empty table;
  - an unnamed entry blocks Save;
  - Type and By dropdowns: options, search, and no Clear because they are always set;
  - amounts of −₹200.00 and +₹50.00;
  - the footer (discount, charges, round off −0.23, net ₹2,007.00);
  - too big a discount shows the server's reason and turns Save off.
- **Coupons:**
  - an expired coupon shows the reason and turns Save off;
  - the same coupon twice is stopped;
  - the coupon row is capped at ₹150.
- **Received:**
  - Mode stays off until an amount is entered;
  - more than the net total is refused;
  - Mode offers six options, and search picks one;
  - Escape on a dropdown leaves the form open.
- **Saved:**
  - the net total equals the form's;
  - the entries, free bag and ₹500 are saved;
  - the receipt is linked to the order;
  - the detail page shows them all;
  - the PDF prints;
  - the coupon is used up afterwards.
- **Isolation:** B can't open the order form or price A's products.
- **Cleanup:** it cancels the order form, removes its receipt and list, and switches off its products, customer and coupons.
- Two harness mistakes, not app defects:
  - the second SKU needed its own size (SKUs of a product must differ in size, colour or part);
  - the harness looked for a Clear button on a required dropdown.

**Defects found:** none in the app.

## 75. Change request: Order Booking Form, phase 4: importing the buyer's order (21 Dec 2026)

**What changed:**
- **`POST /sales/orders/import-preview`** reads a buyer's order from Excel (.xlsx, first sheet) or CSV (comma, semicolon or tab). It saves nothing.
- **Finding the table:**
  - The table is found by its headings anywhere in the first 30 rows. It needs a Qty column and an SKU or Product column, under any of the usual names (SKU / item code / barcode; product / style / item / description / code; colour / color / shade; size; qty / quantity / pcs; rate / price).
  - The buyer's PO number and date are picked up from labelled cells above the table ("PO No | 1234" or "PO No: 1234"; dates like 16/12/2026, 16-Dec-2026, or an Excel date).
- **Matching rows:** each row is matched to one of the company's SKUs:
  - by SKU (a product without variants by its code);
  - or by product name or code, plus colour and size, ignoring case.
  - Blank rows and Total rows are skipped.
- **Rows not matched:** every other row comes back with its reason, so nothing is dropped without saying. The reasons are:
  - no SKU or product called that;
  - more than one product called that;
  - no such colour or size, or the colour and size needed;
  - colours given for a product without them;
  - the SKU is switched off;
  - qty missing, not a number, 0 or less, or too many digits;
  - rate not a number or negative.
- **Rates** come from the order's price list (else the customer's list, then the master), as on the form. A rate in the file is returned beside the list rate.
- **The PO number** is flagged when it is already booked for the customer.
- **Limits:**
  - 5 MB, and 50 MB once an Excel file is unzipped;
  - 2,000 item rows;
  - .xlsx or .csv only (an old .xls is told to be saved as .xlsx or .csv).
  - Each is refused with the reason.
- **Checks on who owns what:** the customer and price list sent with the file are checked against the company here, because form fields aren't seen by the tenant guard.
- **`GET /sales/orders/import-template`** gives a CSV showing the layout.
- **Attachments:** files can be attached to an order form (`entity_type = sales_order`), checked against the order's company like the other attachment types.
- **Screens:**
  - New Order Form: **Import buyer order** (on once a customer is picked) opens a dialog. It has the file picker and the template download, then a summary ("Read 5 rows: 3 matched (16 pcs), 2 not matched"), the matched rows with list rate and buyer's rate, and the rows not matched with why.
  - The dialog's options:
    - use the buyer's PO as the form's number (ticked when the form's PO is empty and the number isn't taken);
    - use the PO date as the create date;
    - use the buyer's rates (off by default, because rates come from the price list; the count that differ is shown);
    - attach the file to the order form when it is saved (on).
  - Matched rows become lines as the buyer wrote them, one per row. The form notes "Imported from …".
  - After saving, the file is attached to the order form. If attaching fails, the order page says so, and the order itself stays saved.
  - Order detail: a **Buyer's order** section lists the attached files, opens them, attaches more and removes them (it asks first).
- Reading PDFs or photos of a buyer's order is not part of this phase.

**Tests:**
- `tests/test_obf_import.py` passes. It covers:
  - a CSV with a title, PO No and Date above the table, a serial-number column, and every reason above;
  - an Excel file with a numeric PO, a date cell, an all-digit SKU written with ".0" on the end, a decimal qty and a rate;
  - a given price list winning over the customer's;
  - eight files refused by code;
  - the PO already booked;
  - attaching and listing the file;
  - isolation (customer, price list, SKUs and attachments);
  - the template.
- It fails with each of eight parts removed in turn:
  - blank rows not skipped;
  - Total rows not skipped;
  - colour matched with case;
  - whole numbers from Excel kept as "880.0";
  - switched-off SKUs matched;
  - two products with one name allowed;
  - the customer's company not checked;
  - the row limit.
- The first try at the "880.0" case didn't really test it: openpyxl writes whole numbers as integers. The test now edits the sheet's XML so the cell reads back as a float, as files from other programs do.

**Harness:** `obf-import.mjs` passes 28 of 28, run twice.
- **The dialog:**
  - Import stays off until a customer is picked;
  - the dialog opens over the form, and the template downloads;
  - Add is off before a file is read;
  - an .xls is refused with the reason;
  - Escape closes only the dialog.
- **Reading a file:**
  - the summary (5 read, 3 matched, 16 pcs, 2 not matched);
  - both reasons shown;
  - list and buyer's rates shown;
  - PO ticked, date not, buyer's rates off with "1 differ", attach ticked.
- **Adding lines:**
  - three lines at 100, 95 (buyer's) and 40;
  - the PO filled in;
  - the "Imported from" note.
- **Saved:**
  - with the PO, the PO date and 16 pieces;
  - the file attached and listed on the order page;
  - remove asks first and removes it;
  - attached again from the order page.
- **Isolation:** B can't import against A's customer, can't attach to A's order form, and sees none of its files.
- **Cleanup:** it removes the files, cancels the order form, removes the list, and switches off the products and customer.

**Noted, not changed:** `POST /attachments/upload` checks only that the record is the company's. It doesn't check a permission for that kind of record, and this was so before this change. The order page shows attach and remove only to users with `sales.edit`.

**Defects found:** none in the app.

## 76. Change request: Order Booking Form, phase 5: packing lists (21 Dec 2026)

**What changed:**
- **Packing Lists** (the page that was Delivery Challans; same records, same stock-out) are made from a customer's open order forms.
  - Pick the customer, then one of their order forms. Each shows its buyer PO, date, how much is left of what was ordered, and boxes.
  - The lines fill with what is still left. The user changes quantities, takes lines off (and adds them back) and keeps only what is ready to go. Free lines come along, marked Free.
  - Transport and Goods To (destination, new on the packing list) start from the order form.
  - "Print the packing list after saving" is on by default.
- **Which order forms are open for packing** (`GET /sales/orders/open-for-packing?customer_id=`): confirmed, processing or part packed; not closed; not invoiced as a whole order; something left to pack. An order form billed from its packing lists stays open for the rest.
- **Closing the rest:**
  - "Mark the order form completed" on a packing list, or "Close the rest" on a part-packed order form (`POST /sales/orders/{id}/close`), closes what is left.
  - The order form becomes completed, with when, who and why (migration `096_packing_lists`: `closed_short_at`, `close_reason`, `closed_by`). It leaves the open list and no longer holds stock, so the stock check and the SKU picker show that stock free again.
  - Closing needs something packed first (`NOTHING_PACKED`; cancel an untouched order form instead), and a closed form can't be packed or closed again (`ORDER_CLOSED`).
  - The order form's page shows that it was closed, when and why.
- **Packing on save** now locks the order form row, so two packing lists saved at once can't both take the last pieces.
- **The packing list print** (`/sales/deliveries/{id}/packing-slip`, now `PackingList_<no>.pdf`):
  - Billed To and Shipped To (the order form's ship-to when it differs), each with state and GSTIN;
  - buyer PO, packing list number, date, transport, destination, LR and vehicle;
  - lines grouped by product and colour with the sizes summed up in size order ("S-9, M-10"), qty, unit and boxes; free goods on their own line;
  - total qty and boxes; cartons, weights, marks and notes.
- **Invoice from a packing list:**
  - "Create Invoice" on the packing list opens New Invoice with it chosen. Once billed, the packing list links to its invoice instead.
  - A packing list's invoice is rounded to the rupee (half a rupee up) and keeps the round off, like the order form's. The invoice dialog's preview shows the round off.
  - The lines already carry their share of the order form's discounts, so nothing else changes.
- **Wording:** "Packing Lists" in the nav and hub; the invoice and return dialogs say packing list and order form.

**Backend tests** (`tests/test_packing_list.py`, 2 tests, both pass):
- **The print's grouping:** sizes summed in size order, colours apart, free goods apart from paid ones of the same colour, SKU shown when there are no sizes.
- **The whole flow:**
  - only the customer's open order forms are listed; one invoiced whole, a cancelled one and another customer's are not;
  - what's left and boxes;
  - a partial packing list leaves the rest open; stock goes out; more than is left is refused;
  - the print;
  - the invoice from it: 1,350 taxable after the 10% entry, IGST because it ships to Karnataka, 1,417.50 rounded to 1,418;
  - the order form stays open after that invoice;
  - "Mark completed" closes the rest with its reason trimmed, frees the held stock, and drops it from the open list; packing it again is refused;
  - closing from the order form: refused before anything is packed, then closes; a second close is refused;
  - an invoice of 94.50 rounds to 95 (half a rupee up, not to even);
  - isolation: another company gets 404 for the open list, the close and the print.
- **Mutation checks:** it fails with each of seven parts removed in turn:
  - closed forms still counted as holding stock;
  - forms invoiced from a packing list dropped from the open list (the first try didn't catch this; a check was added);
  - "Mark completed" ignored;
  - closing allowed before anything is packed;
  - rounding half to even (the first try's 1,417.50 rounds the same both ways; the 94.50 invoice was added);
  - sizes not in size order;
  - free goods grouped with paid ones (a case was added).
- **Two survivors are equivalent:**
  - the "not closed" filter on the open list (a closed form is already completed, which the status filter drops);
  - trimming the reason in the service (both request schemas already trim).

**Harness:** `obf-packing.mjs` passes 54 of 54, run twice.
- **Page and dialog:**
  - the page and nav are called Packing Lists;
  - Save is off and says what's missing;
  - Order Form is off until a customer is picked.
- **Customer dropdown:** both QA customers listed, no add-new (a new customer has no order forms), search narrows, % taken literally, B's customers not offered, Escape closes only the dropdown, Clear empties it and locks the order form again.
- **Order form dropdown:**
  - follows the customer;
  - lists only the customer's open forms by buyer PO, with "18 of 18 left · 3.2 boxes";
  - search narrows; Clear empties the lines.
- **Lines:**
  - everything left comes in, the bag marked Free;
  - transport and Goods To from the order form;
  - warehouse options;
  - totals follow the quantities (16, 2.8 boxes);
  - more than is left is stopped;
  - take a line off and add it back;
  - Mark completed offered for the 2 left;
  - print on save on.
- **Saved:**
  - the PDF downloads as PackingList_….pdf;
  - 3 lines, 16 pieces, to Erode;
  - stock out by 4; the order form part packed;
  - the detail shows the PO and Goods To and prints again;
  - the list finds it by buyer PO.
- **Invoice:**
  - Create Invoice opens the dialog with the packing list chosen;
  - the preview shows 1,330 taxable, CGST and SGST 33.25, round off 0.50 and total 1,397;
  - the invoice saves at 1,397 with 0.50 round off;
  - the packing list then links its invoice;
  - the order form stays open for packing.
- **Close the rest:**
  - offered on the part-packed order form, which lists its packing lists;
  - asks first ("The 2 not yet packed won't be sent"); Escape keeps it open;
  - closes with the trimmed reason; the page shows when and why;
  - Create Packing List goes, and the form leaves the open list.
- **From an order form's page:**
  - Create Packing List opens the dialog with the customer and order form filled in;
  - saving with Mark completed closes the rest with its reason;
  - the customer then has no open forms, and the dialog says so.
- **Isolation:** B can't list A's customer's order forms, open or print A's packing list, or close A's order form.
- **Also:** no console errors.
- **Cleanup:** open order forms are cancelled and the products and customers switched off. Packing lists and the invoice can't be cancelled, so they stay as tagged QA records in QA Co A.
- **Harness bugs fixed while writing it:**
  - a cleared dropdown shows its empty option's label, not "";
  - the "Taken off" heading is CSS-uppercased.

**Noted:**
- The older `deliveries.mjs` and `orders.mjs` harnesses look for the old "Delivery Challan" labels. They are kept as the evidence of their own runs.
- A packing list made from an order form's own page still works for an order form billed whole, as before. Only the open list leaves those out.

**Defects found:** none in the app.

## 77. Change request: Order Booking Form, phase 6: work copy, cost per SKU, short of stock (21 Dec 2026)

**What changed:**
- **Work copy** (`GET /sales/orders/{id}/work-copy`, the "Work Copy" button on an order form, `WorkCopy_<buyer PO>.pdf`): the order form for the team, with no prices.
  - It shows buyer, buyer PO, booked and due dates, transport and Goods To.
  - Lines are grouped by product and colour with the sizes ordered ("S-22, M-4"), qty, unit and boxes, free goods on their own line, and what is still left to pack ("All", the sizes left, or "Nothing").
  - It also shows notes, and a notice when the form was closed.
  - It needs `sales.view` only.
- **Cost per SKU** (`services/order_costing.py`). The first of these that applies:
  1. the stock the line would take now, oldest batches first, each at its own cost, up to the line's qty (all of the stock if there is less);
  2. the SKU's latest batch with a cost, even if used up: a production lot's cost per piece or a purchase rate;
  3. the SKU's cost price, else the product's.
  - Batches with no cost are skipped. A line with none of these has no cost and is left out of the margin, which says how many lines that is.
- **Margin** = the line's taxable value (after its share of the order's discounts, before tax) less its cost. Free lines are all cost. A paid line selling for less than its cost is "below cost".
- **Where costs show** (only for users with `inventory.value`):
  - the order form's footer: Cost, Margin and %, the lines below cost by number and product, and lines with no cost. The numbers come from the server's totals preview, which adds `costs` only for those users;
  - a "Cost & margin" table on the order form page (`GET /sales/orders/{id}/costing`, 403 without `inventory.value`): cost per piece, where it came from, cost, margin and % per line, with below-cost lines marked.
- **Short of stock** (`GET /sales/orders/{id}/shortage`, `sales.view`):
  - For each line of an open order form: what is left to pack, stock in all warehouses, what the company's other open, not-closed order forms hold (as the stock check counts it), and what is short. Lines of the same SKU share its free stock, first line first.
  - The order form page lists the short lines. For users with `production.create` there is a "Plan production" link per product.
- **Plan production** opens New Production Lot with the order form linked (`sales_order_id`). It fills in:
  - the customer, the buyer PO as order reference and the due date;
  - the product's style and its pieces per box;
  - the short pieces by size and the total.
  - A notice says which order form and how many pieces. Saving goes to the new lot.
- **Shared code:** the packing list print and the work copy build their lines with one helper. `downloadPdf` replaces the packing-slip-only download.

**Backend tests** (`tests/test_obf_cost.py`, 2 tests, both pass):
- **Margin:** free lines, below cost, unknown cost, order % (33.04).
- **Cost sources in order:**
  - stock in FIFO order (15 pieces: 10 at 50 + 5 at 60 = 53.3333; 500 pieces with 20 in stock = their average 55);
  - a used-up SKU takes its latest costed batch (production 70, past a newer zero-cost batch and an older purchase at 40);
  - the variant's cost price, then the product's;
  - nothing gives no cost;
  - another company's batches count for nothing.
- **Form preview:** cost 1,070 and margin 172, with the 10% entry spread and the free line all cost; no costs without `inventory.value`.
- **Saved order costing:** the same, 403 without `inventory.value`.
- **Shortage:**
  - 20 in stock and 23 held by two other forms: 10, 12 and 4 short; 26 short for the product with its style; by size S 22 and M 4;
  - after the other forms are cancelled, the two lines share the 20 (0 and 2 short);
  - another company gets 404.
- **Work copy:** a PDF named by the buyer PO. Its HTML (the PDF step is swapped out in the test) has the PO, product, "S-22" and "M-4" and "All" left, and no ₹, Rate, Amount or price.
- **Mutation checks:** it fails with each of ten parts removed in turn:
  - newest batches first;
  - the oldest instead of the latest batch;
  - the product's cost price before the variant's;
  - the company filter on batches;
  - free lines counted as below cost;
  - the form itself counted as holding stock;
  - lines not sharing free stock;
  - costs on the preview without `inventory.value`;
  - the costing without `inventory.value`;
  - zero-cost batches used.
  - Two of these needed the test made sharper first: lines of 10 and 12 so sharing shows, and a newer zero-cost batch.

**Harness:** `obf-cost.mjs` passes 20 of 20, run twice.
- **Form:**
  - three lines from the picker;
  - Cost ₹1,060 and Margin ₹400 (27.4%), with line 2 named below cost;
  - priced above cost, the warning goes.
- **Order page:**
  - Work Copy downloads `WorkCopy_<PO>.pdf`;
  - Cost & margin shows the totals; size 1 at the FIFO 53.33 (cost 800, margin 400, 33.33%); size 3 from the cost price (25, margin 30, 37.5%); size 2 marked below cost (70 vs 60, −30, −16.67%) and "1 line is priced below cost".
- **Short of stock:**
  - size 2 (3 left, 5 in stock, 5 held by the other form, 3 short) and size 3 (2 short); size 1 not listed;
  - "Plan production: … · 5 pcs".
- **Plan production:**
  - the lot dialog says what it plans;
  - style, customer and order reference are filled in, with sizes 2 and 3;
  - the lot saves linked to the order form with 5 pieces, the style, 5 per box, and 3 + 2 by size.
- **Access:**
  - a user without sales or stock-value access is refused the costing;
  - B gets 404 for A's costing, shortage and work copy.
- **Also:** no console errors.
- **Cleanup:** deletes the lot, cancels the order forms, and switches off the product, style and customer.
- **Regression:** `obf-totals.mjs` (32/32) and `obf-packing.mjs` (54/54) were run again after these changes.

**Defect found and fixed (D-322):**
- **Symptom:** a lot planned from an order form lost its sizes. It saved 5 pieces as a total, not 3 + 2 by size.
- **Root cause:** `LotSizePlan` resets the size rows to the style's own sizes whenever a style loads, which overwrote the sizes Plan production had filled in.
- **Fix:** it takes `keepRowsForStyle` and keeps the caller's rows the first time that style loads. Choosing another style still resets them, as before.

**Noted:**
- The QA viewer users have no sales access, so the UI hiding of costs from a sales user without `inventory.value` was checked in the backend test (no costs on the preview, 403 on the costing). The pages show the cost panels only when `can("inventory.value")`.
- The first harness run expected size 3, priced at 10 against a cost of 25, not to be below cost. That was the harness's arithmetic; the app was right. It now sells at 40.

**Defects found:** D-322 (above).

## 78. Change request: Invoice, phase 1: invoices from packing lists (21 Dec 2026)

**What changed:**
- **One packing list is one bundle.**
  - The packing list form's weight field is now "Bundle Weight (kg)" (stored as the packing list's gross weight). The printed packing list shows "Bundle weight: N kg".
  - The Packing Lists page opens on **Pending invoice**: sales packing lists no live invoice bills yet. **Invoiced** and **All** are the other tabs, and the list has an Invoice column (Pending / Invoiced).
- **New invoice from packing lists** (`POST /sales/invoices/from-packing-lists`, with a `…/preview` that saves nothing). This is now the default in New Invoice, and "A whole order form" is still there.
  - **Choosing:** the customer (with outstanding), then any of its packing lists not yet invoiced (`GET /sales/invoices/pending-packing-lists`), from any of its order forms. Each shows its date, buyer PO, qty and bundle weight.
  - **Each line** is billed at its order line's rate, with that order form's discounts carried pro rata to the quantity packed. On top of that:
    - a **discount % per line** (in place of H.Bill: a real discount the customer pays less by; free lines can't take one);
    - the invoice's **other entries** (named % or ₹ discounts or charges, e.g. "Open discount"), spread over the paid lines before tax. Coupons stay on the order form.
  - **GST** is per line at the order line's rate. The total is rounded to the rupee, with the round-off kept.
  - **Refused:**
    - another customer's packing list;
    - a packing list that isn't a sale or is already billed;
    - one dated after the invoice;
    - packing lists from order forms with different GST type or ship-to;
    - a discount on a line not on these packing lists.
  - **Other details:** transport and Goods To (defaulted from the packing lists, else the order form), vehicle no. (upper-cased), LR no., LR date and LR amount, and the number of bundles (packing lists), each bundle's weight and the total weight.
  - **Due date:** the invoice date plus the customer's credit days, unless set.
  - **Money:** advances received on the order forms are applied first, then any **Received now** amount (with its mode) is saved as a receipt applied to the invoice. Anything over the balance stays as an advance on that receipt.
  - **Print:** "Print the invoice after saving" downloads the PDF, which now lists the invoice's own lines.
- **New data** (migration `097_invoice_lines`, adds only):
  - `invoice_items` and `invoice_charges`, each with RLS and registered with the tenant guard;
  - `deliveries.invoice_id`;
  - on `invoices`: source, ship-to, agent, transport, destination, tax type, LR no./date/amount, vehicle, bundles, total weight, total qty.
  - Existing invoices get source "challan" or "order".
- **Billed once, by any route.**
  - An invoice of packing lists has no order or challan of its own, so it never looks like a whole-order invoice.
  - A packing list counts as billed if a live invoice links it, its own challan invoice exists, or its order form was invoiced whole.
  - The old single-challan and whole-order routes now also see packing lists billed this new way.
  - An order form's invoiced value includes these invoices.
- **Invoice page:**
  - the packing lists it bills (links), buyer order numbers, agent, transport, Goods To, vehicle, LR, bundles and weight;
  - its lines (PL, item, HSN, qty, rate, disc %, taxable, GST, total) and other entries;
  - a notice if printing after saving failed.

**Backend test** (`tests/test_invoice_from_pls.py`, passes):
- **Pending:** lists the customer's four packing lists, with qty 7 and a bundle weight of 40.
- **Preview of two packing lists from two order forms:**
  - Tee: 6 × 100 = 600, the order's 10% leaves 540, 5% here leaves 513, and its share of the ₹50 open discount is 23.05, giving 489.95.
  - The free bag comes to 0.
  - Taxable 1,063.00, CGST = SGST 26.58, subtotal 1,200, discount 137, total 1,116, round-off −0.16.
  - 2 bundles, 60 kg, 11 pieces; buyer POs in order; due in 15 days; 100 advance available.
- **Refused:** discount on a free line, another customer's packing list, mixed GST type, a line not on these packing lists.
- **Saved with 200 received:**
  - paid 300 (100 advance + 200), balance 816, partial;
  - 3 lines whose taxable adds up to the invoice's; one entry of 50;
  - the detail lists its packing lists and buyer POs; the PDF downloads.
- **Billed once:**
  - both packing lists leave pending;
  - billing one again is refused by the new route, the single-challan route and the whole-order route.
  - A challan invoice also takes its packing list off pending. With an order billed both ways, the packing list on the new invoice is still refused by the single-challan route.
- **Lists:** the packing list shows its invoice; `billing=pending` / `invoiced` filter the list; the order form's invoiced value counts the new invoice.
- **Isolation:** another company gets 404 for pending, preview and the invoice.
- **Mutation checks:** it fails with each of eight parts removed or changed in turn:
  - the already-invoiced check;
  - the challan-invoice part of "billed";
  - the linked-invoice part of "billed";
  - the order's discounts not carried (rate × qty instead);
  - the line discount ignored;
  - the old route not seeing packing-list invoices (`+` → `or`);
  - order advances not applied;
  - the mixed-GST check.
  - One needed the test made sharper first: the case of an order billed both ways.

**Harness:** `inv-pls.mjs` passes 47 of 47, run three times.
- **Packing Lists page:** opens on Pending invoice, shows the four new lists marked Pending, and the form asks for Bundle Weight.
- **New Invoice:**
  - opens on Packing lists; Create is off until a customer is chosen.
  - **Customer dropdown:** options, search, a literal %, B's customers not offered, Escape keeps the dialog open. Packing lists follow the customer; outstanding is shown.
  - **The three packing lists** show their bundle weights.
  - **Two loaded give three lines.** The bag is Free, with its discount box off.
  - **Totals:** 993.00 → 1,043.00. With 5% on the tee: taxable 967.35. With a ₹20 Open discount: taxable 947.35, net 995.00, round-off 0.29. The ₹50 advance notice and both buyer POs are shown.
  - **Other entries:** no coupon box; the entry "By" dropdown offers % and ₹.
  - **Due date** comes from the credit days.
  - **Other details:** bundles 2, weights "40, 20 kg", total 60 kg; transport placeholder from the order.
  - **Unticking** a packing list drops its lines; ticking it again restores the same total.
  - **Mode dropdown:** all six modes, and search narrows.
- **Save:**
  - prints `Invoice_….pdf`;
  - paid 150 (50 advance + 100 UPI), balance 845; LR, vehicle upper-cased, 2 bundles, 60 kg, due in 10 days;
  - the invoice page shows the packing lists, buyer POs, LR, "Bundles: 2 · 60 kg", three lines and the open discount.
- **After saving:**
  - Pending keeps only the other two lists; Invoiced shows the two billed; the packing list links its invoice;
  - "Create Invoice" from a packing list opens with that customer and list ticked, without the billed ones;
  - "A whole order form" mode is still there.
- **Isolation:** B gets 404 for pending, the invoice, its PDF and preview.
- **Also:** no console errors.
- **Regression:** `obf-packing.mjs` passes 54 of 54, twice, after its invoice step was moved to the new dialog.

**Noted:**
- The old page-61 harness `invoices.mjs` was already broken before this phase. It creates order forms without a buyer PO, which has been required since 5d1942d. Its dialog checks are now covered by `inv-pls.mjs`, so it was not rewritten.
- The plan's separate "open discount" column wasn't needed. The open discount is an other entry like the order form's, so it prints and adds up the same way.

**Defects found:** none in the app. The first test run failed on the test's own data: the customer's out-of-state address became the default ship-to, so the "in-state" order was IGST. The app was right, and the test now gives that address a non-default type.

## 79. Change request: Invoice, phase 2: printed invoice and bank accounts (21 Dec 2026)

**What changed:**
- **Bank & cash accounts** (migration `098_bank_accounts`, table `company_bank_accounts`, with RLS and tenant guard):
  - Each has a name, a type (Bank or Cash), and for a bank: bank, branch, account no. (6–18 digits), IFSC (4 letters, 0, 6 letters/digits; typed in capitals) and an account name if not the company's.
  - **One default:** choosing a new default clears the old one, and a partial unique index backs this up. An inactive account can't be the default.
  - **Print on the tax invoice:** cash is never printed. Names are unique per company, case ignored.
  - **No deletes:** an account is switched off, and inactive accounts leave the list unless "Show inactive accounts" is ticked. The type can't change once saved.
  - Every company gets a "Cash" account (the migration for existing companies, `initialize_company` for new ones).
  - **API:** `GET /admin/bank-accounts` (settings, finance or sales view, for the later money screens); `POST` and `PUT /admin/bank-accounts/{id}` (settings).
  - **UI:** Settings → Company → Bank & Cash Accounts, with an add/edit dialog and a Type dropdown (SearchableSelect).
- **Invoice terms** (`companies.invoice_terms`, up to 2,000 characters): Settings → Company → Invoice. Printed at the foot of every tax invoice, line by line.
- **New printed invoice** (`tax_invoice.html`, `services/tax_invoice.py`) in the client's layout:
  - GSTIN band; company block with state and code.
  - **Billed To / Shipped To:** state, code, mobile, GSTIN ("Unregistered" when none). Invoice no./date, due date, place of supply (ship-to state and code), reverse charge No.
  - **Order block:** order no(s) and date(s), buyer order no(s), P.Slip nos, booked by, transport, goods to, LR no./date, vehicle, bundles, each bundle's weight ("25 + 35 = 60 kg"), and an e-way bill no. slot (filled in phase 3).
  - **Goods:** grouped by product and colour at one rate, discount %, HSN and GST, with sizes summed up ("S-3, M-4"). The free items are kept apart and marked Free. Amount = qty × rate.
  - **Totals:** Total value → Less: Discount → each of the invoice's own entries by name ("Less: Open discount", "Add: Freight") → Taxable value → CGST/SGST or IGST → Round off → Net amount.
  - **GST summary by rate** (for invoices with their own lines); the net amount in words (Indian numbering: crore, lakh, thousand; paise when there are any); terms, notes, "For {company} / Authorised signature".
- **Two copies:** `GET /documents/invoices/{id}/pdf?format=tax|transport`.
  - **Tax invoice** ("Original for recipient", the default): has the bank block of the default bank account marked for invoices.
  - **Transporter copy** ("Transporter copy" in red): no bank block. The template drops the bank block for this copy even if it is passed one.
  - On the invoice page, a "Tax invoice / Transporter copy" switch beside Download PDF changes the preview and the file name (`Invoice_…` / `Invoice_Transport_…`).
- **Older invoices** (one challan or a whole order form) print in the same layout, with lines taken from the challan or order at the order line's rate and discount.

**Backend tests** (`tests/test_invoice_print.py`, both pass; `tests/test_invoices_qa.py` updated, passes):
- **Amount in words:** 0, 19, 20, 99, 101, 1,116, 1 lakh, 2,05,010, 1 crore, 1,23,45,678, 100 crore, ₹12.50, ₹0.05.
- **Accounts:**
  - a view-only user can list but not add (403);
  - refused: bad IFSC (5th not 0; 10 characters), letters or too few digits in the account no., no bank name, inactive default, cash with an account no., an unknown type;
  - same name in other case → 409;
  - a second default takes over;
  - cash saves with no bank details, not default, not on invoice;
  - the type can't change (422);
  - inactive leaves the list unless asked.
- **Invoice of two packing lists:** a 10% line discount, a ₹20 open discount and ₹50 freight.
  - **Groups:** "S-3, M-4" qty 7 ₹700; the discounted S-3 apart; the free bag apart. Group values add up to the subtotal of 1,000.
  - **Totals:** 1,000 − 30 − 20 + 50 = taxable 1,000 exactly. CGST and round-off are as stored. Net ₹1,050, "Rupees One Thousand Fifty Only".
  - **Header:** packing lists, order no., buyer PO, 2 bundles, "25 + 35 = 60 kg", transport, goods to, LR, vehicle, place of supply "Tamil Nadu (33)", billed GSTIN and code, ship-to address.
  - **Bank:** the tax copy's HTML has the default bank (account no., IFSC, bank), terms and notes. The transporter copy has none, even when handed the bank.
  - **Other cases:** an unknown format → 422; `hide=due_date` drops the due date; with no account marked for invoices, no bank block; an older challan invoice prints (2 × ₹200).
- **Isolation:** another company gets 404 for the PDF and for changing an account, and doesn't see the accounts.
- **Mutation checks:** the tests fail with each of twelve parts changed in turn:
  - the transporter copy keeping the bank (twice: in the template call and in the endpoint);
  - the "print on invoice" filter;
  - the clearing of the old default;
  - discount % left out of the grouping;
  - the invoice's own discount entries counted twice;
  - lakh at 10 lakh;
  - the name check finding the account itself;
  - sizes in reverse order;
  - the discount row taken from the stored discount;
  - the challan invoice storing no discount;
  - the invoice's charges left out of the discount row.

**Harness:** `inv-print.mjs` passes 39 of 39, twice.
- **Invoice terms:** saved and kept after a reload, on two lines.
- **Accounts card:** shows the Cash account.
- **Type dropdown:**
  - options Bank and Cash; search narrows to Cash; no match shows nothing;
  - no Clear (required) and no add-new (fixed list);
  - Escape closes the list, not the dialog.
  - **Dependent fields:** Cash hides the bank fields; back to Bank shows them, still filled.
- **Checks in the dialog:** a short account no. and a bad IFSC are refused with the reason; the IFSC is typed in capitals; a duplicate name is refused by the server.
- **Saved:** the bank row shows bank, branch, number, IFSC, Default and On invoice, and it is the only default. The cash row shows Cash with no bank details.
- **Editing:** the type is fixed; switching an account off hides it; "Show inactive accounts" shows it marked Inactive.
- **The PDFs, read back with `pdftotext`:**
  - the invoice page loads the tax invoice: bank, account no., IFSC, the terms, amount in words, signature, "Original for recipient", the order block; file `Invoice_INV….pdf`.
  - **Transporter copy:** "Transporter copy", no bank details, still the goods and LR block; file `Invoice_Transport_INV….pdf`.
- **Isolation:** B doesn't see A's accounts, can't change one, and can't print A's invoice.
- **Also:** no console errors.
- **Clean-up:** terms put back; the tagged accounts switched off.

**Defect found and fixed (D-323):**
- **Symptom:** an invoice of one challan stored its discount as 0, even when the order line had a discount (subtotal ₹200, taxable ₹180, discount 0). Its printed totals would jump from ₹200 to ₹180 with no discount row, and the invoice list's discount figure was too low.
- **Root cause:** `create_invoice_from_delivery` sets the discount to the order's discount only for whole-order invoices. For a challan it wrote 0, because the challan's lines already carry their share in the taxable amount.
- **Fix:**
  - New challan invoices store the difference between their value and their taxable value.
  - The print works the discount row out the same way (value − own entries + charges − taxable). Older invoices whose stored discount is 0 therefore print correctly too, without changing any saved data.
- **Tests:** `test_invoices_qa.py` checks the stored ₹20, and that a row with discount 0 (as saved before the fix) still prints "Less: Discount −₹20.00".

**Caught while building (not shipped):** the first version of "add account" put the new account in the session before checking the name. An autoflush then saved it, and the check found the account itself and refused every new one with "already exists". It is now checked first and added after. The mutation "name check without excluding itself" covers it.

## 80. Change request: Invoice, phase 3: e-way bill (21 Dec 2026)

**What changed:**
- **E-way bills** (migration `099_eway_bills`, table `eway_bills`, with RLS and tenant guard).
  - Each row keeps: number, date, valid-until, status (generated / cancelled), provider (sample / nic), Part B as entered, the request and response as sent and received, and the cancel time, reason and remark.
  - **One live e-way bill per invoice:** checked in the service and backed by a partial unique index. Numbers are unique per company and provider.
- **The request** (`services/eway_bill.py` → `build_payload`) follows the NIC API's "generate e-way bill" call (v1.02, GENEWAYBILL):
  - **Header:** supplyType O, subSupplyType 1, docType INV, invoice no. and date (dd/mm/yyyy), transactionType 1.
  - **From:** company GSTIN, name, address in two lines of up to 120 characters, place, pincode, state code.
  - **To:** the customer's GSTIN, or `URP` when unregistered; the ship-to address and pincode. `toStateCode` comes from the buyer's GSTIN (else the billing state), `actToStateCode` from the delivery state.
  - **Totals:** taxable, CGST, SGST, IGST, cess 0, round-off as `otherValue`, and the invoice value.
  - **Part B:** mode 1–4, distance, vehicle no. (capitals, no spaces), vehicle type R / O, transporter ID and name, transport document no. and date.
  - **itemList:** the invoice's lines grouped by product, HSN, GST rate and unit. Qty and taxable are added up, the description is "Colour: sizes", the unit is mapped to the GST unit code (pcs→PCS, kg→KGS, m→MTR …, otherwise OTH), and the rates are split C+S or I.
  - **Not checked against the published page:** the NIC API page refuses automated reading (403), so the field names follow the published v1.02 schema as known. They should be checked against the sandbox once credentials exist.
- **What stops an e-way bill (shown before generating):**
  - a cancelled invoice, or an older invoice without its own lines;
  - an invoice no. the portal won't take, or a date in the future;
  - the company's GSTIN, state code, 6-digit pincode or address missing (pointing to Settings → Company);
  - an invalid customer GSTIN; a delivery address without a pincode or state;
  - a line without a 4–8 digit HSN (the products are named);
  - distance outside 1–4,000 km;
  - by road: a vehicle no. the portal won't take, or neither a vehicle nor a transporter ID (a transporter ID alone leaves Part B to the transporter);
  - by rail, air or ship: no document no. and date;
  - a transport document over 15 characters, dated before the invoice or in the future;
  - a transporter ID that is not 15 characters;
  - a live e-way bill already on the invoice.
- **Notices, which don't stop it:** an invoice under ₹50,000 (an e-way bill isn't required), and that this is a sample.
- **Validity:** one day per 200 km (per 20 km for over-dimensional cargo), at least one. Each day ends at midnight of the day after generation (rule 138(10)), so N days end at 23:59:59 on the Nth day after, by the Indian date.
- **Providers:**
  - **Sample (default for every company):** numbers 990000000001, 990000000002 … per company. Every screen and print says "SAMPLE – not valid for transport".
  - **NIC:**
    - **Login:** ACCESSTOKEN, with the password and a fresh 32-byte app key encrypted with the portal's RSA key.
    - **Requests:** the session key comes back AES-encrypted with the app key. Each request is base64 JSON, AES-256-ECB encrypted with the session key; replies are decrypted the same way. The cancel call is CANEWB (reason codes 1–4, remark).
    - **When it is used:** only for a company whose GSTIN is listed in `NIC_EWB_GSTINS` with every `NIC_EWB_*` setting present. These come from the environment only. It has not been run against the portal.
- **API:**
  - `GET /sales/invoices/{id}/eway-bill`: live and past e-way bills, Part B defaults from the invoice, provider, problems, notices.
  - `POST …/eway-bill/check`: saves nothing.
  - `POST …/eway-bill`: sales.edit.
  - `POST …/eway-bill/cancel`: reason duplicate / order cancelled / data entry mistake / others, plus a remark of 1–50 characters; only within 24 hours.
  - `GET /documents/invoices/{id}/eway-bill/pdf`.
  - The invoice detail carries the live e-way bill.
- **Prints:**
  - **The e-way bill** in form EWB-01 layout: 1 details, 2 addresses (from / dispatch from, to / ship to, with state names and codes), 3 goods (HSN, product and colour/sizes, qty with unit code, taxable, C+S+I+Cess+Cess non-advol), 4 transport, 5 vehicle. A sample has a red banner and a SAMPLE watermark; a cancelled one is marked CANCELLED with its reason.
  - **The tax invoice** shows the e-way bill no. in its order block, with "SAMPLE e-way bill – not valid for transport" under it for a sample.
- **UI:** an E-way bill panel on the invoice page.
  - **Before generating:** what's missing; Generate e-way bill.
  - **The dialog:**
    - **Prefilled** from the invoice: vehicle, LR no./date, transporter.
    - **Fields:** distance; Mode and Vehicle type dropdowns. Rail, air and ship hide the vehicle and make the document required.
    - **Checks** run live, and Generate stays off while there are problems.
  - **After generating:** number, SAMPLE badge, made, valid until, mode/distance/vehicle; Print e-way bill; Cancel e-way bill (Reason dropdown, remark) while within 24 hours.
  - **Also:** cancelled ones are listed with their reason, and the invoice preview reloads with the new number.
- **Also:** the invoice API now upper-cases the vehicle no. and drops its spaces. Before, only the form did that.

**Backend tests** (`tests/test_eway_bill.py`, all three pass):
- **Validity:** 1, 200, 201, 450 and 4,000 km; over-dimensional cargo at 25 km; made at 23:30 still runs to midnight of the next day; a UTC time counts by the Indian date.
- **Formats:** vehicle numbers accepted and refused; address split; portal time read and written.
- **NIC:** AES round trip; RSA sealing opened with the private key. It stays off unless every setting is there and the GSTIN is listed (case ignored); a blank password turns it off again.
- **For an invoice:**
  - **Opening the dialog:** no bills, sample, no problems; defaults are the vehicle upper-cased, the LR and the transporter; sample noted, no ₹50,000 notice for ₹63,000.
  - **The request:** every header field above. From is the company (pincode 641601, code 33); To is the customer's GSTIN at the Coimbatore ship-to (641001). The totals add up to the invoice value. Part B is cleaned. Both sizes form one item: HSN 6109, 60 KGS, 2.5 + 2.5, description "Red: S, M".
  - **Out of state:** IGST, state 29, and a ₹50,000 notice. An unregistered buyer goes as URP with state 33.
  - **Stops:** no distance; a bad vehicle; neither vehicle nor transporter (and a transporter alone is fine); a bad transporter ID; rail without a document; a document before the invoice; a 16-character document; 4,001 km (422); the company pincode removed; a line without HSN (also refused on generate, EWB_INVALID).
  - **Generate:**
    - view-only gets 403;
    - made: 99…, 12 digits, can be cancelled, valid two days to midnight, request and response stored;
    - a second one is refused (EWB_EXISTS) and shown as a problem;
    - the invoice detail shows it.
  - **Prints:** the invoice print carries the number, marked sample. The e-way bill print shows the SAMPLE banner, HSN, ship-to, transporter, vehicle and "2.5+2.5+0+0+0" (IGST: "0+0+5+0+0"). An invoice without one gives 404.
  - **Numbering** runs on per company.
  - **Cancel:**
    - refused: a bad reason, a blank remark, 51 characters, a view-only user;
    - after cancelling, the invoice has none; cancelling again → EWB_NONE;
    - the cancelled one prints marked CANCELLED;
    - a new one gets the next number;
    - after 25 hours it can't be cancelled (EWB_CANCEL_WINDOW).
  - **NIC configured (portal call stubbed):** provider nic, number and validity taken from the reply. GENEWAYBILL is sent with this GSTIN and the invoice no.; cancel sends CANEWB `{ewbNo, cancelRsnCode 1, cancelRmrk}`.
  - **Isolation:** another company gets 404 for view, check, generate, cancel and print.
- **Mutation checks:** the tests fail with each of fourteen parts changed in turn:
  - 100 km a day;
  - one day short;
  - the UTC date;
  - no "already has one" check;
  - no 24-hour limit;
  - no URP;
  - billing address in place of ship-to;
  - CGST/SGST rates on an IGST invoice;
  - numbers always from 1;
  - no vehicle/transporter check;
  - the ₹50,000 notice reversed;
  - NIC on without the GSTIN listed;
  - NIC cancel never called;
  - no "document before the invoice" check.

**Harness:** `inv-ewb.mjs` passes 41 of 41, three runs.
- **QA Co A without GSTIN, pincode or address:** the panel lists exactly those three, and Generate is off.
- **With sample company details set for the run:**
  - nothing is missing; the dialog is prefilled (vehicle as TN39BX4521, LR no./date, transporter); the distance is asked for first.
  - **Mode dropdown:** four modes, search, no Clear, no add-new. Rail hides the vehicle and requires the document; without one it is refused with the reason. Back to Road, the vehicle is still filled. 4,001 km is refused.
  - **Vehicle type dropdown:** options and search; Escape closes only the list.
  - **Vehicle no.:** a bad one is refused; it is typed in capitals.
  - **Ready:** nothing to fix, the sample note, no ₹50,000 note for ₹56,700.
- **Generated:**
  - the panel shows the number, the SAMPLE badge, valid until (2 days for 362 km, to 23:59:59) and "Road · 362 km · TN39BX4521".
  - The invoice preview reloads with the number, marked sample.
  - **Print e-way bill** downloads `EwayBill_<no>.pdf`. Read back: SAMPLE banner, the number, parts 1–5, both GSTINs, "Karnataka (29)", HSN 61091000, "120 PCS", vehicle, transporter, LR, "0+0+5+0+0".
- **Cancel:**
  - off until reason and remark;
  - **Reason dropdown:** four reasons, search, no Clear;
  - the cancelled one is shown with its reason;
  - a new one gets the next number.
- **Isolation:** B can't view, make, cancel or print.
- **Also:** no console errors.
- **Clean-up:** the company details are put back (blank). The invoice keeps a live sample e-way bill; its PDFs are in `qa-evidence/inv-ewb/` and were sent to the user.

**Defects found and fixed (D-324, D-325):**
- **D-324:**
  - **Symptom:** an invoice saved through the API kept a vehicle no. as typed ("tn39ab1234"), and the e-way bill dialog then offered it in lower case.
  - **Root cause:** only the New Invoice form upper-cased it.
  - **Fix:** `InvoiceFromPackingListsIn` now writes it in capitals without spaces, and the e-way bill defaults clean it too.
- **D-325 (found by the harness):**
  - **Symptom:** the e-way bill print's tax rate column read "2.5+2.5+0+0" for CGST/SGST lines but "5+0+0" for IGST lines, so an IGST rate looked like a CGST rate.
  - **Root cause:** the parts were joined differently for the two cases.
  - **Fix:** all five parts are always shown (C+S+I+Cess+Cess non-advol), as on the official form. The test now checks both.
- **Also caught while building:** the generate endpoint read `user.id` (the user object has `user_id`), so the first test run got a 500. A duplicate "Close" button name in the dialog was renamed "Not now".

## 81. Change request: Invoice, phase 4: sales return by invoice, with its credit note (22 Dec 2026)

**What changed:**
- **Migration `100_returns_by_invoice`** (only adds columns):
  - `sales_returns.invoice_id`;
  - `sales_return_items.invoice_item_id` and the value credited for the line (taxable, CGST, SGST, IGST);
  - `credit_notes.sales_return_id`, `round_off` (default 0) and `applied_amount` (how much of the note came off the invoice; empty on older notes).
- **Returning goods against an invoice** (`SalesService.create_return_from_invoice`, `POST /sales/returns/from-invoice`, sales.create). Everything happens in one transaction:
  - **Locks:** the invoice is locked, then its packing lists, so a receipt, another return or a challan return can't take the same pieces or balance at once.
  - **Lines:** each line is one of the invoice's own lines.
  - **How many can come back:** no more than the invoiced qty less earlier returns of that line, and no more than is left on its packing-list line. Challan returns count too.
  - **Refused:** non-returnable packing-list lines; a return date before the invoice; a line entered twice; a qty of 0; a line from another invoice. An older invoice without its own lines → NO_INVOICE_LINES, "return it by packing list".
  - **Stock:** usable/resale stock goes back to the packing list's warehouse at the cost it left at (the delivery's FIFO cost). Scrap and wastage are recorded without stock.
  - **The credit note** (number CN…) is raised with it:
    - **Value per line:** the returned share of the line's taxable value and each GST, rounded to the paisa. The last pieces of a line take whatever of it isn't credited yet, so a line's credits add up to the line exactly.
    - **Tax kind:** the same GST as the invoice.
    - **Round-off:** the invoice's round-off goes on the note that returns the last of the invoice, so all its notes add up to the invoice total.
    - **Free lines** credit nothing; a return of only free goods raises no note.
  - **Settlement:** the note takes what's still owed on the invoice (`applied_amount`) and the invoice balance and status follow. Anything over that is credit on the customer's account. The customer ledger already counts the whole note.
- **API:**
  - `GET /sales/invoices/{id}/returnable`: the invoice's lines with SKU, packing list, invoiced, returned, left, rate and GST, plus the balance and amount already credited.
  - `GET /sales/invoices?search=`: invoice no., customer, or a buyer PO on any of its order forms.
  - The invoice list now carries each invoice's buyer PO nos. (one query per page).
  - `GET /sales/returns?invoice_id=`.
  - A return carries its invoice and its credit note (amounts, applied, on account). Its lines carry the invoice line and the credited value.
  - A credit note carries its return no., round-off and applied amount.
- **Reports:** the per-invoice "credited" figure in the sales summary and the receivables list now counts what each note took off the invoice (`applied_amount`, else the total on older notes). A note that is partly credit on account no longer shows more credited than was owed.
- **Prints:**
  - **A return against an invoice** shows "Against invoice", its credit note, each line at its credited value (not our stock cost), and the note's taxable, GST, round-off and total.
  - **A credit note raised by a return** lists the goods (name, SKU, qty, rate, taxable) and "Sales return SR…". When part of it went on account, it shows "Settles on the invoice" and "Credit on account". A finance user can print it without sales access.
- **UI:**
  - **Returns page → New Return** has a **Return against** switch: Invoice (default; credit note raised with it) or Packing list (older invoices, as before).
  - **The invoice form:**
    - **Invoice dropdown:** labelled "number · customer", described "date · PO … · total". It is searchable by any of those and clearable. It lists invoices made from packing lists; older invoices are left out with a note.
    - **The lines:** SKU, packing list, invoiced, returned, left, rate, return qty and a Disposition dropdown.
    - **Preview:** about how much the credit note comes to, with its GST kind, how much comes off the invoice's balance, and how much stays as credit on account.
  - **The list** has Invoice and Credit note columns, and its search also finds the invoice no. and credit note no.
  - **The return page** links to its invoice and shows a Credit note section: number (linking to the note), taxable + GST (+ round off) = total, and what it settled. Each line shows its credited value.
  - **The invoice page** lists its returns, each with its credit note and any amount on account.

**Backend tests** (`tests/test_returns_by_invoice.py`, passes; the full suite was 207 of 208 before it, the one failure being the SKU list, fixed below):
- **Search:** the invoice is found by buyer PO, number and customer, and carries its buyer PO; unknown text finds nothing.
- **Returnable:** all lines, the SKU, the packing list no., free marked; CGST/SGST invoice; balance = total.
- **Two of six back:**
  - taxable 186.00 (558 × 2/6), CGST/SGST 4.65 each, total 195.30, no round-off, all applied;
  - the invoice balance is down by 195.30 and it is "partial";
  - two back in stock at 40 (the cost they left at) in the packing list's warehouse.
  - **Prints:** the return shows "Against invoice", its credit note, rate 93.00, amount 186.00, total 195.30. The note shows its return, the product and the SKU. The credit note detail names the return.
- **Caps:**
  - 5 more → "only 4";
  - after a challan return of 1 from the same packing list, returnable shows 2 returned / 3 left and 4 → "only 3".
- **Paid in full, then the whole RM line scrapped:** the note equals the line; applied 0, all on account; the invoice stays paid at 0; no stock moved. The print shows "Settles on the invoice ₹0.00" and "Credit on account". The ledger shows both notes as credits.
- **Free bag back:** return made, no credit note.
- **A whole IGST invoice back in two returns:**
  - both notes IGST only; round-off only on the second;
  - the notes add up exactly to the invoice's taxable, IGST and total;
  - balance 0; returns listed by invoice with their notes; one more → "only 0".
- **Non-returnable:** a packing-list line marked non-returnable is refused (NOT_RETURNABLE), and allowed again once reset.
- **Refusals:** another invoice's line (BAD_LINE); date before the invoice (BAD_DATE); a line twice and qty 0 (422); an older invoice without lines (NO_INVOICE_LINES).
- **Isolation:** another company gets 404 for returnable, return and the return itself.
- **Mutation checks:** the test fails with each of eight parts changed in turn:
  - no qty cap;
  - no packing-list cap;
  - the last pieces not taking the remainder;
  - no round-off on the last return;
  - the whole note applied regardless of the balance;
  - no non-returnable check;
  - no date check;
  - earlier returns not counted.
- **Related tests rerun and passing:** credit notes, invoices, all seven reports tests, the challan return, invoice from packing lists, SKU coverage.

**Harness:**
- **`inv-returns.mjs`** passes 44 of 44, two runs.
  - **Modal:** the switch (Invoice first); Create off with the reason.
  - **Invoice dropdown:**
    - this company's packing-list invoices only (11 of 11); the older invoice and company B's invoices not offered;
    - search by buyer PO, customer and number (one match each, the PO shown); "no match" for unknown text;
    - Clear empties the invoice and its lines.
  - **Lines:** SKU, packing list, invoiced, left, rate; quantities plain.
  - **Checks:** 12 of 10 is blocked with "only 10 can be returned". 3 → the preview shows ₹629.97 and "comes off the invoice's balance".
  - **Disposition dropdown:** four choices, search, no Clear; no native selects.
  - **Errors:** a server refusal is shown in words.
  - **Saved:**
    - the return opens; its note is 3/10 of the line incl. GST, all applied;
    - three back in stock at 80;
    - the return page links the invoice and shows the note, its amount and what it settled, and the credited value per line; the note's link opens the note;
    - the list finds it by invoice no. with both columns;
    - the invoice page lists the return, "3 pcs" and the note; the invoice balance is down by the note.
  - **After paying the rest:** "3 returned, 7 left"; the preview says nothing is owed and all of it is credit on account. Saved: round-off on the note, the two notes add up to the invoice, all on account, and the return page says so. Nothing is left to return.
  - **Prints** (read back with pdftotext): the return shows the invoice, the note and the total; the credit note shows its return, the goods, Round off and Credit on account.
  - **Packing-list mode** shows its own form; Escape closes; B gets 404 three ways; no console errors.
- **`returns.mjs`** (the older challan returns) passes 55 of 55, two runs. It now picks "Packing list" first.
  - Its setup had stopped working since the order form made the buyer PO required, so it now sends one.
  - It also looked for the old "Select delivery" placeholder, now "Select packing list".

**Defects found and fixed (D-326):**
- **D-326 (found by the harness):**
  - **Symptom:** the invoice picker on the new return couldn't be cleared once chosen, and neither could the packing-list picker on a challan return.
  - **Root cause:** SearchableSelect only offers Clear when told to or when it has an empty option, and neither picker asked for it.
  - **Fix:** both are `clearable`.
- **Also caught while building:** the service read the new return's id after expiring it, so the first test run got a 500 (MissingGreenlet). The id is now kept before expiring. The SKU coverage test flagged the new `ReturnableLineOut`, which is now in its list.

**Open observation (not changed):** a return against a challan still prints our stock cost as its rate and amount, because those returns have no credited value. Returns against an invoice print the credited value.

## 82. Change request: Invoice, phase 5: proforma invoices (22 Dec 2026)

**What changed:**
- **Migration `101_proforma`** (only adds):
  - **`proforma_invoices`** (RLS, tenant guard).
    - **Holds:** number PI…, order form, customer, date, valid until; the order form's totals snapshotted at issue (subtotal, discount, taxable, CGST/SGST/IGST, round-off, total, qty); the advance asked; notes; status issued / cancelled, with the cancel time and reason.
    - **Checks:** status; advance asked > 0; valid until ≥ date. The number is unique per company.
  - **`payments.proforma_id`**: an advance recorded against a proforma. The receipt also carries the order form, so the invoice applies it.
- **Issuing** (`POST /sales/orders/{id}/proformas`, sales.create):
  - It takes the order form's totals, and an order form can have several.
  - **Refused:**
    - a cancelled order form (ORDER_CANCELLED);
    - a fully sent one (ORDER_COMPLETED: "bill it with a tax invoice instead");
    - a date before the order form or in the future (BAD_DATE);
    - valid until before the date (422);
    - an advance asked above the total (ADVANCE_TOO_HIGH);
    - an order form with no value.
- **Cancelling** (`POST /sales/proformas/{id}/cancel`, sales.edit): needs a reason. It can be done once (ALREADY_CANCELLED). Money already received stays on the order form.
- **Recording an advance** (`POST /sales/proformas/{id}/advance`, finance.create):
  - It is a receipt (REC…) on the order form, linked to the proforma.
  - **The account:**
    - an optional bank/cash account from Settings → Company, stored as the receipt's account;
    - cash must go to a cash account and other modes to a bank account (WRONG_ACCOUNT);
    - inactive accounts are refused.
  - **Refused:** a cancelled proforma (PROFORMA_CANCELLED); a date before the proforma or in the future.
  - **Cap:** the advances on an order form, including the one taken with the order form itself, can't add up to more than its total (OVER_ADVANCE, saying how much more fits).
  - **Where it goes:**
    - it settles the order form's open invoices dated on or before it, oldest first, at once;
    - the rest waits, and the order form's next invoice takes it (existing `_apply_order_advances`).
- **Reading:**
  - `GET /sales/proformas`: by order form, customer or status; search by proforma no., order no., buyer PO or customer.
  - `GET /sales/proformas/{id}`: also the order form's receipts (date, mode, account, reference, proforma, applied to invoices), received against this proforma and received on the order form in all.
- **Print** (`GET /documents/proformas/{id}/pdf`, `Proforma_PI….pdf`): the tax invoice layout, but:
  - **headed** "PROFORMA INVOICE · Not a tax invoice";
  - **labels:** Proforma no. / Proforma date / Valid until;
  - **order block:** the order form's no., date, buyer PO, agent, transport and goods-to;
  - **left out:** P.Slip, LR, bundles and e-way bill;
  - **advance:** "Advance asked" and "Received so far", and "Advance asked" under the net amount;
  - **lines and totals:** the order form's lines grouped with sizes, its other entries by name, the GST summary;
  - **bank details**, and a note that it is not a tax invoice and that money received is adjusted on the tax invoice;
  - **cancelled** ones are marked CANCELLED.
  - **Refactor:** the bank block and the billed-to / shipped-to / place of supply are now shared helpers, used by the invoice print as well.
- **UI:**
  - **Order form page:** a Proformas section lists each proforma (number, date, valid to, total, advance asked, received, cancelled) and how much has come in on the order form. It has **Create proforma** while the order form is open.
    - **The dialog:** date, valid until, advance asked with 25% / 50% / 100% shortcuts, notes. Its checks match the server. Saving opens the proforma.
  - **Proforma page** (`/sales/proformas/[id]`): the PDF preview (valid until can be hidden), the facts (customer, date, valid until, total, advance asked, received), a link to the order form, taxable/GST/round-off and a Money received table.
    - **Record advance:** date; amount (prefilled with what's still asked, capped by what fits); Mode dropdown; Account dropdown (bank accounts for non-cash modes, cash accounts for cash; default first); reference / cheque no.
    - **Cancel proforma:** a reason, with "Keep it" to back out.
  - **Proformas list** (`/sales/proformas`, in the Sales menu): search; Status dropdown (Issued / Cancelled, clearable); total, advance asked, received.

**Backend tests** (`tests/test_proforma.py`, passes):
- **Issued** at the order form's totals: every amount matches; 20 pcs; PO and order no.; the order form's own ₹100 advance counted on the order form, not on this proforma. A second one gets the next number.
- **Refused on issue:** yesterday, tomorrow, advance over the total, valid until before the date, a cancelled order form, a completed one.
- **Advance of ₹400 by NEFT into the bank:** received here 400, on the order form 500; the receipt carries the order form, the proforma and the customer, and the account name.
- **Advance refusals:** cash to a bank account, UPI to the cash account, a date before the proforma or in the future, ₹1,390.01 over what fits; without finance.create → 403.
- **Cancelled:** the reason is kept; again → ALREADY_CANCELLED; no advance on it; a blank reason → 422.
- **Invoices:**
  - the first packing list's invoice (₹945) takes the ₹500 already in, leaving ₹445;
  - a later ₹300 cash advance settles it at once (₹145 left, every receipt fully applied), and ₹1,090.01 more is refused;
  - an invoice dated after the receipt isn't settled by it.
- **List and search:** by order form, by buyer PO with status issued, by customer with status cancelled.
- **Print:**
  - copy "proforma", the bank account, number, buyer PO, advance asked and received, "Less: Trade (10%)", taxable 1,800, qty 20 in one group;
  - the HTML has "PROFORMA INVOICE", "Not a tax invoice", the note, Proforma no., Valid until and Bank details, but no e-way bill or LR;
  - the cancelled one is marked CANCELLED.
- **Isolation:** another company gets 404 for view, issue, advance, cancel and print, and lists none.
- **Mutation checks:** the test fails with each of nine parts changed in turn:
  - the cap not counting what's already in;
  - nothing applied to open invoices;
  - no account/mode check;
  - advances on a cancelled proforma;
  - no date check;
  - proformas for completed order forms;
  - the total snapshotted wrong;
  - invoices dated after the receipt settled;
  - no bank on the proforma print.
- **Rerun and passing:** the 40 tenant, RLS, onboarding, SKU, invoice, payment and credit note tests.

**Harness:** `inv-proforma.mjs` passes 36 of 36, two runs.
- **Order form page:** the Proformas section starts empty.
  - **Create proforma:** the dialog shows the total; an advance over it is blocked with a reason; 50% fills half; saving opens the proforma.
- **Proforma page:** customer, total, advance asked, nothing received, a link to the order form.
- **Print** (read back with pdftotext): PROFORMA INVOICE, not a tax invoice, number, buyer PO, goods, total, bank details, advance asked, no e-way bill or LR.
- **Record advance:**
  - the amount is prefilled with what was asked;
  - **Mode dropdown:** six choices, search, no Clear;
  - **Account dropdown** depends on the mode: UPI lists bank accounts only, cash lists cash accounts only; Escape closes only the list;
  - over the total is blocked;
  - **saved:** NEFT, the bank, the UTR, the amount and the proforma listed; the receipt carries the order form and the proforma.
- **Order form page** lists both proformas and "Received on this order form so far: ₹2,625.00 of ₹5,250.00".
- **Cancel:** off until a reason; "Keep it" backs out; cancelled shows its reason, and Record advance is gone.
- **List:** found by buyer PO; Status dropdown (two options, search, Clear); a row opens the proforma; Proformas is in the Sales menu.
- **The final invoice** takes the ₹2,625 advance. The order form, now fully sent, refuses another proforma.
- **Also:** B can't view, pay or print (404) and doesn't list it; no console errors.

**Defects found:** none in the product. The harness's first run read "Bank details" case-sensitively, but the print upper-cases its labels; the check now ignores case.

## 83. Change request: Invoice, phase 6: one Money page — Bill to Bill, Voucher, advances, cash & bank (22 Dec 2026)

**What changed:**
- **Migration `102_opening_allocations`** (only adds or relaxes):
  - **`payment_allocations` and `vendor_payment_allocations`:**
    - the bill column (invoice / GRN) may now be empty;
    - a `kind` ('bill' or 'opening') and a `discount_amount` are added;
    - checks: the kind; a bill line names its bill, an opening line names none and takes no discount; amounts not negative.
    - The amounts check is added `NOT VALID`. Old rows aren't checked, new and changed rows are (see the observation below).
  - **New columns:**
    - `vendors.payable_opening_balance`;
    - `payments.bank_account_id` and `vendor_payments.bank_account_id` (company bank/cash account, set null on delete);
    - `credit_notes.payment_id` and `debit_notes.vendor_payment_id` (a settlement discount given with that payment).
- **Receipts (Bill to Bill) and vendor payments (Voucher)** (`POST /finance/payments`, `POST /finance/vendor-payments`):
  - **Opening balance line:** a line can pay the party's opening balance. It is capped at what's left of it (OVER_OPENING), counting receipts already applied to it, and the party row is locked so two payments can't both take it.
  - **Settlement discount:** a bill line can take a discount. Paid + discount can't exceed the bill's balance (OVER_ALLOCATED, with both parts in the message).
    - On a receipt it is raised as a credit note with no GST (taxable 0, GST 0, total = discount, all of it applied to the invoice, linked to the receipt). It stays out of the GST registers and revenue.
    - On a vendor payment it is raised as a debit note on the GRN, linked to the payment.
  - **Account:** the receipt/payment can name the company's cash or bank account. Cash must go to a cash account and other modes to a bank account (WRONG_ACCOUNT); inactive accounts are refused; another company's account gets 404. The account's name is stored as before.
  - Proforma advances now store the account too.
  - **Opening balance edits:** a customer's or vendor's opening balance can't be lowered below what's already been paid on it (OPENING_BELOW_PAID). Vendors get an "Opening balance we owe" field on create and edit, and the vendor page shows it.
- **New endpoints** (finance.view to read, finance.create to apply):
  - `GET /finance/bill-to-bill/{customer}` / `GET /finance/voucher/{vendor}`: the party's open lines, with the opening balance left first, then open bills oldest first. Each line has date, due date (invoice due date, else date + credit days / payment terms), amount, credit/debit notes, paid, balance, days overdue and the vendor bill no.; also outstanding, unapplied advances and notes on account.
  - `POST /finance/payments/fifo-preview` / `POST /finance/vendor-payments/fifo-preview`: how an amount on a date settles those lines (opening first, oldest first, bills dated after it left out), and the advance left. The page uses this, so the server and the page agree.
  - `GET /finance/receivables` / `GET /finance/payables`: per party, the opening left, bills by age (not due, 1–30, 31–60, 61–90, 90+), outstanding, advances, notes on account, net and due today.
  - `GET /finance/advances?side=customer|vendor`: receipts/payments with money not yet applied, with the order form and proforma.
  - `POST /finance/payments/{id}/apply` / `POST /finance/vendor-payments/{id}/apply`: apply what's left to the party's bills (any date: an advance can settle a later bill). Refused: more than is left (OVER_APPLIED), more than a bill's balance, another party's bill, a cancelled one.
  - `GET /finance/cash-bank` and `/finance/cash-bank/transactions`: money in (receipts) and out (vendor payments) per account; those with no account under "Not assigned"; transactions newest first with the running balance, optional From/To.
  - The tenant guard checks the new `party_id`, `bill_id` and `account_id` fields.
- **Ledgers:** the customer and vendor ledgers start from the opening balance. With a From date, everything before it is one "Brought forward" line.
- **Receipt / voucher print:** an "Against opening balance" line, the settlement discount under its bill, "Received into" / "Paid from", and a Settlement discount total.
- **UI: `/finance` is now "Money"**, one page with tabs (`?tab=`): Receivables, Bill to Bill, Payables, Voucher, Advances & proforma, Credit & debit notes, Cash & bank, plus a GST Register link.
  - The old `/finance/payments`, `/vendor-payments`, `/credit-notes`, `/debit-notes` lists open their tab. Detail pages stay, and their Back goes to the tab. The menu shows Money and GST Register.
  - **Receivables / Payables:** cards (to collect / to pay, overdue, due today, advances), the ageing table with search, and **Receive** / **Pay** on each row, which opens the entry with the party chosen.
  - **Bill to Bill / Voucher entry:**
    - **Header:** party (with what's due), date, amount, Mode, Account (filtered by mode, default first, clearable), reference.
    - **Grid:** Bill No., Date, Due (with days overdue), Amount, Credit/Debit notes, Received/Paid, Balance, **To pay**, **Credit/Dis** (Discount for vendors), **Current balance**, **Remark**.
    - The server fills To pay oldest first, opening first, as the amount or date changes. Any line can be changed, and "Auto-fill oldest first" puts it back.
    - Bills dated after the payment are locked; the opening line takes no discount.
    - Totals show applied, discount (credit/debit note) and advance. Remarks are saved into the notes.
  - **Bill to Bill / Voucher lists:** the receipts and vendor payments lists, now with the Account column and "Opening balance" among what they settled.
  - **Advances & proforma:** customer / vendor switch; number, party, date, mode, order form / proforma, amount, applied, not applied; **Apply** opens a dialog that spreads it over the oldest open bills, editable.
  - **Credit & debit notes:** the existing lists and New forms, with a switch.
  - **Cash & bank:** a card per account (in, out, balance). Choosing one shows its transactions with From / To.
  - **Detail pages:** show the opening balance line and the settlement discount under its bill.

**Backend tests** (`tests/test_bill_to_bill.py`, two tests, both pass):
- **Receipts:**
  - **Grid:** a customer with ₹500 opening, invoices made out of date order (and with numbers out of date order), one dated after today, a cancelled one, another customer's. The grid is opening, then oldest first; the cancelled one is left out; outstanding 7,200; overdue days.
  - **Preview:** 2,200 → opening 500, oldest 1,000, next 700, rest 0. 7,000 → 6,500 applied, 500 advance. A back-dated receipt only sees the opening and the oldest invoice.
  - **Refused:** opening over what's left; paid + discount over the balance; another customer's invoice; an invoice after the receipt; cash to a bank account and NEFT to cash; two opening lines; an opening line naming an invoice; an unknown account (404).
  - **Part payment with a ₹50 discount:**
    - applied 2,150, advance 50, discount 50, the account kept;
    - opening and the oldest invoice settled (paid 950, status paid); the next left open at 1,300;
    - the credit note has taxable 0, GST 0, total 50, applied 50, on that invoice.
    - Then: the opening is used up, and lowering it below 500 is refused.
  - **Print:** opening line, both invoices, the discount under the oldest, "Received into", advance and discount totals.
  - **Ledger:** starts at the opening 500 and ends at 4,950; from 50 days back, "Brought forward" 1,500, the same end.
  - **Advances:**
    - ₹50 listed;
    - refused: 51, another customer's invoice;
    - 30 on the future invoice plus 20 on the open one are applied; it's gone from the list, and another 20 is refused.
  - **Ageing:** opening 0, three bills, 1–30 days 1,280, not due 3,670, outstanding and net 4,950.
  - **Cash & bank:** the bank account shows 2,200 in and one transaction with the running balance.
  - **Isolation:** another company gets 404 for the grid, preview, apply, transactions and a receipt for this customer, and doesn't list them. A user without finance → 403.
- **Vendor payments:** the mirror over GRNs.
  - The vendor is made with ₹300 opening (returned by the API); a draft GRN isn't listed.
  - **Grid:** opening, then GRNs oldest first, with the vendor bill no. and 45 days overdue.
  - **Preview and refusals:** preview 300 / 400 / 300; the same refusals.
  - **Payment with a ₹20 discount:** a debit note of 20 on the GRN; the GRN paid 380, status paid; the other left at 500; ₹20 advance.
  - **Opening balance edits:** lowering the opening below what's paid is refused; raising it to 350 works.
  - **Advance:** over-apply refused; applied.
  - **Ageing:** opening 50, one bill, 1–30 days 480, outstanding 530.
  - **Ledger:** opening 350 on the credit side; it ends at 530.
  - **Also:** cash out of the cash account; isolation.
- **Mutation checks:** the tests fail with each of ten parts changed in turn:
  - the grid ordered by number instead of date (this survived at first, because numbers ran in date order; the test now numbers the oldest invoice last);
  - no opening line;
  - no opening cap (receipts and vendor payments);
  - the discount not counted against the balance;
  - the preview including bills after the date;
  - no over-apply check;
  - the vendor discount not settling the GRN;
  - cancelled invoices in the ledger;
  - the cash & bank account filter.
- **Also rerun and passing:**
  - 67 related tests (payments, credit/debit notes, ledgers, vendors, customers, tenant, invoices, onboarding, SKU coverage, dashboard, GST, reports, returns, proforma);
  - after the last changes, 36 payment / note / tenant / proforma tests.
  - The full suite run during the work had 204 passing and 5 failing. The 5 failed because files changed mid-run and pass on their own. The tenant field coverage test needed the new fields registered.

**Harness:** `inv-money.mjs` passes 58 of 58, two runs in a row. A first run had 57; see below.
- **Menu and routes:** the menu shows Money, not the old pages; seven tabs; the four old list addresses open their tab.
- **Receivables:** cards; search narrows to the customer; the row shows opening 500 and outstanding 7,200. **Receive** opens Bill to Bill with the customer chosen, and the grid is opening first, then oldest first, with "40 days overdue".
- **Customer dropdown:** options show what's due; search; Escape keeps the form; Clear empties the grid and says to choose a customer; choose again.
- **Amount 2,200:** server auto-fill 500 / 1,000 / 700 / nothing. The bill dated after the receipt is locked; the opening line has no discount box.
- **Mode dropdown:** six choices, search, no Clear.
- **Account dropdown:** RTGS shows bank accounts only; search; Clear; after switching Mode to Cash it shows cash accounts only.
- **Edits:** a discount making a bill exceed its balance is blocked with a reason; totals show applied 2,150, Credit / Dis 50 (credit note), advance 50; the current balance of the oldest bill is zero; "Auto-fill oldest first" is offered; a remark.
- **Saved:**
  - the detail page shows the opening line, the discount note, the account and the remark, with Back to Bill to Bill;
  - the receipt prints;
  - the Bill to Bill list shows the account and "Opening balance".
- **Advances:** the ₹50 is listed. Apply fills the oldest open bill; 51 is blocked; 20 + 30 are applied and it leaves the list; the vendor switch works.
- **Payables / Voucher:** the vendor row shows 300 opening and 1,500. **Pay** opens Voucher with opening then GRNs (with "Bill VB…").
  - Cash picks the cash account by default.
  - Auto-fill 300 / 400 / 300.
  - Edited to 380 + 20 discount and saved: 980 applied, 20 discount, the cash account.
  - The detail page shows the opening line and "(debit note)".
- **Notes tab:** the settlement credit note is listed; the Debit notes switch shows the discount taken and updates the address; the New buttons are kept.
- **Cash & bank:** the bank card shows ₹2,200 in, and its transactions show the receipt with the running balance; the cash card shows the voucher out.
- **Also:**
  - the vendor page shows the opening balance;
  - the customer ledger starts with it and ends at 4,950;
  - B gets 404 for the grid and the voucher and doesn't list the customer;
  - no console errors.
- **Older harnesses rerun:**
  - `payments.mjs` 63/63, `vendor-payments.mjs` 63/63, `credit-notes.mjs` 62/62, `debit-notes.mjs` 55/55;
  - `finance-hub.mjs` 12/12, now checking the Money tabs and the GST Register link instead of the old hub cards.
  - `payments.mjs` and `credit-notes.mjs` had stopped working because orders now need a buyer PO, so they send one. The Back labels expected are now "Back to Bill to Bill" / "Back to Voucher".

**Defects found and fixed (D-327):**
- **D-327 (found by the new test):**
  - **Symptom:** the vendor ledger counted draft GRNs as money owed, so its closing balance was ₹999 too high in the test. The customer ledger likewise counted cancelled invoices, and both counted cancelled payments and notes.
  - **Root cause:** the ledger queries filtered only by party and company, never by status.
  - **Fix:** the ledgers leave out cancelled invoices, draft and cancelled GRNs, and cancelled payments and notes. A cancelled invoice is in the test.
- **Also caught while building:**
  - the tenant field coverage test flagged the new `party_id`, `bill_id` and `account_id` fields, which are now checked;
  - the harness's first run read the vendor page's "Opening balance" case-sensitively, but the page upper-cases its labels; the check now ignores case.

**Observation (not changed): legacy negative allocations.** Migration 102 first failed adding the amounts check. Two existing local rows have a negative applied amount: QA Co A receipt REC00005 at −10.00, and one vendor payment allocation. These are from old QA runs, before the schema refused them.
- No data was changed.
- The check is `NOT VALID`, so it holds for every new or changed row but leaves those rows as they are.
- On production, the same migration runs without failing whether or not such rows exist. It is worth counting them there (read-only) before deciding whether to clean them up and validate the check.

## 84. Change request: retail round off, piece discount decimals, bulk PDF (22 Dec 2026)

**Asked by the client:**
1. Does the MRP include tax? Yes. MRP is GST-inclusive, and GST is backed out of each line. The bill PDF now labels the rows "CGST (incl.)" and "SGST (incl.)", as does the retail return (credit note) PDF.
2. Round off editable up to ₹5. Example: 498.30 rounds to 498 (−0.30); changing 0.30 to 3.30 makes the total 495.
3. Bulk PDF download, with filters, wherever there are bills, challans and so on.
4. A birthday-coupon piece discount showed long decimals; two are enough.

**Built:**
- **Round off:**
  - `round_off` (−5 to +5) on the counter bill and on estimate → bill; the server refuses more than ₹5 (ROUND_OFF_TOO_BIG) or a negative total;
  - the bill screen shows a −/+ button, the amount, and "Auto";
  - a change holds only while the amount before rounding stays the same;
  - when the automatic round off is ₹0 the sign starts at "−", since a counter normally takes it off (D-344).
- **Discount decimals:** the bill PDF's discount % is rounded to 2 decimals.
- **Bulk PDF** (`/documents/bulk/{kind}`, max 100, one merged PDF or a ZIP):
  - B2B kinds: invoices, packing lists, delivery challans, order forms;
  - retail kinds: retail bills, estimates, returns, receipts, orders, packing lists;
  - filters: customer, agent (B2B only), from/to date, amount (pieces for retail packing lists), status, number contains;
  - a live count with sample numbers.
  - The button is on Invoices, Deliveries (packing lists and challans), Order Forms, Retail Bills, Retail Estimates, Retail Returns, Credit Register (receipts), Retail Orders and Retail Packing Lists.

**Tests:** `test_retail_round_off.py` passes; all 3 of its mutations are caught. Harnesses: `bulk-retail.mjs` 39/39, `bulk-retail-ui.mjs` 42/42, `bulk-retail-more.mjs` 34/34.

**Defect:**
- **D-344:**
  - **Symptom:** on an invoice that came to a whole rupee, typing 2 in Round off added ₹2 instead of taking it off.
  - **Root cause:** the sign defaulted to "+" when the automatic round off was ₹0.
  - **Fix:** it now defaults to "−", both on the counter bill and in Make invoice.

## 85. Change request: retail order flow — Order Form → Packing List → Invoice → Returns (22 Dec 2026)

**Asked by the client:** the B2B billing flow inside Retail: order form, packing list, invoice from packing lists, and returns/credit notes.

**Their choices:**
- priced at MRP incl. GST, with the retail discount limits, coupons and points;
- the counter bill stays alongside;
- cash or credit through the Credit Register, with advances on the order.

**Design (reuse first):**
- **Retail order (ROF):**
  - priced by the counter-bill engine (`RetailService._price`), so the order total equals a counter bill of the same lines;
  - edit only while open with nothing packed;
  - a customer is required;
  - due date, ship-to, transport and destination.
  - **Held stock:** open orders count as held in the SKU picker and stock checks, beside B2B orders.
- **Advance (RA):**
  - kept apart from payments, because a payment must belong to an invoice;
  - it becomes a payment on the invoice, dated when it was received;
  - it can be refunded, or cancelled if entered by mistake while unused (retail.manage);
  - cancelling the order refunds it (the refund mode is required);
  - it has its own receipt PDF.
- **Packing list (RPL):**
  - packs against the order; part packing is allowed, but never more than is left (OVER_PACKED);
  - stock leaves here, FIFO from the retail warehouse;
  - cancelling it (before it is invoiced) restocks the pieces at their cost and reopens them on the order;
  - the PDF reuses the B2B packing slip.
- **Invoice from packing lists:**
  - one customer's packed lists (MIXED_CUSTOMERS / MIXED_WAREHOUSES / NOT_BILLABLE);
  - each line is priced at the order's price, item discount and bill discount; a later MRP change does not apply;
  - coupon, points and round off (±₹5) apply here;
  - the advance pays first, then cash pays the rest, or credit takes "paid now";
  - no second stock-out: each line keeps the packing line's cost and stock transaction.
  - The result is an ordinary retail bill (RI), so the Credit Register, collections, returns, points, reports, print and bulk PDF all work on it unchanged.
- **Cancelling that invoice:** the packing lists go back to packed and the advance is released; the stock stays out, since it is still packed.
- **Returns:** the existing retail return restocks at the packing cost. The order's packed quantity is not reduced, because returned goods aren't "unpacked".
- **Dashboard (today):** open orders, value still to pack, packing lists packed but not invoiced, advances held.
- **Navigation:** Retail Orders and Retail Packing Lists, under Retail.

**Data:**
- migration 107 adds `retail_orders`, `retail_order_items`, `retail_order_advances`, `retail_packing_lists` and `retail_packing_items`;
- it adds `retail_invoice_items.packing_item_id`;
- RLS is on the three company tables, with grants on the item tables.
- Applied, downgraded and re-applied locally.

**Tests:**
- **`test_retail_order_flow.py`:** the whole flow, in one test:
  - order = counter bill; idempotent; no stock taken; advance; discount limit;
  - over-packing; FIFO cost 400 / 488; held stock; dashboard figures; locked edit;
  - cancel a packing list restocks it;
  - an MRP change before invoicing is ignored; the invoice adds no stock-out; advance applied;
  - return at the packing cost;
  - cancel the invoice; mixed customers; close short; refund on cancel; a cash rebill.
  - 16 of 16 mutations are caught.
- **`retail-orders-ui.mjs`:** 67/67, two runs in a row (QA Test Co A):
  - the order screen: customer required; advance over the total refused; the advance-mode dropdown's options, search and pick; box heights;
  - Pack: defaults to what's left; over-pack refused; box heights; stock −3;
  - Part packed: Change and Cancel are hidden; an advance needs an amount; receipt PDF; over-refund refused;
  - Make invoice: disabled until a list is ticked; order price; advance −450; round off; over ₹5 refused; paid now over the balance refused; the received-by dropdown;
  - the invoice: total 1,500, 500 paid, no second stock-out, on the Credit Register;
  - close short needs a reason;
  - bulk PDF for both new kinds (no agent filter, "Pieces", statuses);
  - the dashboard panel and the nav;
  - company B gets 404 for the order, packing list, both PDFs and adding an advance, sees nothing in its list, and its bulk count is 0.
- **Dropdowns:** the collection-mode dropdowns are a fixed list of four, so add-new, dependent and clear don't apply (a mode is always set). Customers are picked with the retail customer picker by mobile, which already offers "Register a new customer".

**Harness notes (no product change):**
- the order page draws its action buttons twice, once hidden, so the harness clicks the visible one;
- `bulk-retail-ui.mjs` had used up the stock of the first "Decide Tee" variant over earlier runs, so it now picks a variant with at least 3 in stock.

**Follow-ups (not built):**
- **E-way bill for retail invoices over ₹50,000:** retail customers have no GSTIN or structured address, and the B2B e-way bill code is built on the B2B customer and invoice. It needs its own small design.
- **Store credit:** not built, as agreed. A return larger than what's owed is refunded in cash, UPI, card or bank, as now.
- **SKU size-grid picker on the retail order screen:** optional in the plan; products are added by search or barcode, as on the counter bill.
