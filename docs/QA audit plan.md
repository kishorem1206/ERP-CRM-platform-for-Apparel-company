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

Status values: Pending, In Progress, Passed, Failed, Blocked, Not Applicable.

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
| 1 | `/login` | 3 | 0 | 3 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 2 | `/forgot-password` | 1 | 0 | 1 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 3 | `/reset-password` | 1 | 0 | 4 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 4 | `/change-password` | 1 | 0 | 3 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 5 | `/settings/security` | 7 | 0 | 3 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 6 | `/platform/login` | 2 | 0 | 3 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 7 | `/platform/companies` | 0 | 1 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 8 | `/platform/companies/new` | 2 | 0 | 4 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 9 | `/platform/companies/[id]` | 10 | 0 | 2 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 10 | `/platform/account` | 3 | 0 | 2 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |

**1. Company administration & masters**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 11 | `/admin` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 12 | `/admin/company` | 1 | 0 | 5 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 13 | `/admin/users` | 9 | 0 | 3 | 0 | 1 | 3 | Pending | Pending | Pending | Pending |
| 14 | `/admin/roles` | 5 | 0 | 2 | 0 | 1 | 1 | Pending | Pending | Pending | Pending |
| 15 | `/admin/roles/[id]` | 1 | 0 | 2 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 16 | `/admin/master-data` | 11 | 1 | 3 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |

**2. Product, partner & size masters**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 17 | `/inventory/products` | 26 | 8 | 17 | 0 | 2 | 3 | Failed | Failed | Failed | Fixed, retest passed (was 1 High, 4 Medium, 7 Low) |
| 18 | `/purchase/vendors` | 9 | 1 | 23 | 0 | 1 | 3 | Pending | Pending | Pending | Pending |
| 19 | `/purchase/vendors/[id]` | 4 | 1 | 4 | 0 | 0 | 3 | Pending | Pending | Pending | Pending |
| 20 | `/sales/customers` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 21 | `/sales/customers/new` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 22 | `/sales/customers/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 23 | `/production/size-charts` | 8 | 1 | 2 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |

**3. Styles**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 24 | `/production/styles` | 18 | 27 | 4 | 0 | 1 | 1 | Pending | Pending | Pending | Pending |
| 25 | `/production/styles/new` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 26 | `/production/styles/[id]` | 3 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 27 | `/production/styles/[id]/edit` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |

**4. Purchasing & stock**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 28 | `/purchase` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 29 | `/purchase/orders` | 10 | 3 | 6 | 2 | 2 | 3 | Pending | Pending | Pending | Pending |
| 30 | `/purchase/orders/[id]` | 7 | 0 | 2 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 31 | `/purchase/grn` | 8 | 6 | 8 | 2 | 2 | 3 | Pending | Pending | Pending | Pending |
| 32 | `/purchase/grn/[id]` | 4 | 0 | 5 | 2 | 1 | 2 | Pending | Pending | Pending | Pending |
| 33 | `/inventory` | 0 (12 links) | 0 | 0 | 0 | 0 | 0 | Failed | Failed | Passed | Fixed, retest passed (was 1 Medium, 3 Low) |
| 34 | `/inventory/lots` | 6 tabs + trim chips + pager | 1 | 1 | 0 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 4 Medium, 3 Low) |
| 35 | `/inventory/lots/[id]` | 2 | 1 | 0 | 0 | 2 | 0 | Pending | Pending | Pending | Pending |
| 36 | `/inventory/balance` | 3 | 4 | 1 | 0 | 1 | 0 | Failed | Failed | Passed | Fixed, retest passed (was 1 High, 1 Medium, 1 Low) |
| 37 | `/inventory/transactions` | 6+ (tabs), pager | 2 | 1 | 2 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 3 Medium, 4 Low) |
| 38 | `/inventory/stock-movement` | 4 tabs + 3 + submit | 7 | 3 | 1 | 0 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 4 Medium, 5 Low) |
| 39 | `/inventory/fabric-stock` | 5 tabs + 1 | 1 | 4 | 0 | 3 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 1 Medium, 5 Low) |
| 40 | `/inventory/dyeing` | 6 | 5 | 4 | 1 | 1 | 1 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 3 Medium, 3 Low) |
| 41 | `/inventory/fabric-reports` | 9 reports + 6 ranges + 2 exports | 0 | 0 | 2 | 1 | 0 | Passed | Passed | Passed | Fixed, retest passed (was 1 High, 5 Medium, 2 Low) |

**5. Production**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 42 | `/production` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 43 | `/production/fabric-production` | 10 | 5 | 9 | 0 | 2 | 0 | Pending | Pending | Pending | Pending |
| 44 | `/production/fabric-production/[id]` | 4 | 6 | 8 | 3 | 0 | 0 | Pending | Pending | Pending | Pending |
| 45 | `/production/lots` | 7 | 5 | 8 | 1 | 1 | 3 | Pending | Pending | Pending | Pending |
| 46 | `/production/lots/[id]` | 116 | 22 | 75 | 11 | 8 | 38 | Pending | Pending | Pending | Pending |
| 47 | `/production/mis` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 48 | `/production/mis/[id]` | 3 | 0 | 4 | 0 | 1 | 2 | Pending | Pending | Pending | Pending |
| 49 | `/production/outputs` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 50 | `/production/outputs/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 51 | `/production/dashboard` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |

**6. Sales (B2B)**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 52 | `/sales` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 53 | `/sales/price-lists` | 13 | 0 | 2 | 2 | 0 | 9 | Pending | Pending | Pending | Pending |
| 54 | `/sales/price-lists/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 55 | `/sales/quotations` | 7 | 3 | 6 | 2 | 2 | 3 | Pending | Pending | Pending | Pending |
| 56 | `/sales/quotations/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 57 | `/sales/orders` | 7 | 3 | 9 | 2 | 2 | 3 | Pending | Pending | Pending | Pending |
| 58 | `/sales/orders/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 59 | `/sales/deliveries` | 6 | 3 | 11 | 1 | 2 | 3 | Pending | Pending | Pending | Pending |
| 60 | `/sales/deliveries/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 61 | `/sales/invoices` | 5 | 3 | 1 | 2 | 1 | 3 | Pending | Pending | Pending | Pending |
| 62 | `/sales/invoices/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 63 | `/sales/returns` | 5 | 2 | 3 | 1 | 2 | 3 | Pending | Pending | Pending | Pending |
| 64 | `/sales/returns/[id]` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |

**7. Finance**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 65 | `/finance` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 66 | `/finance/payments` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 67 | `/finance/payments/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 68 | `/finance/vendor-payments` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 69 | `/finance/vendor-payments/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 70 | `/finance/credit-notes` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 71 | `/finance/credit-notes/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 72 | `/finance/debit-notes` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 73 | `/finance/debit-notes/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 74 | `/finance/gst` | 1 | 0 | 0 | 0 | 2 | 0 | Pending | Pending | Pending | Pending |

**8. Retail (POS)**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 75 | `/sales/retail/settings` | 1 | 1 | 6 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 76 | `/sales/retail/customers` | 1 | 2 | 2 | 0 | 1 | 1 | Pending | Pending | Pending | Pending |
| 77 | `/sales/retail/customers/[id]` | 4 | 0 | 2 | 0 | 2 | 1 | Pending | Pending | Pending | Pending |
| 78 | `/sales/retail/bill` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 79 | `/sales/retail/estimates` | 1 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 80 | `/sales/retail/estimates/create` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 81 | `/sales/retail/estimates/[id]` | 8 | 1 | 1 | 0 | 0 | 2 | Pending | Pending | Pending | Pending |
| 82 | `/sales/retail/invoices` | 3 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 83 | `/sales/retail/invoices/[id]` | 7 | 1 | 3 | 0 | 1 | 3 | Pending | Pending | Pending | Pending |
| 84 | `/sales/retail/receipts/[batch]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 85 | `/sales/retail/returns` | 0 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 86 | `/sales/retail/returns/[id]` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 87 | `/sales/retail/coupons` | 5 | 0 | 1 | 0 | 2 | 1 | Pending | Pending | Pending | Pending |
| 88 | `/sales/retail/loyalty` | 1 | 1 | 7 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 89 | `/sales/retail/credit` | 7 | 2 | 6 | 0 | 3 | 1 | Pending | Pending | Pending | Pending |
| 90 | `/sales/retail/birthdays` | 1 | 2 | 5 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 91 | `/sales/retail/reports` | 3 | 1 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 92 | `/sales/retail/dashboard` | 1 | 0 | 0 | 0 | 2 | 0 | Pending | Pending | Pending | Pending |

**9. CRM**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 93 | `/crm/settings` | 29 | 5 | 20 | 0 | 0 | 17 | Pending | Pending | Pending | Pending |
| 94 | `/crm/products` | 6 | 1 | 6 | 0 | 1 | 5 | Pending | Pending | Pending | Pending |
| 95 | `/crm/products/new` | 3 | 1 | 5 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 96 | `/crm/organizations` | 10 | 0 | 5 | 0 | 1 | 2 | Pending | Pending | Pending | Pending |
| 97 | `/crm/organizations/new` | 3 | 0 | 5 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 98 | `/crm/persons` | 14 | 2 | 6 | 0 | 1 | 2 | Pending | Pending | Pending | Pending |
| 99 | `/crm/persons/new` | 6 | 2 | 5 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 100 | `/crm/persons/[id]` | 9 | 0 | 2 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 101 | `/crm/customers` | 5 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 102 | `/crm/customers/new` | 11 | 6 | 39 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 103 | `/crm/customers/[id]` | 10 | 5 | 38 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 104 | `/crm/leads` | 31 | 7 | 5 | 0 | 1 | 1 | Pending | Pending | Pending | Pending |
| 105 | `/crm/leads/new` | 4 | 6 | 3 | 1 | 0 | 0 | Pending | Pending | Pending | Pending |
| 106 | `/crm/leads/[id]` | 48 | 7 | 16 | 6 | 0 | 12 | Pending | Pending | Pending | Pending |
| 107 | `/crm/activities` | 23 | 1 | 2 | 2 | 1 | 3 | Pending | Pending | Pending | Pending |
| 108 | `/crm/activities/new` | 4 | 1 | 2 | 2 | 0 | 0 | Pending | Pending | Pending | Pending |
| 109 | `/crm/tasks` | 3 | 2 | 0 | 0 | 1 | 1 | Pending | Pending | Pending | Pending |
| 110 | `/crm/my-work` | 4 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 111 | `/crm/quotes` | 13 | 4 | 9 | 1 | 1 | 4 | Pending | Pending | Pending | Pending |
| 112 | `/crm/quotes/[id]` | 11 | 0 | 0 | 0 | 1 | 2 | Pending | Pending | Pending | Pending |
| 113 | `/crm/email` | 8 | 0 | 5 | 0 | 0 | 2 | Pending | Pending | Pending | Pending |
| 114 | `/crm/whatsapp` | 8 | 0 | 3 | 0 | 0 | 1 | Pending | Pending | Pending | Pending |
| 115 | `/crm/whatsapp-automation` | 7 | 0 | 0 | 0 | 2 | 1 | Pending | Pending | Pending | Pending |
| 116 | `/crm/ad-spend` | 6 | 0 | 0 | 0 | 1 | 2 | Pending | Pending | Pending | Pending |
| 117 | `/crm/dashboard` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 118 | `/crm/reports` | 1 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |

**10. Reports, dashboards & assistant**

| # | Page | Buttons | Pickers | Inputs | Dates | Tables | Modals | UI Audit | Interaction | Backend | Overall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 119 | `/reports` | 0 | 0 | 1 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 120 | `/reports/purchases` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 121 | `/reports/purchasing/po-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 122 | `/reports/purchasing/grn-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 123 | `/reports/purchasing/vendor-payable-ageing` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 124 | `/reports/inventory/stock-summary` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 125 | `/reports/inventory/stock-movement` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 126 | `/reports/inventory/material-lot-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 127 | `/reports/stock-ageing` | 2 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 128 | `/reports/production` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 129 | `/reports/production/lot-costing-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 130 | `/reports/production/material-consumption` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 131 | `/reports/production/job-work-outstanding` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 132 | `/reports/sales` | 0 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 133 | `/reports/sales/order-book` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 134 | `/reports/sales/invoice-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 135 | `/reports/sales/quotation-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 136 | `/reports/sales/by-product` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 137 | `/reports/finance/receipt-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 138 | `/reports/finance/payment-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 139 | `/reports/finance/credit-note-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 140 | `/reports/finance/debit-note-register` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 141 | `/reports/gst` | 1 | 0 | 0 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |
| 142 | `/reports/crm/lead-ageing` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 143 | `/reports/crm/lead-acquisition-cost` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 144 | `/reports/crm/task-performance` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 145 | `/reports/crm/platform-analytics` | 0 | 0 | 0 | 0 | 0 | 0 | Pending | Pending | Pending | Pending |
| 146 | `/dashboard` | 1 | 0 | 0 | 0 | 0 | 1 | Pending | Pending | Pending | Pending |
| 147 | `/ai-assistant` | 3 | 0 | 1 | 0 | 1 | 0 | Pending | Pending | Pending | Pending |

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
