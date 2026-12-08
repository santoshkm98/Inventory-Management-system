# Progress

Development follows test-driven development: tests are written first, then the code. Tests are run by the owner; the commands are below.

## Commands (run from `backend`)

```
cd backend
.venv\Scripts\python tasks.py test           run all tests (each uses its own temporary database)
.venv\Scripts\python tasks.py test -k seed   run a subset, for example the seed tests
.venv\Scripts\python tasks.py lint           style and mistake checks
.venv\Scripts\python tasks.py seed --fresh   load synthetic data; prints the demo users and passwords once, in the terminal
.venv\Scripts\python tasks.py run            start the API at http://127.0.0.1:8000 (docs at /docs)
```

Optional before `run`: set a fixed signing secret so sign-ins survive a restart:
`set STORES_JWT_SECRET=<a long random value>`

## Step 1: Backend foundation

Status: first test run by the owner: 172 passed, 1 failed. The failure was a fault in the test (this FastAPI version nests included routers, so the route-walking tests found no routes). The three route tests now read the OpenAPI schema and also check that they found the real routes. Re-run pending. Changed after the first draft: times moved from UTC to IST (tests changed first, then code). If a database was seeded before this change, run `tasks.py seed --fresh`, because the old times were stored as UTC.

Done:
- Project layout: `app/routers`, `app/models`, `app/services`, `app/templates`, `tests`, `tasks.py`.
- One absolute database path (`backend/data/stores.db`, override with `STORES_DB_PATH`) shared by the app and the seed.
- All tables from SPEC section 4, including orders. Check constraints on statuses, roles, divisions and ledger signs.
- Records are never deleted. Ledger, request events and order events are never edited. Enforced in the ORM and by database triggers.
- All times are Indian Standard Time (IST, UTC+05:30), defined once in `app/timeutil.py`. Stored as IST wall-clock, returned timezone-aware with the +05:30 offset. Naive times are refused. Due dates and "today" use the IST calendar date. `/api/health` shows the server time in IST.
- Status, stock on hand, stock cover, overdue and days left are computed, never stored.
- Sign-in with hashed passwords and signed tokens. The role is read from the database on every request.
- Role table from SPEC section 1 in `app/permissions.py`, enforced by `require(action)` on routes.
- Routes: `GET /api/health`, `POST /api/auth/login`, `POST /api/auth/token`, `GET /api/auth/me`, `GET /api/users` (admin only).
- Seed with real history: 100 items, 12 products, 8 suppliers, batches that issue stock, requests that post receipts, 15 orders linked to batches and requests (7 Received: 2 Short, 2 Ready to build, 3 Waiting; 3 In progress; 2 Ready; 3 Closed; two open orders are overdue), notifications, alert state. Fully invented data. Same clock and seed give identical data.

Tests (written first) cover: configuration, passwords and tokens, the role matrix, model rules, stock status rules, sign-in and role checks, seed consistency, and project rules (no delete routes, every route needs a token, route names, folder layout, `tasks.py` commands).

Next: step 2, stock core (ledger queries, Stock list, Item detail, days of stock left).

## Step 2: Stock core

Status: tests written first, then code. Not yet run by the owner.

Routes (all need a token; the role is checked on the server):
- `GET /api/stock` : the Stock list. Filters `q` (name or code), `division`, `supplier_id`, `status`. Sort `sort` (severity, name, code, on_hand, min_level, needed, days_left) with `dir` (asc, desc). Paging `page`, `page_size` (1 to 100, default 12). Returns the rows, the total, and Out/Low/OK counts that ignore the status filter, so the tabs stay stable.
- `GET /api/stock/filters` : divisions and suppliers for the dropdowns.
- `GET /api/stock/{id}` : Item detail: on hand, status, needed, on order, short by, daily use, days of stock left, projected run-out date (IST), "Needed for" list (orders and planned batches), open requests with their purpose, 30-day level history, the ledger with a running balance, last receipt and last issue.
- `POST /api/stock/{id}/adjustments` : manual adjustment (Admin and Store Manager). A reason is required, the quantity cannot be zero, and stock can never go below zero (409, nothing recorded).

Rules built (SPEC section 3): item demand, days of stock left (issues over the last 30 days divided by 30, shown as nothing when Out or unused), request purpose. SPEC.md gained one line: stock never goes below zero.

Not in this step: editing the min level, entering opening stock, and Low/Out alerts when an adjustment changes the status (alerts are step 5).

Tests added: `test_stock_rules.py` (rules on a hand-calculated dataset), `test_stock_api.py` (list, filters, sorting, paging, detail, adjustments, and a check against the seeded demo database), plus `tests/factories.py`.

## Step 3: Requests

Status: tests written first, then code. Not yet run by the owner.

Routes (all need a token; roles are checked on the server):
- `GET /api/requests` : list, newest first. Filter `status` (requested, ordered, received, cancelled, or `open` for requested plus ordered). Paging `page`, `page_size` (1 to 100, default 10). Counts per status that ignore the filter.
- `GET /api/requests/{id}` : header with purpose, lines (item, supplier, quantity, current on hand), status history with who and when (IST), and `allowed_actions` for the signed-in user (`order`, `receive`, `cancel`).
- `POST /api/requests/preview` : product shortfall preview per item (needed, on hand, on order, to request, covered %). Needs the raise-request role.
- `POST /api/requests` : raise a request. `mode: "item"` (one item, quantity, note) or `mode: "product"` (product, quantity, note). Product mode creates lines for the shortfall only; when everything is covered or already on order it creates nothing and answers 200 with `created: false`. Quantity must be a whole number from 1 to 1,000,000.
- `POST /api/requests/{id}/order` : Requested to Ordered (Admin, Procurement).
- `POST /api/requests/{id}/receive` : Ordered to Received (Admin, Store Manager). Posts one receipt ledger entry per line, so stock rises.
- `POST /api/requests/{id}/cancel` : from Requested or Ordered (Admin, Store Manager, Procurement; Production only its own, otherwise 403). Wrong status gives 409 and changes nothing.

Request numbers continue from the highest existing (REQ-1001, REQ-1002, and so on). Every step is recorded with the user and the IST time. Requests have no edit or delete routes.

Not in this step: Low/Out and request alerts (step 5), and "Request shortfall" from an order (step 4).

Tests added: `test_request_rules.py` (rules on the hand-calculated dataset) and `test_requests_api.py` (access, list, detail, preview, raising, each transition and role, the full loop from request to stock, and the seeded demo database).

## Step 4: Orders and batches

Status: tests written first, then code. Not yet run by the owner. Step 3 tests were passed.

Routes (all need a token; roles are checked on the server):
- `GET /api/orders` : list, newest first. Filter `status` (received, in_progress, ready, closed). Paging. Counts per status that ignore the filter. Each row has due date, days to due, overdue (open orders past their IST due date), stock cover for Received orders (`ready`, `waiting` or `short`, with a count) and the batch number.
- `GET /api/orders/{id}` : lines per item (per unit, needed, on hand, on order, to request, covered %), status history with who and when (IST), linked batch, linked requests and `allowed_actions` (`request_shortfall`, `create_batch`, `close`).
- `POST /api/orders/{id}/shortfall` : one product request for what the order is short of, linked to the order (Admin, Store Manager, Production). When nothing is short it creates nothing and answers 200 with `created: false`.
- `POST /api/orders/{id}/batch` : a Planned batch for the order, only when it is Received and every item is on hand; the order becomes In progress (Admin, Production).
- `POST /api/orders/{id}/close` : Ready to Closed (Admin, Store Manager).
- `GET /api/batches` : list, newest first. Filter `status` (planned, in_production, completed). Paging. Counts. Each row names its order, if any.
- `GET /api/batches/{id}` : items with quantity, on hand and short by; for a Planned batch, the items that block it; dates; linked order; `allowed_actions` (`start`, `complete`).
- `POST /api/batches` : a Planned batch for a product and quantity (Admin, Production). Numbers continue from the highest, starting at B-2401. No stock moves.
- `POST /api/batches/{id}/start` : Planned to In production. Issues every item from stock, one ledger entry each. If any item is short it answers 409 with the list of items and by how much, and changes nothing. Exactly enough stock is allowed.
- `POST /api/batches/{id}/complete` : In production to Completed. If the batch was made for an order, that order becomes Ready.

Wrong status gives 409, an unknown id gives 404, and orders and batches have no edit or delete routes. Stock cover is computed each time and never stored.

Tests added: `test_batch_rules.py`, `test_order_rules.py` (rules on the hand-calculated dataset, plus ORD-5, ORD-6 and ORD-7 so every cover case exists), `test_batches_api.py`, `test_orders_api.py` (access, lists, details, each action and role, the full loop from a Received order to Closed, and the seeded demo database). `tests/factories.py` now writes order events and batch items.

Not in this step: alerts when a batch consumes stock or an order changes (step 5).

## Step 5: Dashboard, alerts, notifications

Status: tests written first, then code. Not yet run by the owner. Step 4 tests were passed.

Routes (all need a token):
- `GET /api/dashboard` : the card counts (Low items, Out items, open requests, batches in production); "Needs attention" (Out first, then Low by days left; top 8 plus the total) with each item's reason (the orders and batches that need it, or "Keeps minimum stock"); the next 5 open orders by due date with stock cover; open requests by status; stock health per division; the last 10 ledger entries and request steps.
- `GET /api/notifications` : your own only, newest first. `unread=true` filter, paging (default 20), unread count.
- `POST /api/notifications/{id}/read` and `POST /api/notifications/read-all` : mark read. Someone else's notification answers 404.

Alert rules (SPEC section 3):
- An item crossing into Low or Out alerts Store Manager and Procurement once. Low to Out alerts again. Out to Low is silent. Returning to OK re-arms it. An item with no recorded state counts as OK.
- A new request alerts Procurement and Store Manager (including the person who raised it, as the SPEC lists the roles). A received request alerts its requester.
- Checked after every stock change: adjustments, batch start and request receipt.
- Each alert is an in-app notification and an email. The email goes to the console log in development (`stores.mail`), or through SMTP when `STORES_SMTP_HOST` is set (also `STORES_SMTP_PORT`, `STORES_SMTP_FROM`, `STORES_SMTP_USER`, `STORES_SMTP_PASSWORD`). Emails are sent only after the action is saved, and a mail failure never stops the action.

Tests added: `test_alert_rules.py`, `test_mailer.py`, `test_alerts_api.py`, `test_notifications_api.py`, `test_dashboard_api.py`. `tests/factories.py` now records each item's alert state in the known dataset.

Not in this step: the Low/Out alert when the minimum level is edited (step 5b).

## Step 5b: Opening stock and min level

Status: SPEC.md extended first (opening stock rules, min level rules, the `item_min_level_changes` table, min level history on Item detail). Then tests, then code. Not yet run by the owner. Step 5 tests were passed.

Routes (roles checked on the server):
- `POST /api/stock/{id}/opening` : opening stock, once per item, quantity 1 to 1,000,000 (Admin, Store Manager). An item that already has any ledger entry answers 409 and records nothing.
- `PATCH /api/stock/{id}/min-level` : `min_level` (whole number 0 to 1,000,000) and a required `reason` (Admin, Store Manager). The same level answers 409. Each change is saved with old value, new value, reason, user and IST time in the new append-only table `item_min_level_changes`.
- `GET /api/stock/{id}` now also returns `min_level_history`, newest first.
- Both actions re-check the item against the alert rules: a raised min level or a small opening quantity can fire Low/Out; a lowered min level can return the item to OK and re-arm it.

Seed: nine items now carry a short min level history that ends at their current level, so statuses are unchanged. Run `tasks.py seed --fresh` to get it.

Tests added: `test_setup_rules.py`, `test_setup_api.py`, plus checks in `test_models.py` (new table exists, is append-only, a change must change the level) and `test_seed.py` (history ends at the current level).

## Step 6: Frontend

Status: built from the approved v4 design and DESIGN.md, written test-first for the logic. Checked by me in the browser on a demo database at phone, tablet and desktop widths (no sideways scroll on any screen at 375, 768, 1024 and 1920) and in the dark theme. Not yet run by the owner.

Run (two terminals):

```
cd backend
.venv\Scripts\python tasks.py seed --fresh --demo     demo data; every demo user gets the password stores-demo-2026
.venv\Scripts\python tasks.py run

cd frontend
npm install
npm run dev                                           http://localhost:5173
npm test                                              frontend unit tests
```

- React and Vite. The dev server forwards `/api` to the backend, so there is no CORS setup.
- Login page: the five demo roles as cards. Clicking one fills the email and the password (from `frontend/.env.development`, which a production build does not read). Without that setting it fills the email only. Without `--demo` the seed passwords are random, so use `seed --fresh --demo` for this page.
- Screens: Dashboard, Stock, Item detail (chart, needed for, ledger, min level history), Requests, Request detail, New request (product and item mode), Orders received, Order detail, Batches, Batch detail. Search palette (Ctrl or Cmd K, or `/`), notifications bell, light and dark theme, collapsible menu, phone drawer.
- Buttons follow the role (the server still checks every action): New request, Adjust, Min level, Opening stock, order and receive, batch start and complete, order shortfall, create batch and close.
- All times are shown in India time.

Backend additions made for the screens (tests written first): `tasks.py seed --demo`, `GET /api/products`, `GET /api/dashboard/attention` (Out or Low filter, paged, with units on order), `order_id` on a request's purpose, `reference_type` and `reference_id` on dashboard activity, `ref_id` on an item's "Needed for" rows. New tests: `test_demo_seed.py`, `test_products_api.py`, and additions in `test_dashboard_api.py`, `test_requests_api.py`, `test_orders_api.py` and `test_stock_api.py`.

Frontend tests: `format.test.js`, `status.test.js`, `api.test.js`, `chart.test.js`, `Login.test.jsx`, `ui.test.jsx` (55 tests; I ran these and they pass).

Not built, by design: order entry (orders are seeded), the KPI "vs last week" change (not in the API).

## Step 7: Client divisions, forecast, common parts, Excel data

Status: SPEC.md updated first and approved, then tests, then code. Backend tests not yet run by the owner. I checked the screens in the browser against a database built from the real Excel files (kept outside the project), at phone, tablet and desktop widths. Frontend unit tests: 63, all passing (I ran these).

Changes:
- **Four divisions everywhere:** AF9 Accessories Assembly, Kit Assembly, RHD / RHE Assembly, Plastic Parts (dashboard, Stock master, filters, data).
- **Types:** Finished goods, Sub-assembly, Raw material, Consumable, as a filter and column on Stock master. When loading from Excel the type follows a rule (see SPEC).
- **Stock master** (was Stock): filters for division, type, vendor, status and search; new Type, Vendor and Cover columns; item page shows type, Import or Local, cover and the plastic details (customer, raw material, cavity, cycle, machine, shot and runner weight).
- **Dashboard:** five cards in one row (Out, Low, In stock with how many cover 3 months or more, Open requests, In production); a prominent Divisions section (part count, Out/Low/OK, coverage %, three biggest shortages); the duplicate Requests panel is gone.
- **Procurement requests** is the new name of Requests. **Orders received** is unchanged.
- **Forecast** page (new): parts by month (six months), in stock, cover, what to procure, status.
- **Common parts** page (new): parts used by two or more divisions, with the requirement per division, total, in stock, balance and status; filter by division pair.
- **Forecast and cover rules** are in SPEC section 3. Cover is computed, never stored.
- **Excel loading:** `tasks.py seed --fresh --from-excel <folder>` reads your three workbooks from a folder you choose. Real names go only into the local database, never into code, tests or docs. Tests use small invented workbooks.

Run (put the three Excel files in one folder outside the project):

```
cd backend
.venv\Scripts\python -m pip install openpyxl
.venv\Scripts\python tasks.py seed --fresh --demo --from-excel C:\path	oolder
.venv\Scripts\python tasks.py run
```

Without `--from-excel`, `tasks.py seed --fresh --demo` builds an invented catalogue shaped like yours (`app/demo_catalogue.py`): the same four divisions, about 390 parts, 30 assemblies sharing parts across divisions, moulded plastic parts with customers and resins, vendors including In-House, six months of forecast. No Excel is needed and every name is invented. This is the default. (`seed.seed()` is the small fixed dataset the older tests use.) Tests for it: `test_demo_catalogue.py`.

What comes from the files and what is invented: parts, descriptions, vendors, customers, bills of materials, plastic details and the forecast numbers the files contain are real. Stock, movements, requests, orders, batches, users, the forecast for months or assemblies the files lack, and the minimum levels are invented. Out and Low shares per division follow the reference dashboard.

Known limits: a quantity per unit in the files that is not a whole number (for example 0.1) is rounded to a whole number, at least 1. The reference "Check" status (in-house stock unconfirmed) is not a status here. Common parts found in the files: about 60. The Procurement List and Raw Material Calculator pages are not built.

New tests: `test_forecast_rules.py`, `test_forecast_api.py`, `test_importer.py` (with `xl_factory.py`), plus additions in `test_models.py`, `test_stock_api.py`, `test_dashboard_api.py`, `test_seed.py`, `test_requests_api.py`, `test_orders_api.py`, `test_standards.py`. New frontend tests are in `lib/format.test.js`, `lib/status.test.js` and `lib/api.test.js`.

## Visuals (design references)
- Dashboard: coverage gauge in each division card, change since last week on the Out and Low cards (no tick bars: the Divisions bars already show it), Stock movement list (last 8 weeks, numbers always visible) beside Recent activity.
- Forecast: requirement heatmap with lowest, average and highest month; click a division row to filter.
- Stock master: "Most used" view ranked by units issued in 30 days with division tabs.
- The flow ribbon reference was left out: decoration only.
- New backend: `app/services/movement.py`, `app/services/most_used.py`, `stock.status_counts_at`, `forecast_views.summary`; tests in `test_visuals_api.py`. New frontend: `components/Visuals.jsx`, `components/MostUsed.jsx`, `lib/visuals.js` (+ test).
- Checked in the browser at 1440 and 375 (no horizontal scroll). Frontend tests (72) and build pass. Backend tests for this step are for you to run.

Run: `cd backend` then `.venv\Scripts\python tasks.py test`. No re-seed needed.

## AI Phase 1: Ask Stores (backend)
- New package `backend/app/ai/`: `settings.py` (env and .env), `provider.py` (Groq, Cohere, Anthropic adapters over plain HTTP, one interface), `tools.py` (six read-only tools over existing services), `agent.py` (loop with step, tool-call and time limits, number check), route `POST /api/assistant`, schema `schemas/assistant.py`.
- No new dependencies. `.env` is in `backend/.gitignore`; `backend/.env.example` lists names only; `.claude/settings.json` denies reading `.env` files.
- Tests (written first, not yet run): `test_ai_settings.py`, `test_ai_provider.py`, `test_ai_tools.py`, `test_ai_agent.py`, `test_assistant_api.py`; `conftest.py` keeps real keys and the real .env out of every test; `test_standards.py` allows the `assistant` route.
- Providers were checked against recorded request and reply shapes only; no live Groq, Cohere or Anthropic call has been made yet.
- Not built yet: the floating chat panel (design to approve first). Phases 2 (Stock forecast) and 3 (Order shortfall agent) are next, after the open decisions in the audit.

Run: `cd backend` then `.venv\Scripts\python tasks.py test`.

## AI features, built together
- **Ask Stores:** floating chat (`components/AskPanel.jsx`, `lib/markdown.js`) over `POST /api/assistant`; eight read-only tools including stock forecast and proposals.
- **Stock forecast** (`services/stock_forecast.py`, `services/consumption.py`, `routers/stock_forecast.py`, `pages/StockForecast.jsx`): monthly projection from stock, open requests and order demand; moving average, weighted average and exponential smoothing with MAE and MAPE for usage history (shown only when history is long enough).
- **Order shortfall agent** (`services/order_shortfall.py`, `routers/proposals.py`, `pages/Approvals.jsx`): proposals, approve or reject, audit history; tables `proposals`, `proposal_lines`, `proposal_events`.
- **Requirement from orders:** `forecast.load` builds the monthly requirement from open orders and planned batches by default (`STORES_REQUIREMENT_SOURCE`); the Excel plan is ignored unless set to `forecast`. The existing tests are pinned to `forecast` in `conftest.py`.
- **Demo data:** `seed --demo` adds 60 Received orders due over six months, then runs the agent once so Approvals has proposals. Re-seed to get them (`tasks.py seed --fresh --demo`), or press Check orders on Approvals.
- New tests (written first, not yet run): `test_consumption.py`, `test_stock_forecast.py`, `test_order_shortfall.py`; `test_demo_catalogue.py` now expects 75 orders. Frontend: 81 tests and the build pass; browser-checked at desktop and 375px with a scripted model.
- Not done: no live Groq, Cohere or Anthropic call yet; multi-level BOM (none exists); production orders as a trigger (only Received customer orders); lead times and delivery dates (not recorded, so a 14 day assumption); the old Forecast page is still at `/forecast` but is out of the menu.

Run: `cd backend` then `.venv\Scripts\python tasks.py test`.

## AI fixes after first test
- Chat 422: a long earlier answer (a table over 2000 characters) was sent back as a message and refused. Answers up to 12000 characters are accepted, and earlier answers are sent to the model shortened to 1500.
- Chat answers now list the pages (with filters) they came from; the tool set grew to 12 (batches, orders, requests of any status, dashboard, most used, common parts added; the Excel-plan forecast tool removed). Placeholder is "Ask anything", loader "Thinking". Tables are limited to four columns.
- Stock forecast: opening a part shows each month with the orders, batches and requests behind the figures.
- New tests: tools, sources, long history, breakdown (in `test_ai_tools.py`, `test_ai_agent.py`, `test_assistant_api.py`, `test_stock_forecast.py`).

## BOM, scrap and supplier performance
- **BOM:** `services/bom.py` (tree, where-used, explode with sub-assembly stock netted first, add/change/remove with a change log), tables `item_components` and `bom_changes`, `active` on `product_items`, routes `/api/bom/...`, page "Bill of materials", "Bill of materials" panel on the part page. Every calculation that read `product_items` now reads active rows only. Permission `edit_bom`.
- **Ordering details:** promised date (per request, optionally per line) and unit price when marking Ordered; price history table `item_prices` (from ordering and recorded quotes); `POST/GET /api/stock/{id}/prices` (permission `record_price`).
- **Scrap:** table `batch_scrap`, `POST /api/batches/{id}/scrap`, scrap in the complete-batch dialog and a "Record scrap" button, scrap shown on the batch.
- **Supplier performance:** `services/supplier_performance.py`, `/api/suppliers`, page with expandable detail, chat tools `get_supplier_performance` and `get_bom`.
- **Older databases:** `db.init_db` adds the new columns (`NEW_COLUMNS`); new tables are created. Existing data keeps working, but there are no promised dates, prices or scrap in it until entered, and no sub-assembly parts until added. A re-seed (`tasks.py seed --fresh --demo`) fills in invented data: sub-assembly parts, promised dates (some late), price history (one vendor's prices rise), scrap (one vendor with high rejects).
- New tests (written first, not yet run by you): `test_bom.py`, `test_bom_api.py`, `test_data_capture.py`, `test_supplier_performance.py`, additions to `test_ai_tools.py`, `test_permissions.py`, `test_standards.py`. Frontend: 81 tests and the build pass; checked in the browser (BOM tree and edit, Build, order dialog, scrap, supplier page).
- Not done: the shortfall agent does not yet turn a short in-house sub-assembly into requests for its parts (step 4 of the plan); dead stock and buy-ahead were left out on purpose.

Run: `cd backend` then `.venv\\Scripts\\python tasks.py test`.

## One approval flow and quotation email
- **Flow:** Raised (manual request or Ask Stores proposal) -> Admin approves or rejects (Approvals, admin only) -> Admin copies the quotation email to each supplier and sends it by hand -> Procurement marks Ordered (promised date, prices) -> Store manager marks Received.
- **Gate:** column `requests.approval` (pending / approved / rejected) plus table `request_approvals` (who, when, note). Rejected requests are cancelled. Pending requests still count as on order. Proposals approved by an admin create requests that are already approved. Env `STORES_REQUIRE_APPROVAL` (default on), `STORES_COMPANY_NAME` (signature in the email).
- **Quotation email:** `services/quotation.py`, `GET /api/requests/{id}/quotation` (admin, approved requests only): fixed template, one draft per supplier, exact quantities, Copy subject / Copy email. No AI.
- **Roles:** new actions `approve_request`, `draft_quotation` (admin), `view_suppliers` (admin, store manager, procurement, production; not viewer). Menu entries and routes are hidden or guarded by role; the server refuses the data too.
- **Screens:** Approvals lists manual requests first, then proposals; sidebar now scrolls.
- Tests written, not yet run by you: `test_request_approval.py`, updates to `test_order_shortfall.py`, `test_ai_tools.py`, `test_supplier_performance.py`, `test_permissions.py`.

## Phase 1 of the demo-ready pass
- **Realistic data:** the Out and Low shares are now a few percent (demo: 392 parts, 8 Out, 26 Low), not hundreds. Parts that ran out also carry a short history. Re-seed to see it: `tasks.py seed --fresh --demo`.
- **Dashboard period:** one control (Week, Month, 3 months, 6 months) on `GET /api/dashboard?period=`. It sets the "vs" comparison on Out and Low, which orders count as due (overdue or due inside the period), the activity window and the Stock movement card (its own range menu is gone). The comparison is hidden when the ledger does not reach back that far (the demo has about 30 days of history, so 3 and 6 months show none). `last_week` is now `previous` (can be null).
- **Menu:** Bill of materials is hidden from the menu and the search; the page and its links remain.
- **Supplier performance:** each row has a chevron that turns when opened.
- Tests changed or added (not run by you yet): `test_dashboard_api.py` (period, unknown period), `test_visuals_api.py` (`previous`).

## Purchasing flow (SPEC section 6), built
- **Flow:** requisition -> RFQ -> quotes -> comparison and award -> Purchase Manager approval (always, any value) -> PO per vendor -> receiving with accepted and rejected quantities (partial receipts, close short). Stage is computed from records. Nothing is automatic and the buyer cannot approve their own award.
- **Roles:** new Purchase Manager (Morgan Ellis in the seed). Admin sees everything and acts on no purchasing step. Procurement buys, Store Manager receives. New actions `manage_rfq`, `approve_award`, `receive_goods`, `view_prices`, `use_agents`, `view_agent_runs`; `raise_request`, `request_order_shortfall` now include procurement and exclude admin; `mark_ordered`, `mark_received`, `cancel_request`, `record_price`, `draft_quotation` no longer include admin; `approve_request` (older gate) is Purchase Manager.
- **Backend:** tables `item_suppliers`, `rfqs`, `quotes`, `quote_lines`, `awards`, `award_lines`, `award_decisions`, `purchase_orders`, `po_lines`, `goods_receipts`, `po_closures` (append-only); `services/purchasing.py`, `purchasing_views.py`; routes under `/api/purchasing`. On order is now net of goods already received. The older Mark Ordered and Mark Received refuse a requisition that has RFQs or POs.
- **Screens:** Purchasing (list and requisition workspace), Approvals (awards, Purchase Manager), Suggested requisitions (the order check, no longer called AI), Receiving. The old Requests pages remain and point to Purchasing.
- **Seed:** approved vendors, RFQs, quotes, awards, approvals, POs and receipts behind the existing requests; open requests are spread over the stages. Re-seed needed (new role, new tables): `tasks.py seed --fresh --demo`.
- Tests written (not run by you yet): `test_purchasing.py`; edits to test_permissions, test_requests_api, test_request_rules, test_request_approval, test_data_capture, test_orders_api, test_order_rules, test_order_shortfall, test_ai_tools, test_auth_api, test_demo_seed, test_seed, test_models, test_standards, factories and conftest. Frontend: 81 tests and the build pass; flow checked in the browser as Procurement, Purchase Manager and Store Manager.
- Not built yet: the agents (quote reader, Coordinator, Negotiator, delivery risk, briefing), the dashboard Open requests card still counts old request statuses, and the demo has about 7 open requisitions (SPEC asks for more).

## Purchasing agents
- **Principle kept:** figures, vendor choice, dates, flags, benchmarks and risks are plain code (`services/agent_facts.py`). The model only reads pasted vendor text and writes wording (`ai/purchasing_agents.py`); every figure it returns is checked against the pasted text or the facts, and anything unsupported is dropped or flagged. Nothing is saved, awarded, ordered or sent by an agent. Every run is logged in the append-only `agent_runs` table.
- **Quote reader:** paste a vendor reply in Record quote, "Read with assistant" fills price, quantity, lead time (weeks become days), MOQ, terms and validity only where the text shows them; problems and unmatched parts are listed; the buyer checks and saves (stored as source "read" with the raw text).
- **Coordinator:** "Who to ask" (vendors, lead times, reply-by date; flagged vendors skipped unless the only source; tight need-by flagged) with one click to add the RFQs; "Needs follow-up" on Purchasing (vendors past their reply-by date, requisitions close to their need-by date); "Remind" drafts a reminder.
- **Negotiator:** "Negotiation advice" on the comparison: recommended vendor per part (in time, covers quantity, not flagged, lowest), counter-offer target never below 85% of the quote with its evidence (last price paid, other quotes), and drafted replies to the vendors worth asking. Without a model the figures still show.
- **Delivery risk:** rule-based list (overdue, or promised after the part runs out) on Receiving, with "Chase" to draft the email.
- **Ask Stores:** new tools `get_requisitions`, `get_price_history`, `get_delivery_risks` (roles that see prices); the suggestions tool now points to Suggested requisitions.
- **Roles:** `use_agents` is Purchase Manager and Procurement; `view_agent_runs` adds admin. Admin cannot run an agent.
- Tests written (not run by you yet): `test_purchasing_agents.py`, additions to `test_ai_tools.py`. Frontend 81 tests and the build pass; quote reader, who to ask, advice, follow-ups and activity checked in the browser with a fake model (no real provider was called).
- **Tried on a real provider (Cohere, test mode, synthetic data only):** the quote reader read plain, weeks-based, decline and vague replies correctly. A reply that told the assistant to set the price to 0.01 was first obeyed and passed the "figure is in the text" check, so I hardened the prompt, flag any text that gives the assistant orders, and flag a price far from the last price paid. The negotiator's counter-offer email and the reminder used only the facts. The first chase email misread an overdue line, so the situation is now a sentence worked out in code. Groq and Anthropic were not tried. Parts made in-house are no longer offered in "Who to ask".
- Not built: the daily briefing (optional).

## Six months of stock history (demo)
- The demo seed now carries about six months of weekly issues and top-ups per part (`seed._add_history`), ending at the balance the rest of the seed expects. Out and Low at 3 months back (about 5 and 39) and 6 months back (about 10 and 62) now differ from today (8 and 25), so every dashboard period shows a comparison, the Stock movement card has six months of weeks, and the forecast has a history. The history rows carry a reason but no request or batch. Compact test seed is unchanged.
- `WALKTHROUGH.md` is the step-by-step script by role. `test_demo_catalogue.py` shortage-share test updated for the realistic shares.

## Dashboard looks ahead, supplier details button
- **Period is forward-looking:** This week, 14, 30 or 60 days (`GET /api/dashboard?period=7|14|30|60`, the same on `/api/dashboard/attention`). Out and Low are what each part will be at the end of the period: on hand plus on order, less this month's requirement spread over those days, against its minimum level. Each card also shows the count now. Needs attention, division bars, coverage and biggest shortages follow the period, and orders due are those due within it (overdue still show). Recent activity is history and does not change. Stock movement shows the same number of days just gone. With no period the API returns things as they are now. `previous` and the 3 and 6 month choices are gone.
- **Supplier performance:** each row ends with a "View details" button (turns to "Hide details"); the chevron next to the name is removed.
- **Demo data:** history keeps its six months but now lands on today's balance by shifting its start instead of one large top-up, so received and issued stay in proportion. Fewer parts are seeded with only 1 to 3 months of cover.
- Tests changed (not run by you): `test_dashboard_api.py` (period tests, attention, unknown period), `test_visuals_api.py` (previous tests removed), `test_demo_catalogue.py`.

## Dashboard: one clear period, Incoming deliveries
- **One period for the page, said everywhere:** a "Looking ahead" bar stays under the header while scrolling, and every period-driven section names its horizon in its title (Divisions, Needs attention, Orders due, Incoming deliveries: "next 14 days"). Open requests and In production are "now" figures and carry no horizon.
- **Stock movement is replaced by Incoming deliveries:** purchase orders still to arrive that are promised inside the period or already overdue, with Due, Overdue and "Will run out first" counts and the next five (links to the requisition). `GET /api/dashboard` returns `deliveries`. The old movement endpoint and its tests remain but the dashboard no longer uses them.
- Tests added (not run by you): `test_incoming_deliveries_follow_the_period` in `test_dashboard_api.py`.

## Revamp stage 1: shortfalls and need check (SPEC 7)
- **Shortfalls page** (replaces Suggested requisitions in the menu): this month, 2 or 3 months. For each part: orders and planned batches that need it (what stock and on order cover, what is short), short for orders, minimum stock top-up, quantity to buy (raised to the vendor minimum), short date, order-by date and urgency (Line stop, Urgent, Normal). Parts made in-house are shown but not bought. Pick parts and raise one requisition; the reasons are kept with it. Plain code, no AI, no forecast mixed in.
- **Need check:** a new first stage. Procurement verifies or sends back (reason required); nobody checks their own requisition, so a Procurement one goes to the Purchase Manager. No vendor can be asked before it. The requisition shows "Why this is needed" and a "Next step" line. Setting `STORES_REQUIRE_NEED_CHECK` (default on).
- **Urgency:** set from the dates when raised, changeable by a person with a reason; urgent requisitions come first in Purchasing. It never skips a check.
- New tables `request_reasons`, `request_snapshots`, `need_checks`, `request_priorities` (append-only); new permission `verify_need`. Re-seed needed.
- Tests: `test_shortfall.py` new; `conftest.py` and `test_permissions.py` updated. Not run by you yet. Frontend 81 tests and build pass; shortfalls, raise and need check checked in the browser.
- **Not built yet (SPEC 7.7):** forecasting with two years of history and recurring customer demand, quotation upload with target price and negotiation rounds, dispatch, My work and the new menu.

## Revamp stage 2: demand forecast (SPEC 7.3)
- **Demand forecast page** (Planning): next 3 or 6 months. **Expected orders:** customers who ordered a product in the same month in each of the last two years and do not buy it all year, with the quantities of earlier years and whether an order has arrived. **Products:** forecast per month, the method used, how far off it was in testing, and history by year. **Parts to buy ahead:** the extra to buy beyond what confirmed orders and the minimum already need; a person can raise a requisition from it, marked as forecast (it then goes through the need check).
- **How:** `services/demand_forecast.py`, plain statistics with no new library and no language model. Four methods are tried on past months and the closest is used. Yearly patterns need 24 months. Parts follow from products through the bill of materials.
- **Data:** new append-only table `sales_history`; the demo has 36 invented months with seasonal buyers (Harbor Electric in December and January, Kestrel Switchgear in March, Ridgeway Automation in September and October). The demo history is clean, so reliability shows "Good" everywhere; real data will be noisier.
- **Real use:** past orders must be loaded into `sales_history`; there is no import screen yet.
- Tests: `test_demand_forecast.py` new; `test_standards.py` updated. Not run by you yet. Frontend 81 tests and build pass; checked in the browser. Ask Stores has no demand forecast tool yet.

## Revamp stage 3: quotation files, target price, negotiation rounds (SPEC 7.4)
- **Quotation files:** in Record quote, upload `.eml` or `.txt` (and `.pdf` once the optional `pypdf` library is installed; scanned pictures are not read). The text appears in the box, "Read with assistant" fills the form, and the text is kept with the saved quote. The file itself is not stored. I did not install `pypdf`: the Snyk package check was refused (Forbidden), so it is not vetted.
- **Sending:** each email can be opened in your mail program or copied, then "Mark as sent". The app sends nothing to vendors.
- **Negotiation panel** (replaces the one-off advice dialog): per vendor the quote, target price (lowest of last paid and other quotes) with evidence, above/in line/below, the suggested ask, each round with what was asked and replied, and the next move (counter, accept, stop and decide, waiting). Counter letters are written by the model from our own facts only; a standard letter is used if there is no model, it uses other figures, or it names another vendor. Rounds are append-only.
- **Real provider (Cohere, synthetic data):** an uploaded email was read correctly and two counter rounds were written. Round 2 first leaked an internal line ID into the letter; the ID is no longer given to the model.
- New tables `rfq_dispatches`, `negotiation_rounds`, `negotiation_sent` (re-seed needed). The older `/negotiate` endpoint remains but no screen uses it.
- Tests: `test_negotiation.py` new; not run by you yet. Frontend 81 tests and build pass.

## Revamp stage 4: dispatch (SPEC 7.5)
- A completed batch makes its order **Ready to dispatch**. The Store Manager records quantity, date, transporter, docket number and note. It can go in several lots; the order closes when all of it has gone, or when the person says no more will be sent and gives the reason. Late dispatches are marked. No finished-goods stock, invoice or payment.
- "Mark closed" is replaced by Dispatch (setting `STORES_REQUIRE_DISPATCH`, default on). New permission `dispatch_order` (Store Manager only; Admin oversees). New append-only table `dispatches`; demo closed orders have one. The order page's "Check availability" is now "See shortfalls".
- Tests: `test_dispatch.py` new; `conftest.py` and `test_permissions.py` updated. Not run by you yet. Frontend 81 tests and build pass; two-lot dispatch checked in the browser.
- Ask Stores does not answer dispatch questions yet.

## Revamp stage 5: My work and the new menu (SPEC 7.6)
- **My work** (new home after sign-in): only what waits for you, urgent first, one button each; a second list for what waits on vendors or is due later. Admin sees counts of what waits for each role and has no tasks. Production sees buildable orders due within 14 days; later ones are one line.
- **Next step** on every requisition names the people and the days waiting; orders show their next step too.
- **Menu:** My work, Dashboard; Orders and dispatch, Buying, Production; the Stock pages; Supplier performance. **Buying** has four tabs: Shortfalls, Requisitions, Approvals, Receiving. The old menu count badges are replaced by one on My work. Procurement requests and Suggested requisitions are still reachable by address but not in the menu.
- **Login cards** now match the roles and include the Purchase Manager (Login test updated).
- `services/my_work.py`, `GET /api/my-work`. `test_my_work.py` new and `test_standards.py` updated; not run by you yet. Frontend tests and build pass; checked in the browser.
- `WALKTHROUGH.md` rewritten from Part 4 for the final flow.

## Finishing the remaining items
Decided by the user: monthly budget per division; no invoices or payment; proof of delivery and finished-goods stock; install `pypdf`.
- **Budgets** (Buying, Budgets): set by the Purchase Manager; shown on each award in Approvals and on the requisition; over budget needs a written reason. The demo has budgets for this month and next, with one division set so the waiting award goes over. Table `division_budgets`.
- **Proof of delivery:** "Confirm delivery" on each dispatched lot; orders show Delivered or Delivered late; My work asks for a confirmation 3 days after a lot leaves. Table `delivery_confirmations`.
- **Finished goods** page: made, dispatched, in stock, waiting for a ready order, not tied to an order.
- **Load past orders** on Demand forecast (CSV, all or nothing, template download).
- **PDF quotations:** `pypdf` 7.1.1 installed (BSD licence) and listed in `requirements.txt`; read a real test PDF. The Snyk package check had been refused, so it is not vetted by Snyk.
- **Ask Stores:** tools `get_demand_forecast`, `get_dispatches`, `get_budgets`.
- **Fixes:** supplier performance counts goods rejected at receiving; the dashboard card is "Open requisitions" and opens Buying; closed orders no longer say "Delivered" unless delivery is confirmed; in the demo, parts being bought come from outside vendors, not "In-House".
- Tests: `test_budgets_delivery.py` new; `test_ai_tools.py` and `test_permissions.py` updated. Frontend 82 tests and build pass; budgets, dispatch with delivery, finished goods, import and the dashboard card checked in the browser. The new chat tools were checked as functions, not through a real model. Backend tests not run by you.

## Menu, To do and test scenarios (26 Nov 2026)
Asked for by the user after looking at the app.
- **Menu cut to seven:** Dashboard, Orders, Buying, Production, Stock, Stock forecast, Suppliers; narrower side bar. Related pages are tabs: Stock has Parts, Common parts, Finished goods; Stock forecast has Stock outlook and Expected demand.
- **My work page removed.** Replaced by **To do** in the top bar, a side panel with a count. `/my-work` now opens the dashboard. Sign-in lands on the dashboard.
- **Right-side gap:** pages were capped at 1520px wide; the cap is removed.
- **Test scenarios:** `SCENARIOS.md` with vendor reply files in `test-scenarios/`. Both scenarios ran twice through the API on fresh data with the real assistant (Cohere, synthetic data); all steps passed. The screens were not clicked through for these scenarios.
- Seen in the test: the drafted counter-offer added a "budget requirements" line that the app had not supplied. A person reads each letter before sending; not changed.
- Frontend 82 tests and build pass. Backend tests not run by you.

## Not started
- Nothing. Remaining: your test runs and your review of the screens.

## One buying flow, breadcrumbs and demo data (30 Nov 2026)
- Context: a rebuild of the app was rolled back at the owner's request; these changes were made on the earlier app, keeping its menus, dashboard and page names. Copies are in `Inventory-visibility-system-backups` beside the project.
- Done: SPEC section 8.
- Demo data: short parts mostly have a requisition at some stage, five are left to act on; stock cover reduced; agreed prices, vendor addresses and sent or confirmed purchase orders added. A fresh database is needed: `tasks.py seed --fresh --demo`.
- Checked: front end builds; ruff passes; every page opened as the buyer with its breadcrumbs; production, store manager views spot-checked; one scripted pass from buying Nut S40 to receiving it through the server. Fixed while checking: agreed-price panel blanked the part page; the price-free requisition view failed with a server error, and showed a different status.
- **Not done:** tests were not written, updated or run (owner's choice). Older tests for the removed actions and for demo figures are expected to fail. The new dialogs (send, delivery date, agreed price) were not clicked through to saving on screen.


## Simpler buying flow, menus by role, Vendor inbox (30 Nov 2026)
- Done: SPEC section 9. Dashboard and graphs unchanged. Copy before this work: `Inventory-visibility-system-backups\before-simple-flow`.
- Fixed: an order page could show a smaller shortage than Shortfalls (ORD-3218 showed 300 instead of 600).
- A fresh database is needed for the new tables: `tasks.py seed --fresh --demo`. Sample vendor messages: `tasks.py sample-mail`.
- Vendor inbox reading and follow-up drafts need an AI provider key.
- Checked: front end builds; ruff passes; order page, requisition, Shortfalls, Vendor inbox and follow-ups opened with a real provider on made-up data; menus checked for each role.
- **Not done:** tests were not written, updated or run (owner's choice); older tests are expected to fail.

## Common parts menu and dashboard periods (30 Nov 2026)
- Common parts is its own side-menu entry again (it had been a tab under Stock). Suppliers has its own icon.
- Fixed: the dashboard periods looked the same. Done as in SPEC section 10; no new demo data needed.
- Checked: front end builds; ruff passes; four periods compared on a fresh demo copy (orders due 8, 14, 19, 30; short of parts 2, 5, 8, 15); dashboard and Common parts opened on screen. No tests written or run.
- Open: AI buttons show only to Procurement and Purchase Manager, inside Buying. A Dashboard AI panel is proposed, waiting for approval.

## Faster loading (30 Nov 2026)
- Cause: purchase order and requisition records were looked up one at a time, hundreds of times per screen (the dashboard period change added one more such loop).
- Fix: `services/read_cache.py` loads them once per request; dropped on every write; nothing is kept between requests.
- Measured on a demo copy, server time: dashboard 1,371 to 285 ms; To do and badge count (every page) 2,112 to 627 ms; Requisitions 429 to 69 ms; Approvals 632 to 116 ms; Receiving 736 to 130 ms; Vendor inbox 475 to 84 ms. The 27 calls checked returned identical results; scripted buying and inbox actions showed their changes afterwards. No pytest run.

## Division cards follow the period (1 Dec 2026)
- Design approved: same card and gauge, with Needed and Short added (SPEC section 10).
- Why they looked the same: coverage counted every part, and parts with nothing due always counted as covered.

## One set of numbers (1 Dec 2026)
- Done: SPEC section 11. Copy before this work: `Inventory-visibility-system-backupsefore-numbers`.
- Why figures differed: screens used different periods (30 days, 3 months, all open orders), counted incoming supply differently, and the order page showed a part's total incoming beside one order's shortage. Demo stock was also sized from an unrelated forecast (typical part: 8 months of use as minimum, 22 months in stock).
- A fresh database is needed for the new demo figures: `tasks.py seed --fresh --demo`.
- Checked: front end builds; ruff passes; 7,036 cross-screen comparisons with no mismatch (also on older demo data and after saving actions); 804 data requests across six roles with no server error; main screens opened. Fixed while checking: New request preview failed with a server error.
- **Not done:** pytest tests not written, updated or run; older tests are expected to fail. AI agents not started.

## Enquiry drafts and quantity reasons (1 Dec 2026)
- Done: SPEC section 12 (plan phases 0B and 1). Copy before this work: `Inventory-visibility-system-backups\before-assist-screens`.
- New tables are created on startup; no new demo data needed beyond section 11's. Drafts appear for requisitions at "To quote".
- Checked: shortage to suggested vendor on a test copy, with refusals (trial, wrong role, sending before confirming, old version after an edit); drafts and no duplicates; one run with a real AI provider on made-up data; 816 data requests across six roles with no server error; number comparisons with no mismatch; screens opened.
- Found with the real provider and fixed: a stray "Situation:" line in a draft; an AI-worded vendor reason that did not make sense, so that reason is now rule-based.
- **Not done:** Send and Download were not clicked through to a mail app; pytest not run. Negotiation messages, reminders in the drafts table and substitution are later phases.

## Remaining plan phases (1 Dec 2026)
- Done: SPEC section 13 (plan phases 2 to 5). Copy before this work: `Inventory-visibility-system-backupsefore-final-phases`. Test steps: `TEST_GUIDE.md`.
- **A fresh database is required** (new tables, two new roles, changed award rule): `tasks.py seed --fresh --demo`.
- Checked: front end builds; ruff passes; scripted flows on a demo copy (alternatives, enquiry to purchase order with split, order change and cancel, receipt, date change, refusals); reminders and follow-ups with later dates, with no duplicates; every screen's data for 8 roles with no server error; number comparisons with no mismatch; main new screens opened.
- Found and fixed while checking: undone alternative would have been re-applied; demo specifications let a nut match a label; two routes for one counter-offer; comparison selected a different vendor from the suggestion; with a real AI provider, a datasheet instruction changed a value, and a counter-offer used dollars.
- **Not done:** pytest not written or run; Send and Download not tried with a real mail app; dialogs for datasheet upload, order change and due date were not clicked through on screen.

## Market risks (1 Dec 2026)
- Done: SPEC section 14. Copy before this work: `Inventory-visibility-system-backups\before-market-risks`. New settings in `backend/.env.example`. New tables are created on startup.
- Real check on 1 Dec 2026: US Federal Register, UK Government, India PIB and WTO were read (10 notices kept, all foreign trade measures, so Watch only); the GDELT news search refused for rate limiting.
- Rules checked on a throwaway copy with test-only entries: unsafe and unlisted addresses refused; copied headline stays single; second publisher raises status; High only after material confirmation; review and To do.
- **Not done:** price data (extra cost shows "Cannot estimate"); Indian trade and customs notices (no feed found); adding a source link by hand; news-search results never received live; Check now not clicked on screen; pytest not run. India's feed gives only its latest 20 releases.
