# SPEC — Stock & Requests POC

Stock visibility, low-stock alerts, and requests to replenish stock. All data is synthetic: invented items, suppliers, customers and users.

## 1. Roles and permissions

Roles: Admin, Store Manager, Production, Procurement, Viewer. All roles see all divisions.

| Action | Admin | Store Manager | Production | Procurement | Viewer |
|---|---|---|---|---|---|
| View dashboard, stock, orders, requests, batches | Y | Y | Y | Y | Y |
| Raise request (item or product) | Y | Y | Y | - | - |
| Mark request Ordered | Y | - | - | Y | - |
| Mark request Received | Y | Y | - | - | - |
| Cancel request (before Received) | Y | Y | own only | Y | - |
| Create / start / complete batch | Y | - | Y | - | - |
| Request shortfall for an order | Y | Y | Y | - | - |
| Create batch from an order | Y | - | Y | - | - |
| Close order | Y | Y | - | - | - |
| Manual stock adjustment (reason required) | Y | Y | - | - | - |
| Enter opening stock | Y | Y | - | - | - |
| Edit item min level | Y | Y | - | - | - |
| Manage users | Y | - | - | - | - |

## 2. Screens

**Login** — Email, password. Error: invalid credentials. Redirects to Dashboard.

**Dashboard**
- Shows: five cards in one row: Out of stock, Low, In stock (parts with enough stock, with how many cover 3 months or more), Open requests (with the requested and ordered split), Batches in production; a prominent "Divisions" section with one card per division (part count, Out, Low and OK counts, stock coverage %, the three biggest shortages); "Needs attention" list (Low/Out items) with each item's reason (the orders and batches that need it, or "Keeps minimum stock"), days of stock left and status; "Orders due" (next open orders with stock cover); recent activity (last 10 ledger entries and request events). Open requests are shown once, in the card; there is no separate requests panel.
- Visuals: each division card has a stock coverage gauge (forest 70% and over, amber 40 to 69, red below); Out and Low show the change since last week; a Stock movement list shows the last 8 weeks, each with units received, units issued and the net change, numbers always visible (no hover needed), with totals on top. Last week's counts are computed from the ledger, never stored.
- Actions: Request on a Low/Out item; open any card's list; open a division in Stock master.
- Empty: "Nothing needs attention." Error: failed cards show a retry.

**Stock master**
- Shows: table of code, name, division, type, vendor, on hand, needed (open demand), min, cover (months of stock against the forecast), days left, status chip (OK / Low / Out). Search; filter by division, type (Finished goods, Sub-assembly, Raw material, Consumable), vendor, status.
- Actions: open item; Request (if permitted).
- Empty: "No items match." Error: retry.

**Item detail**
- Shows: item fields (type, vendor, Import or Local, and for plastic parts the customer, raw material, cavity, cycle, machine, shot weight and runner weight), on hand, min level, cover in months, days of stock left, status, "Needed for" list (each open order or planned batch that needs the item: reference, customer, product and quantity, units needed, due date) with total needed against on hand and on order, stock level over the last 30 days with a projected run-out, ledger history (date, type, qty, reference, user), min level history (date, old to new, reason, user), open requests for the item.
- Actions: Request, Adjust stock, edit min level (per permissions).
- Empty ledger: "No movements." Adjustment without reason: blocked.

**Procurement requests** (the screen formerly named Requests)
- Shows: table of request no., first item, purpose, lines count, requester, status, created. Filter by status.
- Actions: New request; open detail; Mark Ordered; Mark Received; Cancel.
- Empty: "No requests."

**New request**
- Item mode: pick item, quantity (supplier prefilled), note.
- Product mode: pick product, quantity. Preview table per item: needed, available, to request. Covered items shown as covered. Submit creates lines for shortfall only.
- All covered: no request created; the preview states nothing is needed.
- Errors: quantity must be a positive integer.

**Request detail** — Header with purpose, lines (item, qty), status history with user and time, actions per status and role.

**Production batches**
- Shows: table of batch no., product, qty, status, created. Detail lists items consumed.
- Actions: New batch (product, qty); Start; Complete.
- Start with insufficient stock is blocked and lists the short items.
- Empty: "No batches."

**Orders received**
- Shows: table of order no., customer, product, quantity, due date, stock cover (Ready to build / Waiting on stock / Short n items), status. Filter by status (All, Received, In progress, Ready, Closed). Overdue due dates marked.
- Actions: open order; Request shortfall; Create batch; Mark closed (per status and permissions).
- Empty: "No orders."

**Order detail**
- Shows: header with order no., customer, product, quantity, due date, status chip. For Received orders, a stock cover table per item: needed, covered, on hand, on order, to request. Status history with user and time. Linked batch and linked requests.
- Actions: Request shortfall (when Short); Create batch (when Ready to build); Mark closed (when Ready).
- Waiting on stock: Create batch is disabled until the goods are received.

**Forecast**
- Shows: table of parts by month (the six months of the forecast, for example Sep 2026 to Feb 2027) with the monthly requirement, in stock, and what to procure (next three months of requirement minus on hand and on order). Search; filter by division, vendor, status. The requirement of a part is the forecast of each finished assembly multiplied through its bill of materials, plus any forecast entered directly on the part.
- Actions: open a part.
- Empty: "No parts match."

**Common parts**
- Shows: parts used by two or more divisions: code, description, vendor, the requirement per division (next three months), total requirement, in stock and surplus or shortage with a status chip. Filter by division pair.
- Actions: open a part.
- Empty: "No common parts."

**Notifications** — Bell with unread count; list of message, time, read state. Actions: mark read, mark all read. Empty: "No notifications."

**Forecast heatmap** — above the Forecast table: requirement by division and month as shaded cells, with the lowest, average and highest month. Clicking a division row filters the table. **Stock master, Most used** — parts ranked by units issued in the last 30 days, with a tab per division, the units issued, on hand and status.

New read-only endpoints: `GET /api/dashboard/movement?period=day|week`, `GET /api/stock/most-used`, `GET /api/forecast/summary`; `GET /api/dashboard?period=7|14|30|60` looks that many days ahead: Out and Low are the parts' projected state (on hand plus on order, less this month's requirement over those days, against the minimum), `now_counts` gives today's counts, and orders due are those due within the period. `/api/dashboard/attention` takes the same period.

**Ask Stores** (assistant)
- A floating chat button opens a panel. People ask in plain words and get answers from live data, with links to the part, request or order. Follow-up questions work. Reset clears the conversation.
- The model only chooses read-only tools; it never reads the database or writes SQL. Tools cover the whole app: `get_stock`, `get_low_stock_items`, `get_stock_summary`, `get_stock_forecast`, `get_pending_requests` (any status), `get_orders`, `get_order_shortfalls`, `get_batches`, `get_dashboard`, `get_most_used`, `get_common_parts`, `get_proposals`. Every result names the page and filters it came from, and the chat lists those pages under the answer so a person can check it. Each reuses the services the screens use, and every role that can view can ask.
- Numbers come from the tools only. An answer that quotes a figure no tool returned is sent back once for correction; if still wrong it is returned with those figures flagged.
- Not available, and said so: reserved stock, delivery dates for requests, supplier lead times, long stock-movement history.
- `POST /api/assistant` takes the conversation (up to 40 messages, 2000 characters each) and returns the answer, the tools used and any unverified figures. 503 when no key is set, 502 when the model fails.
- Settings come from the environment or `backend/.env` (never committed): `TEST_MODE` (true uses Groq, or Cohere with `TEST_PROVIDER=cohere`; false uses Anthropic), the three `*_API_KEY` values and optional `*_MODEL` values. See `backend/.env.example`.

**Stock forecast** (replaces Forecast in the menu)
- Month by month for each part, for this month, 3 months or 6 months: opening stock, plus open requests arriving, minus what open orders and planned batches need, gives closing stock. Demand a month's stock cannot meet is "unmet" and is not carried forward.
- Outlook: Shortage (some demand cannot be met; an estimated stockout date is shown), Reorder (served, but stock falls below the minimum), OK. Cards count them; charts show demand against stock available and parts at risk by month, with the numbers on the bars.
- Requests carry no delivery date, so each is assumed to arrive 14 days after it was raised.
- Opening a part shows each month in full: stock at start, the requests arriving, the orders and planned batches that take the part (with customer and due date), what is left at month end, and how much is short. `GET /api/stock-forecast/{item_id}`.
- `GET /api/stock-forecast` (months 1, 3 or 6; filters q, division, supplier_id, status; sort risk, name, closing, demand).
- The monthly requirement behind cover, to-procure, Common parts and the dashboard now comes from open orders and planned batches by due month (`STORES_REQUIREMENT_SOURCE=orders`, the default). A client forecast in the forecast tables is used only with `STORES_REQUIREMENT_SOURCE=forecast`.

**Approvals** (admin only: manual requests and order shortfall proposals; approved requests get a quotation email per supplier, copied and sent by hand; supplier performance is visible to admin, store manager, procurement and production)

**Approvals** (order shortfall agent)
- For each Received order the agent works out, per part: gross need (order quantity x quantity per unit), usable on hand and on open requests after orders due earlier have taken their share, and the net shortfall. Two orders never count the same units.
- A short order gets one Pending proposal: a draft request. Repeating the check never makes a duplicate; a changed proposal is recalculated, and one that is no longer short is closed.
- A person with the request-shortfall permission (admin, store manager, production) can change quantities and Approve, which raises the request under their name, linked to the order and noted "Proposed by Ask Stores · PROP-n", or Reject with a reason. Numbers are recalculated before approval; if they moved, the proposal updates and the person reviews again. Nothing is raised without approval.
- `GET /api/proposals`, `GET /api/proposals/{id}`, `POST /api/proposals/analyse`, `POST /api/proposals/{id}/approve`, `POST /api/proposals/{id}/reject`. The check can be run from Approvals ("Check orders") or an order ("Check availability").

**Bill of materials** (menu: Inventory, Bill of materials)
- Pick a product to see its parts as a tree: quantity per unit, on hand and status. A part that is an in-house sub-assembly shows its own parts below it, up to 5 levels.
- Admin and store manager can add a part, change its quantity and remove it, each with an optional reason. Nothing is deleted: a removed part is switched off, and every change is logged with who, when and why. A part used in a product elsewhere in the app stops counting in orders, batches, requests and the forecast once it is taken off.
- "Build" shows what N units need: each sub-assembly's stock is used first, only the rest has to be made, and the parts below it are added up with the raw parts. Parts that are short are marked.
- A part's page shows where it is used (directly or through a sub-assembly) and what it is made from. `GET /api/bom`, `/api/bom/{product_id}`, `/api/bom/{product_id}/build?qty=N`, `/api/bom/used-in/{item_id}`, `/api/bom/assembly/{item_id}`, and POST and PATCH routes under them (permission `edit_bom`).

**Ordering details and scrap**
- When procurement marks a request Ordered, it can enter the date the supplier promised and the price per unit of each line. Both are optional. With several suppliers in one request each line can have its own date. A price entered this way is added to the part's price history. Store manager, procurement and admin can also record a supplier's new price on a part's page (`record_price`).
- When a batch is completed, or afterwards, production can record scrap: part, quantity and a reason (defective, damaged, wrong spec, process loss, other). Scrap comes out of what the batch already used, so stock does not move again, and for one part it cannot exceed what the batch used.

**Supplier performance** (menu: Replenishment)
- Per supplier, for 30 days, 90 days or all time: on-time share (received on or before the promised date), average delay, requests overdue now, the share of its parts that batches scrapped, and the average price change per part (first to latest price).
- Flags by stated rules: Late often (on time under 80% over at least 3 deliveries, late ones 2 or more days late on average), Quality (more than 2% of parts used were scrapped, with at least 500 used), Price rising (parts cost on average more than 5% more, across at least 2 parts). There is no hidden score.
- Click a supplier for the late deliveries (promised against actual), scrap by reason and worst parts, and the price changes. `GET /api/suppliers`, `/api/suppliers/{id}`.
- Ask Stores can answer these questions (`get_supplier_performance`, `get_bom`).

## 3. Business rules

**Time** — All times are Indian Standard Time (IST, UTC+05:30; India has no daylight saving). Timestamps are stored and returned in IST with the +05:30 offset, and every screen, email and notification shows IST. "Today", due dates and "overdue" use the IST calendar date.

**Stock** — On hand = sum of ledger quantities for the item. Ledger entries are append-only, never edited or deleted. Movement types: opening, receipt, issue, adjustment. Stock never goes below zero: an adjustment that would do so is refused and nothing is recorded.
- Opening stock: Admin and Store Manager enter it once per item, as a ledger entry of type opening, with a whole quantity from 1 to 1,000,000 (an item with no stock needs no entry). An item that already has any ledger entry is refused with 409. After that, corrections are adjustments.
- Min level: Admin and Store Manager edit it to a whole number from 0 to 1,000,000, with a reason. Each change is recorded in item_min_level_changes (old value, new value, reason, user, time in IST), which is never edited or deleted. An unchanged value is refused. A min level of 0 means the item is never Low, only OK or Out.
- Both actions re-check the item against the alert rules. Opening stock or a raised min level can fire a Low or Out alert. A lowered min level can return the item to OK, which re-arms it.

**Types** — Every part has one type: Finished goods, Sub-assembly, Raw material or Consumable. When data is loaded from Excel the type follows a rule: moulded plastic parts and finished assemblies are Finished goods, parts made in-house are Sub-assemblies, packing, labels, bags, boxes, grease and instruction sheets are Consumables, and every other bought-in part is a Raw material.

**Requirement and cover** — The requirement of a part in a month is the sum, over every finished assembly, of the part quantity per unit multiplied by that assembly's forecast for the month, plus the part's own forecast for the month. Cover in months is on hand divided by the average monthly requirement of the current month and the next two; it is empty when there is no requirement. Cover is computed, never stored. A part is "sufficient" when its status is OK; the dashboard also counts how many cover 3 months or more.

**Division coverage** — The share of a division's parts whose on hand covers the requirement of the current month (parts with no requirement count as covered). A division's biggest shortages are the parts with the largest requirement of the current month minus on hand.

**Common parts** — A part is common when finished assemblies of two or more divisions use it, or when it is used by an assembly of another division than its own.

**Item status**
- Out: on hand = 0.
- Low: 0 < on hand <= item min level.
- OK: on hand > min level.

**Product shortfall** — For product P and quantity N, per item i:
- needed = qty_per_unit(i) x N
- available = on hand(i) + quantity on open request lines for i (status Requested or Ordered)
- to_request = max(0, needed - available)

A request line is created only where to_request > 0. If every item is covered, no request is created.

**Request lifecycle**
- Requested -> Ordered -> Received.
- Cancelled from Requested or Ordered only.
- Full receipt only. Marking Received posts one receipt ledger entry per line.
- Received and Cancelled are final.
- No approval step.

**Batch lifecycle**
- Planned -> In Production -> Completed.
- Start issues all required items (qty_per_unit x batch qty) as issue ledger entries. Blocked if any item is short.
- Complete changes status only. No finished-goods stock is tracked.

**Order stock cover** — For an order of product P and quantity N, per item i:
- needed = qty_per_unit(i) x N
- to_request = max(0, needed - on hand(i) - quantity on open request lines for i)
- Short: any item has to_request > 0.
- Waiting on stock: no item is short, but on hand < needed for at least one item.
- Ready to build: on hand >= needed for every item.

**Order lifecycle**
- Received -> In progress -> Ready -> Closed. Closed is final.
- Request shortfall creates a request in product mode for the items with to_request > 0 and links it to the order. If nothing is short, no request is created.
- Create batch is allowed only when the order is Ready to build. It creates a Planned batch for the order's product and quantity, links it to the order and moves the order to In progress. One batch per order.
- Starting the batch follows the existing batch rules, including the block when an item is short.
- Completing the linked batch moves the order to Ready.
- Orders never change stock directly. No finished-goods stock, dispatch or invoicing.

**Item demand** — The units of an item that open work needs, shown as "needed" and listed under "Needed for":
- Each order with status Received counts qty_per_unit(i) x order qty for every item i of its product.
- Each batch with status Planned counts qty_per_unit(i) x batch qty. Once a batch exists for an order, the batch counts and the order does not, so nothing is counted twice.
- Batches In Production or Completed no longer count; their items were already issued.
- An item with no demand shows "Keeps minimum stock" as its reason.

**Request purpose** — Every request shows why it was raised:
- Linked to an order (order_requests): "For ORD-nnnn" with the customer.
- Product mode without an order: "Production" with the product name.
- Item mode without an order: "Restock to keep minimum".

**Days of stock left** — on hand divided by the average daily issue quantity over the last 30 days. Shown as "-" when the item had no issues in that period or is Out. It is derived from past issues only and is not a forecast. Projected run-out date = today + days left.

**Alerts**
- Triggers: item crosses into Low or Out; new request raised; request Received.
- Low/Out fires once on the transition and re-arms when the item returns to OK.
- Recipients: Low/Out -> Store Manager + Procurement. New request -> Procurement + Store Manager. Received -> requester.
- Channels: in-app notification and email. Email via SMTP; dev uses a console sink.

## 4. Data model

- **users** — id, name, email, password_hash, role, active
- **suppliers** — id, name
- **items** — id, code, name, division, supplier_id, uom, min_level, kind (finished_good | sub_assembly | raw_material | consumable), origin (import | local, optional), customer, raw_material, cavity, cycle_seconds, machine_tonnes, shot_weight, runner_weight (all optional, used for plastic parts)
- **products** — id, code, name, division
- **product_items** — product_id, item_id, qty_per_unit
- **product_forecasts** — id, product_id, month (first day of the month), qty
- **item_forecasts** — id, item_id, month (first day of the month), qty
- **stock_ledger** — id, item_id, type (opening | receipt | issue | adjustment), qty (signed), reference_type, reference_id, reason, user_id, created_at
- **requests** — id, number, source (item | product), product_id (nullable), product_qty (nullable), status, requested_by, note, created_at
- **request_lines** — id, request_id, item_id, qty
- **request_events** — id, request_id, status, user_id, created_at
- **batches** — id, batch_no, product_id, qty, status, created_by, created_at, started_at, completed_at
- **batch_items** — id, batch_id, item_id, qty_consumed
- **orders** — id, number, customer, product_id, qty, due_date, status (received | in_progress | ready | closed), batch_id (nullable), created_by, created_at
- **order_events** — id, order_id, status, user_id, created_at
- **order_requests** — order_id, request_id
- **notifications** — id, user_id, type, message, ref_type, ref_id, read, created_at
- **item_alert_state** — item_id, state (ok | low | out), updated_at
- **item_min_level_changes** — id, item_id, old_level, new_level, reason, user_id, created_at

Divisions: AF9 Accessories Assembly, Kit Assembly, RHD / RHE Assembly, Plastic Parts. Demo data may be loaded from the client's Excel files at seed time (`tasks.py seed --from-excel <folder>`), which puts real parts, vendors, customers, bills of materials and forecasts into the local database only. Stock on hand, movements, requests, orders, batches, forecasts that the files do not contain, and users are invented. The default seed and the tests use invented data only.

New tables: `proposals`, `proposal_lines`, `proposal_events`, `item_components`, `bom_changes`, `batch_scrap`, `item_prices` (history rows are never edited). New columns: `product_items.active`, `item_components.active`, `requests.promised_date`, `request_lines.unit_price` and `promised_date`. An older database gets the new columns added when the app starts.

## 5. Out of scope

- Forecast-driven planning beyond the requirement and cover rules above, the Procurement List page, the Plastic raw material calculator
- Excel import through the app (the importer is a seed-time command only)
- Approval workflow, purchase orders, vendor management UI
- Partial receipts
- WhatsApp or SMS notifications
- Finished-goods stock, dispatch, invoicing
- Order entry screen (orders are seeded), customer master, pricing, partial deliveries
- Product editing UI
- Fourth assembly division
- Division-scoped user access

## 6. Purchasing and agents (built; the daily briefing in 6.5 is not)

This section replaces the single "Approvals" idea with the way a plant really buys parts. It overrides section 5 where they differ (approval workflow, purchase orders, vendor management and partial receipts move into scope). Money is in rupees, shown in Indian digit grouping. Times are IST.

**Human in the loop, always.** Nothing in the application is approved, awarded, ordered or sent automatically. There is no value limit below which an approval is skipped. Every award is approved by a named person, and the record says who and when. The person who awards cannot be the person who approves it.

**Roles change.** A sixth role, **Purchase Manager**, is added: the person who approves awards. Admin becomes oversight only: sees everything (including prices, quotes, approvals and agent runs), manages users and settings, and does not buy, award, approve, receive or raise anything. The approval actions built earlier for admin (`approve_request`, `draft_quotation`) move to Purchase Manager when this is built.

### 6.1 The flow
Requirement, Requisition, RFQ, Quotes, Comparison and award, Approval by the Purchase Manager, Purchase order, Receiving with inspection, Supplier performance.

1. **Requirement (rules, no AI).** The existing shortfall check finds parts that will run short (on hand + on order against orders, batches and the monthly requirement). It is renamed "Suggested requisitions". A person accepts one to raise a requisition; nothing is raised automatically.
2. **Requisition.** One document, one or more parts, quantity and need-by date each. Raised by store manager, production or procurement. The Purchase Manager sees every requisition; the approval control sits at award, where the price is known. The REQ-n series stays (existing requests become requisitions).
3. **RFQ.** Procurement sends the same request for quotation to 2 or 3 approved vendors per part. The app produces the email text (fixed template first, agent-assisted later); a person sends it from their own mail. The app records who was asked, when, and the reply-by date.
4. **Quotes.** A quote is recorded per vendor: per part the unit price, quantity offered and lead time in days; for the whole quote the currency, minimum order quantity, payment terms, validity date and the source (typed, or read from pasted text). The raw pasted text is kept. A vendor may decline; that is recorded too.
5. **Comparison and award.** One sheet shows the vendors side by side per part: unit price, total, lead time against need-by, last price paid, vendor flags (late often, quality, price rising). The buyer awards each part to one vendor (split awards allowed) and writes a short reason, required when the cheapest quote is not chosen.
6. **Approval.** The buyer submits the award. The Purchase Manager reviews it (quantities, prices, lead times against need-by, the buyer's reason, vendor flags) and approves or rejects it, every time, whatever the value. A reject returns the requisition to the comparison with the reason. The buyer cannot approve their own award; if a person holds both roles the server still refuses. A PO cannot be issued without an approval record. Value tiers (a second approver for very large awards) are not built; they can be added later if the client wants them.
7. **Purchase order.** Issued per vendor from the approved award: PO number (PO-n), price and quantity per part, promised date (from the quote lead time, editable), payment terms. A printable PO text is produced for the buyer to send. Promised date and price feed Supplier performance and price history as Mark Ordered does today.
8. **Receiving.** The store manager receives against a PO line: quantity received, accepted and rejected (with a reason). Partial receipts are allowed; a PO stays open until every line is received or closed short by a person with a reason. Accepted quantity adds to stock; rejected quantity does not and counts against the vendor's reject rate.
9. **Close.** A PO closes when all its lines are complete.

The stage of a requisition is computed from its records, never stored: To quote, Quoting, To award, Awaiting approval, To order, On order, Part received, Received, Rejected, Cancelled.

### 6.2 Roles
Roles after this work: Admin, Purchase Manager, Procurement (the buyer), Store Manager, Production, Viewer.

| Action | Admin | Purchase mgr | Procurement | Store mgr | Production | Viewer |
|---|---|---|---|---|---|---|
| Raise requisition, accept suggestion | | | Y | Y | Y | |
| Send RFQ, record quote, award, issue PO | | | Y | | | |
| Approve or reject an award | | Y | | | | |
| Receive and inspect goods | | | | Y | | |
| See prices, quotes, comparison, approvals | Y | Y | Y | Y | | |
| Use the agents | | Y | Y | | | |
| See agent runs and audit history | Y | Y | Y | | | |
| Manage users and settings | Y | | | | | |
| See everything else (stock, orders, batches, forecast) | Y | Y | Y | Y | Y | Y |

Admin has read access to every screen and can act on none of the purchasing steps. Actions outside purchasing (stock adjustments, batches, min levels, closing orders) keep their current roles, admin included. The same-person rule applies: whoever submitted an award is refused as its approver.

New permission names: `raise_requisition`, `manage_rfq`, `approve_award`, `receive_goods`, `view_prices`, `use_agents`, `view_agent_runs`. Every route checks them on the server; menu entries follow the same rules. A Purchase Manager user is added to the seed, and the permissions test lists the new role.

### 6.3 Screens
- **Purchasing** (new main page, replaces Procurement requests in the menu): tabs by stage with counts, search, one row per requisition with parts, need-by, stage, vendors asked, best price.
- **Requisition workspace**: one page, top to bottom: header and stepper; parts; RFQs (vendor, sent, reply-by, status); quote comparison sheet; award and reason; approval; POs; receipts; history.
- **Approvals**: the Purchase Manager's inbox of submitted awards (pending, approved, rejected). Admin can open it read-only.
- **Vendors**: approved vendors per part with last price and flags, so more than one vendor can be asked.
- **Receiving**: open PO lines with the receive and inspect form.
- Existing pages keep working: Stock, Orders, Batches, Forecast, Supplier performance, Dashboard. The dashboard Open requests card counts requisitions not yet received.
- Mock screens are approved before any UI code (DESIGN.md).

### 6.4 Data (new or changed)
- `item_suppliers` (item, supplier, preferred, lead time days, MOQ): approved vendors per part. `items.supplier_id` stays as the preferred vendor.
- `rfqs` (requisition, supplier, sent_at, user, reply_by, status: sent / quoted / declined / no reply).
- `quotes` (rfq, received_at, currency, moq, payment_terms, valid_until, source: typed / read, raw_text, user) and `quote_lines` (quote, requisition line, unit price, qty offered, lead time days).
- `awards` (requisition, supplier, decided_by, decided_at, reason, value) and `award_lines` (award, requisition line, quote line, qty, price). The approval decision reuses `request_approvals` with a kind of award.
- `purchase_orders` (number, requisition, supplier, issued_by, issued_at, promised_date, terms) and `po_lines`.
- `goods_receipts` (po line, qty received, qty accepted, qty rejected, reject reason, user, at); stock ledger receipt entries are written for the accepted quantity.
- `agent_runs` (agent, requisition, user, tools called, output, status: drafted / accepted / edited / discarded, at).
- All are append-only like the other history tables. Existing `requests`, `request_lines`, `request_events` and `item_prices` stay; old "ordered" and "received" requests map to POs and receipts.

Computed values: on order is the open PO line quantity not yet received. A requisition without a PO is planned, not on order, so stock and shortfall maths do not double count. Price history is written when a PO is issued. Supplier performance reads POs and receipts: on-time uses the PO promised date; reject rate adds goods-receipt rejections to batch scrap.

### 6.5 AI and agents
Principle: AI is used only where reading, judging or writing language is needed. Counting, thresholds, dates and totals are plain code. Agents draft and recommend; a person sends, awards and approves. No agent sends mail, changes stock, awards or issues a PO.

Rules for every agent:
- Same provider layer as Ask Stores (Groq, Cohere or Anthropic chosen in `.env`; keys never reach the browser; TEST_MODE uses a scripted model).
- Read-only tools over the app's own services. Every number in an answer must appear in a tool result or in the pasted text; otherwise one retry, then a plain failure message.
- Output is a draft shown for review with its sources. The person can edit it before using it.
- Every run is logged in `agent_runs`. Rate limits and the "busy" message work as in Ask Stores.
- If the model is unavailable the screen still works by hand; the AI buttons show a plain error.

Use cases:
1. **Quote reader.** Input: a vendor email or message pasted in. Output: price, quantity, lead time, MOQ, terms and validity per part, mapped to the requisition's parts. Every figure must occur in the pasted text; parts that do not match are shown as unmatched; nothing is saved until the buyer confirms the filled form.
2. **Coordinator agent.** Input: a requisition. Output: which approved vendors to ask (preferred plus alternates, skipping vendors flagged late or with a quality issue unless they are the only source), the reply-by date (need-by minus the longest lead time minus a transit and inspection allowance), one RFQ draft per vendor, then a follow-up list: vendors who have not replied past the reply-by date with a reminder draft, and an escalation note when the need-by date is at risk.
3. **Negotiator agent.** Input: the quotes on a requisition. Output per part: a recommendation (which vendor and why, using price, lead time against need-by, last price paid, price trend and vendor flags), a counter-offer target with its evidence (for example last paid price and date, or another vendor's quote), and a draft reply to each vendor. It suggests; it never awards. Evidence links to price history and vendor pages.
4. **Delivery risk.** Rule in plain code: a PO line is flagged when its promised date is later than the date stock runs out, or it is overdue. AI only drafts the chase email when asked.
5. **Daily briefing** (optional, last): the rule-built list of what needs action today, with a few readable lines from AI on top.
6. **Ask Stores** gains read tools for requisitions, quotes, POs and price history, so "latest price for X" or "who has not replied to REQ-1102" can be asked.

Not agents: shortfall detection, stage, totals, on-time and reject figures.

### 6.6 Demo data (realistic)
- About a year of history: monthly receipts and issues so stock moves through the year; Out near 2% and Low near 7% of parts at any time; fast and slow movers differ; cover mostly 1 to 4 months.
- 2 to 3 approved vendors for raw materials and key bought-in parts; one vendor often late, one with rejects, one whose price rises.
- Requisitions at every stage: about 3 to quote, 2 quoting, 2 to award, 2 awaiting the Purchase Manager's approval, 3 on order with different promised dates (one overdue), 2 part received, and a closed history of 60 or more. Quotes carry believable prices and lead times; PO and receipt history feed Supplier performance and the dashboard comparisons for all four periods.
- Invented names only; marked as demo.

### 6.7 Build order
1. Data model, services and tests: item_suppliers, RFQs, quotes, awards, POs, receipts, stage, permissions, the Purchase Manager role, migration of existing requests.
2. Purchasing screens (after mock approval): list, workspace, comparison, Approvals inbox, Receiving.
3. Demo data upgrade (6.6); dashboard, stock and supplier pages read the new records.
4. Quote reader, then Coordinator, then Negotiator, delivery risk and Ask Stores tools; briefing last.
5. SPEC, PROGRESS, tests and a demo walk-through script.

### 6.8 Acceptance
- A requisition goes from suggestion to received through the screens, each role seeing only what it may.
- No award becomes a PO without a Purchase Manager approval, whatever its value; there is no automatic approval anywhere. The submitter cannot approve their own award.
- Admin can see every purchasing screen and cannot perform any purchasing action (the server refuses).
- Rejected quantity never reaches stock; partial receipts keep the PO open.
- Stage, totals, on order and supplier figures are computed and agree between screens.
- The quote reader refuses figures not in the pasted text; agents never write, send or award.
- New routes appear in the standards test; every new table is append-only with a seed row; pytest passes (you run it); frontend tests and build pass; PROGRESS.md updated.

## 7. Revamp: Order, Purchase, Receive, Produce, Dispatch

This section overrides section 6 where they differ. Built in stages (7.7).

### 7.1 The flow and who does it
1. Shortfall (rules). 2. Requisition raised (Store Manager, Production or Procurement), carrying the reason for every unit. 3. Need check: Procurement (the buyer) verifies why it is needed, never on a requisition they raised themselves; a Procurement requisition is checked by the Purchase Manager. 4. Buyer sends the RFQ draft to vendors. 5. Vendor replies are uploaded or pasted; AI reads them. 6. AI Negotiator compares, advises and drafts counter-offers in rounds. 7. Buyer sends the award; Purchase Manager approves. 8. PO, vendor confirmation. 9. Receive and inspect (Store Manager). 10. Produce. 11. Dispatch to the customer. Nothing is approved or sent automatically. Admin only oversees.

### 7.2 Shortfall rules (plain code, never AI)
- Window: this month plus the next two months (1, 2 or 3 months selectable). Overdue work counts now.
- Demand: open customer orders and planned batches due in the window, through the bill of materials. An order with a batch counts once. Started batches already took their parts.
- Supply: on hand plus on order (open requisitions, less what has arrived). Without on order the same shortage would be bought twice.
- Short for orders = demand less supply, never below zero.
- Minimum stock top-up = what is then still needed to finish the window at the minimum level. With no orders, this is only the top-up to the minimum.
- To buy = short for orders + top-up, raised to the vendor's minimum order quantity when that is larger.
- Every order that draws on the part is listed with customer, due date, units needed, units covered from stock, covered by on order, and short.
- Short date = the first due date that supply cannot meet. Order-by date = short date less the vendor lead time less 5 days for transit and inspection.
- Urgency: Line stop when the short date is within 3 days or past; Urgent when the order-by date is already past; otherwise Normal. A person can raise the level with a reason. Urgency changes the order of work and never skips a check.
- Parts made in-house are shown as "Make in-house" and are not bought.
- Forecast demand is never mixed into this figure.

### 7.3 Forecasting (statistics, not a language model)
- Monthly time series per customer and product from past orders. A part's forecast follows from the products through the bill of materials (how a plant plans parts), so three years of order history is enough and no three years of stock movements are needed. Each month a part's likely need is the larger of its forecast and its confirmed orders.
- Yearly patterns need at least two full years of history; with less the screen says there is not enough history and shows no seasonal claim.
- Method: seasonal index with trend, compared with moving average, exponential smoothing and the same month last year by testing each on months already known (a full year when there is room); the one with the smallest error is used and the error is shown.
- Recurring customer demand: a customer and product ordered in the same calendar month in each of the last two years is shown as an expected order (for example December and January) with a typical quantity and the years it is based on.
- Expected demand is shown beside confirmed demand and is never bought automatically. A person may raise a requisition from it, labelled as forecast.

### 7.4 Sourcing, quotations and the AI Negotiator
- The app drafts the RFQ email; the buyer opens it in their mail program or copies it, sends it, and marks it sent. The app does not send mail to vendors (needs a mail server and vendor addresses; can be added later).
- Vendor replies are pasted or uploaded (text, .eml, or PDF with selectable text; scanned images are not read). The file text is kept with the quote. AI reads it; figures not in the text are dropped; the buyer confirms.
- Target price per part = last price paid, or the lowest other quote when lower. Each quote is shown as above, below or in line (within 2%) with the target. There is no financial budget yet.
- The Negotiator keeps rounds: each counter-offer drafted, marked sent, and the vendor's revised quote. It never suggests below 85% of the quoted price, never accepts, and never sends. Computed figures decide; the model writes the words. First ask: the target; later: half way between quote and target. It advises accepting when prices are within 2% of or below the target, and stopping after 3 rounds or when the vendor moves under 1%. Other vendors' names and prices are never given to the model for a letter; only our own last price may be cited. Without a usable model a standard letter is used.

### 7.5 Receive, produce, dispatch
- Receiving and inspection as in section 6.
- Production batches as today.
- Dispatch: a completed batch for an order makes it ready to dispatch. Dispatch records date, quantity, transporter and reference, in one or more lots; the order closes when all of it has gone, or earlier with a reason.
- Proof of delivery: for each lot, the date received, who received it and a note. An order is delivered once every lot is confirmed; delivered after the due date is marked late.
- Finished-goods stock is computed per product: completed batches less dispatches. Nothing is typed in.
- No invoicing or payment (decided: accounts does these elsewhere).

### 7.6 Menu
Menu: Dashboard, Orders (including Dispatch), Buying (tabs Shortfalls, Requisitions, Approvals, Receiving, Budgets), Production, Stock (tabs Parts, Finished goods), Common parts, Stock forecast (tabs Stock outlook, Expected demand), Suppliers. Each person's To do (only what waits for you, urgent first) is a side panel opened from the top bar, not a menu page; the Admin sees where things are waiting. Every requisition shows "Next: step, waiting for person".

### 7.7 Build order
1. Shortfalls with reasons and urgency, and the need check. 2. Forecasting with two years of demo history and recurring customer demand. 3. Quotation upload, target price and negotiation rounds. 4. Dispatch. 5. My work, Buying and the new menu.

### 7.8 Budgets, past-order import and smaller items
- **Budget:** the Purchase Manager sets a rupee budget per division and month (this month or later; each change is a new row). Committed = purchase orders issued in the month, counting only what arrived on orders closed short, plus awards approved in the month with no order yet. A waiting award shows budget, committed, this award and what is left. Over budget can be approved only with a written reason. With no budget set, nothing is compared or blocked. A budget never approves or rejects by itself.
- **Past orders:** Store Manager or Admin loads a CSV (month YYYY-MM, customer, product code or name, quantity). Any bad line rejects the whole file; a month already held for a customer and product is refused. Months with no rows between the first and last month count as no orders.
- **Supplier quality** also counts goods rejected at receiving (over 2% of at least 500 units received).
- **Ask Stores** answers about the demand forecast, dispatches and, for roles that see prices, budgets.
- **PDF quotations** are read with `pypdf` (selectable text only).

## 8. One buying flow, breadcrumbs and demo data (30 Nov 2026)

Where this differs from earlier sections, this section counts.

- **Flow:** Low or Out, requisition, need check, agreed price or quotes, award approval, purchase order, sent to vendor, delivery date confirmed, receive and inspect, stock updated.
- **One buy quantity:** the dashboard and part page show the Shortfalls quantity (orders due in 3 months plus the top-up to minimum, rounded up to the vendor minimum), or the open requisition and its stage, or Make for in-house parts.
- **One need check.** The separate approval of a request is off unless `STORES_REQUIRE_APPROVAL=true`. The buyer raising a calculated shortage counts as its check. A manual requisition needs a reason and is checked by another person.
- **Agreed prices** per part and vendor, recorded by the buyer. Every part priced, minimums met and a total up to Rs 1,00,000 (`STORES_DIRECT_BUY_LIMIT`) goes straight to approval.
- **Vendor steps:** the buyer opens the purchase order letter, sends it from their own mail and marks it sent, then records the confirmed quantity and date. Overdue, receiving and delivery risks use the confirmed date. Nothing is emailed by the app.
- **Removed:** Request shortfall on Orders; the Suggested requisitions page; the separate Procurement requests list (old links go to Buying, Requisitions; roles without prices see a price-free view at the same address); the old mark ordered and mark received actions.
- **Breadcrumbs:** every page shows one fixed path from its place in the menu (`components/Crumbs.jsx`).

## 9. Simpler buying flow, menus by role and AI help (30 Nov 2026)

Where this differs from earlier sections, this section counts.

- **Order page:** one progress line (Order, Material, Production, Dispatch, Delivered). Material lists only the missing parts, with what is being done and one button for the next step.
- **Shortage:** stock and parts on order go to the earliest due orders first, so the order page and Shortfalls show the same quantity.
- **Requisition:** four steps (Request, Approve, Order, Receive); only the chosen step is open. A request at or below the calculated quantity goes straight to purchasing. A larger or manual request is checked by another person.
- **Shortfalls:** part, date needed, orders affected, quantity to buy; the calculation is under Why.
- **Menus by role:**

| Role | Buying |
|---|---|
| Procurement, Purchase Manager | Buying menu |
| Admin | Buying menu, view only |
| Store Manager | Receiving menu only |
| Production | None; requests parts from an order or part page and follows the requisition without prices |
| Viewer | None |

- **Vendor inbox** (under Buying): add a vendor message; the assistant reads it, code checks the figures and matches the purchase order or enquiry, the app lists customer orders affected, and a person accepts. The assistant has no tools and changes nothing.
- **Follow-ups:** one button drafts every due reminder and late-delivery chaser. The buyer checks and sends each from their own mail. The assistant never approves or buys.

## 10. Dashboard look-ahead and Common parts menu (30 Nov 2026)

- **A period shows the position at its end:** stock on hand, plus purchase order quantities expected by then (confirmed date, else promised; late ones count), less what orders and planned batches due by then need (overdue and undated ones included). A requisition without a purchase order has no date and does not count. This drives Out, Low, In stock, Divisions and Needs attention.
- **Orders due:** shows the number due, overdue and short of parts for the period; the five listed are overdue first, then short, then by due date.
- **Open requisitions and In production** are marked "now"; they do not change with the period.
- **Common parts** is its own side-menu entry.
- **Division cards** follow the period: "N of M parts needed"; the gauge is the share of the units needed in the period that stock and expected deliveries cover (rounded down, a dash when nothing is needed), with Needed and Short units under it. Biggest shortages are the largest short quantities. This replaces the Division coverage rule in section 3. The Out, Low and OK bar counts all parts and adds up to the top cards.

## 11. One set of numbers (1 Dec 2026)

Where this differs from earlier sections, this section counts.

- **One calculation** (`services/planning.py`, incoming lines in `services/incoming.py`): short = needed by a date - on hand - requested - ordered, never below zero; buy = short plus what keeps the minimum, then the vendor's minimum order.
- **Requested** is on a requisition with no purchase order; it is expected one vendor lead time from today at the earliest. **Ordered** is on a purchase order and not arrived; expected on the confirmed date, else the promised date.
- **Standard date:** end of the month two after this one. The dashboard uses its own period and carries it to the part page. Shortfalls keeps its window choice.
- **Stock and incoming go to the earliest due need first.** Order lines show Needs, From stock, From incoming (flagged when it arrives after the due date) and Short. An order is Ready when its own share of stock covers every part.
- **Breakdown** shown the same way on the part page, Shortfalls and the buy window.
- **Common parts:** Needed by date, On hand, Requested, Ordered, Short (replaces Balance).
- **Orders due** on the dashboard counts "Parts not in time": short, or relying on incoming expected after the due date.
- **New request** counts only supply that open orders do not already need.
- **Demo data** is sized from the customer orders: minimum = use over a 14-day lead time plus 7 days of safety stock; most parts cover the next three months' orders; shortages mostly have buying under way.

## 12. Enquiry drafts, confirmations and quantity reasons (1 Dec 2026)

- The word "Agent" is not shown on any screen. A small **AI suggested** chip marks only wording AI produced. Calculated figures and rule-based suggestions never carry it.
- **Why this quantity** is always open on a requisition: orders need, less on hand and already coming, equals short; plus keeping the minimum, equals to buy; with the orders behind it. It is never put in a vendor email.
- **Enquiry drafts** table: vendor and email, subject, reply by, status, actions. A draft can be read, edited and saved; a saved change needs confirming again. Confirm, then Send (opens the default mail app), then Mark as sent. Only then is the vendor recorded as asked. A long message is copied for pasting. Download draft file is also offered.
- Up to three approved vendors, usual one first. AI words the draft when a provider is set and its figures check out; otherwise standard wording.
- **Replies** are recorded with the existing Record quote. When every vendor has answered, or the reply date has passed, a vendor is suggested by fixed rules (not AI). A person chooses; the Purchase Manager approves as before.
- One **action box** per requisition; the requisition list, order page and To do show the same status.
- **Automatic preparation** (Admin, profile menu): Trial (default; drafts shown, nothing can be confirmed), On, Off; pause; days to reply. Spending limits and negotiation rounds are left out until something uses them.
- Prepared in the background (`assist_runner.py`, every 20 s and after a change; `STORES_ASSIST_SECONDS=0` switches it off). Drafts and decisions are never edited.

## 13. The rest of the buying flow, and alternative parts (1 Dec 2026)

- **One table, Messages to vendors:** enquiry, counter-offer, reminder, delivery follow-up, purchase order and order-change message. Each is edited, confirmed, sent from the person's mail and marked as sent. Nothing is emailed by the app.
- **Counter-offers** (at most 2 rounds) are prepared where there is price evidence; other vendors' prices are never in the letter. **Reminders** when a reply date passes. **Follow-ups** when no delivery date is recorded in time or it is missed.
- **Full cost:** a quote may carry freight and tax; comparison, suggestion and the lowest-cost rule use it.
- **Split:** one part may be divided between vendors (a reason is needed); one purchase order per vendor. A split is suggested when no vendor covers the quantity.
- **Order changes and cancellations:** Procurement asks, the Purchase Manager approves, then the vendor message is confirmed and sent.
- **Customer due date:** Production or the Store Manager may move it, with a reason; history is kept.
- **The Purchase Manager still approves every purchase.** Spending limits for ordering without approval are not built.
- **Alternative parts (bought parts):** roles Engineer and Quality. Part specifications (same, at least, at most; mandatory) and datasheet text. A candidate meets, fails or is unknown; a failed mandatory one is rejected. A new alternative needs Engineering and Quality, for one product. One already approved is applied to a waiting order without asking when free supply gets it there in time; a person's undo is respected. Stock planning, order pages and batches follow the substitution. The AI only reads datasheets, and only values on their own "name: value" line are kept.

## 14. Market risks (1 Dec 2026)

- **Own side-menu entry** (Admin, Purchase Manager, Procurement, Store Manager). Real sources only; no seeded or made-up notices.
- **Watched parts:** up to 3. `MARKET_WATCH_PARTS` (part codes), else one each of copper, steel and nylon with something on order or needed. The material is guessed from the name ("Possible match") until Procurement or the Purchase Manager confirms it.
- **Free sources:** US Federal Register, UK Government news, India Press Information Bureau, World Trade Organization (official); GDELT news search (not official, trusted publishers only, `MARKET_WATCH_NEWS`). Only material words are sent. Only listed https sites are fetched.
- **Kept only when** one sentence of the source (or its headline) names both the material and a risk. The quote is copied from the source. AI may add a one-line summary, marked AI suggested.
- **Status** (worked out): official, supported by more than one publisher (copied headlines count once), single report, forecast, conflicting, unverified (news headline only).
- **Level:** High needs official or supported, source text, a confirmed material, and a notice that applies to `MARKET_HOME_COUNTRY`, the world, or is a news report. Without confirmation it is Possible. Everything else, including other countries' measures, is Watch only and raises no To do or warning.
- **Impact:** products, customer orders, open purchase orders, stock; money at stake = value on order plus value still to order at the last price. Extra cost is not estimated (no price series is connected). It never buys or contacts anyone.
- **Check:** daily while the server runs (`MARKET_WATCH_DAILY`) and Check now; each run records which sources failed.
