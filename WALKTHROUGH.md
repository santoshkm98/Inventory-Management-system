# Stores & Requests: the full guide

Part 1 is what the app is. Part 2 is how to start it. Part 3 explains the data and numbers. Part 4 says where to go. Part 5 is the flow to follow, role by role (two ready-made test stories with exact figures are in [SCENARIOS.md](SCENARIOS.md)). Part 6 is where AI is used.

---

## Part 1. What the application is

A stores and purchasing system for a manufacturer with four divisions (AF9 Accessories Assembly, Kit Assembly, RHD / RHE Assembly, Plastic Parts). It answers:

1. **What do we have?** Stock, Item page.
2. **What will we run short of?** Dashboard, Stock forecast, Orders received.
3. **How do we buy it properly, with the right people approving?** Buying.
4. **Is each supplier any good?** Supplier performance.

Rules that make it trustworthy (say these to your audience):

- **Stock is never typed in.** It is the sum of every receipt, issue and adjustment (the stock ledger). It cannot drift.
- **Nothing is deleted or edited.** History tables are append-only. A correction is a new row.
- **Computed, not stored.** Status, cover, days left, stage, totals and flags are worked out on the spot from the records.
- **People decide.** Nothing is approved, awarded, ordered or sent automatically. Every decision has a name and a time.
- **All data here is synthetic.** Fictional people, vendors and customers. Times are IST.

---

## Part 2. Step 0: start the application

```bash
cd backend
.venv\Scripts\python tasks.py seed --fresh --demo
.venv\Scripts\uvicorn app.main:app --reload
```
```bash
cd frontend
npm run dev
```

The seed builds a realistic plant: about 390 parts, six months of stock history, customer orders, batches, vendors, quotes, awards, purchase orders and receipts at every stage. The terminal prints the users. All share the demo password `stores-demo-2026`.

| User | Email | Role | In one line |
|---|---|---|---|
| Casey Brooks | casey.brooks@example.test | Admin | Sees everything, acts on no purchasing step, manages users |
| Alex Morgan | alex.morgan@example.test | Store Manager | Raises requisitions, receives goods, adjusts stock, sets minimum levels |
| Sam Rivera | sam.rivera@example.test | Procurement | The buyer: asks vendors, quotes, awards, issues POs |
| Morgan Ellis | morgan.ellis@example.test | Purchase Manager | Approves or rejects every award |
| Jamie Lee | jamie.lee@example.test | Production | Batches, scrap, can raise requisitions |
| Riley Chen | riley.chen@example.test | Viewer | Read-only, no prices |

AI buttons need a provider key in `backend/.env` (Groq or Cohere in test mode). Without one they say "The assistant is not set up" and everything else still works. Never put keys anywhere else.

---

## Part 3. The data and how every number is worked out

### 3.1 The things in the system

| Thing | What it is | Examples in the demo |
|---|---|---|
| **Part (item)** | Anything stocked. Has a code, name, division, vendor, unit and a minimum level. Four types: **Finished goods**, **Sub-assembly** (made in-house), **Raw material**, **Consumable** (labels, bags, grease). | Fixed contact N/C S10, Clip M3, Weight label S40 |
| **Product and bill of materials (BOM)** | A finished product and the parts and quantity per unit it needs. Sub-assemblies have their own BOM. | A starter kit uses screws, washers, a bag, a label |
| **Customer order** | A customer wants N units of a product by a date. It drives how much of each part is needed. | ORD-3107 for a customer, due in 10 days |
| **Batch** | A production run of a product. Starting it issues the parts from stock. | B-10, in production |
| **Requisition (request)** | A request to buy parts. Raised by a person. Has lines (part and quantity). | REQ-1102 |
| **Vendor (supplier)** | Who we buy from. A part has one preferred vendor and sometimes approved alternates, with lead time and MOQ. | Cobalt Precision, Quarry Metals |
| **RFQ and quote** | We ask a vendor for a price. The vendor's answer: price, quantity, lead time, MOQ, terms, validity. | Quote: Rs 1.85, 7 days |
| **Award** | The buyer's choice of vendor per part, sent for approval. | Total Rs 592.50 |
| **Purchase order (PO)** | One per vendor, issued from an approved award. | PO-5099 |
| **Goods receipt** | What arrived against a PO line: accepted (goes into stock) and rejected (does not). | 130 accepted, 20 rejected |
| **Stock ledger** | Every movement of every part: opening, receipt, issue, adjustment. | Issued 500 to batch B-10 |
| **Price history** | Every price we paid or were quoted, over time. | Rs 1.50 on 24 Nov |

### 3.2 How the numbers are worked out

| Number | Meaning | How it is worked out |
|---|---|---|
| **On hand** | Units in stock now | Sum of all ledger rows for the part |
| **Minimum level** | The least we want to hold | Set per part; changes are logged with a reason |
| **Status** | Out, Low or OK | **Out** when on hand is 0 or less. **Low** when under the minimum. Otherwise **OK** |
| **Needed** | Units open orders and planned batches still need | From customer orders and planned batches |
| **On order** | Units on requisitions not yet received | Requisition lines, less what has arrived against POs |
| **Daily use and days left** | How fast it is being used | Units issued over recent days; days left is on hand divided by daily use |
| **Requirement** | What the plant needs this month | Open orders and planned batches by due month, through the BOM |
| **Cover (months)** | How many months stock lasts | On hand against the requirement over the next three months |
| **Outlook (forecast)** | Shortage, Reorder, OK per part | Month by month: opening stock plus arrivals minus demand. Demand a month cannot meet is "unmet" |
| **Dashboard Out/Low (period)** | What each part will be at the end of the chosen period | On hand plus on order, less this month's requirement spread over those days, against the minimum |
| **Stage of a requisition** | Where buying has reached | From the records: Need check, To quote, Quoting, To award, Awaiting approval, To order, On order, Part received, Received |
| **Vendor on-time %** | Reliability | Received on or before the promised date |
| **Reject %** | Quality | Parts scrapped in batches against parts used |
| **Price change** | Is the vendor getting dearer | First price against latest price per part, averaged |
| **Vendor flags** | **Late often**: on time under 80% over 3 or more deliveries and 2 or more days late on average. **Quality**: over 2% scrapped. **Price rising**: over 5% dearer on average | The thresholds are shown on hover. No hidden score |
| **Delivery risk** | A PO line to watch | Overdue, or promised after the part runs out |
| **Shortfall** | What to buy, and why | Orders and batches due in the window, less on hand and on order, plus the top-up to the minimum level |
| **Urgency** | How soon it must be bought | Line stop: short within 3 days. Urgent: too late to order at the normal lead time. Otherwise Normal |
| **Target price** | What a quote is compared with | The lowest of the last price paid and other vendors' quotes. In line means within 2% |
| **Demand forecast** | Likely future orders | Statistics on three years of past orders; yearly patterns need two full years |

---

## Part 4. Where to go

You land on the **Dashboard**. **To do**, top right on every page, lists only what is waiting for you, the most urgent first; click a line to go there. **Waiting or later** shows what you cannot act on yet. For the Admin it shows "Where things are waiting" (how many, at which step, waiting for which role) and no tasks.

| Menu | What it is for |
|---|---|
| **Dashboard** | The overview: what will be Out or Low in the next 7, 14, 30 or 60 days, orders due, incoming deliveries |
| **Orders** | Customer orders, whether parts cover them, the next step for each, and dispatch |
| **Buying** | Tabs in the order the work flows: **1. Shortfalls, 2. Requisitions, 3. Approvals, 4. Receiving**, then **Budgets** |
| **Production** | Batches: create, start (issues parts), complete, record scrap |
| **Stock** | Tabs: **Parts, Finished goods** (made, dispatched, in stock, waiting to go) |
| **Common parts** | Parts used by more than one division |
| **Stock forecast** | Tabs: **Stock outlook** (what confirmed orders will use month by month) and **Expected demand** (what is likely to be ordered) |
| **Suppliers** | On time, scrap, goods rejected on receipt, price change. Click **View details** |

Every requisition and order shows a **Next step** line: what happens now and who does it.

- **1. Shortfalls:** for this month or the next two or three months: each order that needs a part, what stock and open orders cover, what is short, the minimum stock top-up, the quantity to buy and the urgency. Plain calculation, no AI.
- **2. Requisitions:** all requisitions by stage. Open one for: why it is needed, quotes, comparison, negotiation, award, purchase orders, receipts and history.
- **3. Approvals:** awards for the Purchase Manager.
- **4. Receiving:** deliveries still to come and delivery risks.
- **Expected demand:** customers who order in the same month each year, a forecast per product with how far off it was in testing, and extra parts you may choose to buy ahead.

Requisition stages: **Need check, To quote, Quoting, To award, Awaiting approval, To order, On order, Part received, Received** (or Rejected, Cancelled).

---

## Part 5. The flow to follow: Order, Purchase, Receive, Produce, Dispatch

Sign out between users. Which parts and numbers you see depends on the seed.

### Step 1. Casey (Admin): look, do not act
1. **To do:** where things are waiting. Click a line to open the list.
2. **Dashboard:** switch This week, 14, 30 and 60 days. Each section's title says the period.
3. Open any requisition. Check: you can read it and there is no buying button.

### Step 2. Alex (Store Manager): order and shortage
1. **Orders.** Open an order that is Short. Check the **Next step** line and the stock cover table.
2. **Buying, 1. Shortfalls.** Click **Why** on a part: every order behind it, with the minimum top-up shown apart.
3. Tick one or two parts, change a quantity if needed, and click **Raise requisition**. Check: it is at **Need check** with an urgency.
4. **Stock forecast, Expected demand:** Expected orders (Harbor Electric in December and January), Products (History shows the busy months), Parts to buy ahead (your choice; marked as forecast).

### Step 3. Sam (Procurement): check the need and ask vendors
1. **To do**, open that requisition. Read **Why this is needed**. Click **Verify need** (or **Send back** with a reason). Sam cannot check a requisition Sam raised; Morgan does.
2. **Who to ask**, then **Ask these vendors** (or **Ask a vendor**).
3. **Email** on a vendor: **Open in mail app** or copy, send it yourself, then **Mark as sent**.

### Step 4. Sam: quotes
1. **Record quote.** Upload the vendor's `.eml` or `.txt` file, or paste for example: `We can offer <part name> at Rs 4.75 per piece. Delivery in 3 weeks. MOQ 200. Payment 45 days from invoice.`
2. **Read with assistant.** Check every figure, then **Save quote**.
3. If a second vendor was asked, record their quote at a different price.

### Step 5. Sam: negotiate and send for approval
1. **Negotiation** panel: each quote against the target price (the lower of the last price paid and the other quotes).
2. Where it says **Counter-offer**: **Draft counter-offer**, open or copy the letter, send it, **Mark as sent**.
3. **Record the vendor's reply** with a lower price. Check: how far they moved and the next move (counter, accept, or stop and decide).
4. In **Comparison** pick a vendor per part (a reason is needed if it is not the lowest) and click **Send for approval**.

### Step 6. Morgan (Purchase Manager): budget and approve
0. **Buying, Budgets.** Check each division's budget, committed and left. Change one and **Save**. On an award that goes over budget, check that **Approve** is refused until you give a reason.
1. **To do**, or **Buying, 3. Approvals**. **Reject** once with a reason: it returns to Sam's list as "The award was sent back".
2. Sam sends it again. **Approve**.

### Step 7. Sam: purchase order
**Issue purchase orders** and set the promised dates. Check: one PO per vendor; the stage is **On order**. When a delivery is overdue, Sam's To do shows **Chase** (the email is drafted; you send it).

### Step 8. Alex: receive and inspect
**Buying, 4. Receiving.** Click **Receive**: accept part and reject a few with a reason. Check: **Part received**, and stock rose only by the accepted quantity. Receive the rest.

### Step 9. Jamie (Production): produce
1. Open an order marked **Ready to build** (To do lists those due within 14 days) and click **Create batch**.
2. **Production:** **Start** (parts are issued), then **Complete**, recording scrap with a reason.

### Step 10. Alex: dispatch
**To do**, or **Orders**, tab **Ready to dispatch**. Enter quantity, date, transporter and docket number. Send part first: the order stays open. Send the rest: **Dispatched and closed**. Anything sent after the due date is marked late. On each lot click **Confirm delivery** (date, who received it): the order shows **Delivered** or **Delivered late**. **Finished goods** shows the stock fall by what left.

### Step 10b. Alex: load past orders
**Stock forecast, Expected demand**, **Load past orders**. Download the template, add a few lines for months you do not have yet, and load it. Check: one bad line rejects the whole file with its line number.

### Step 11. Urgent work
On a requisition, click **Change urgency**, choose Urgent or Line stop and give a reason. Check: it moves to the top of To do and the requisition list. It never skips the need check or the approval.

### Step 12. Riley (Viewer), then Casey
Riley: nothing to do, and no prices. Casey: **Buying, 2. Requisitions** shows the assistant activity log; **Suppliers** shows the vendor's delivery.

---

## Part 6. Where AI is used (and where it is not)

**Code does every number. AI reads and words things. A person decides and sends.**

| Where | What the AI does |
|---|---|
| **Read with assistant** | Fills a quote from the vendor's pasted or uploaded text, only with figures the text shows; warns about suspicious text or odd prices |
| **Draft counter-offer** | Words the letter from our own figures; never names or quotes another vendor; a standard letter is used if it cannot |
| **Remind and Chase** | Drafts the reminder or the late-delivery email |
| **Ask Stores** | Answers questions with read-only tools and links to the pages |

**Not AI:** shortfalls, the demand forecast (statistics), who to ask, the target price and next negotiation move, urgency, stages, To do and approvals. The app sends no mail to vendors.

---

## Part 7. Say these honestly

- All data is synthetic, including three years of order history, so the forecast looks more reliable than it would on real data.
- The AI was tried on Cohere (trial key). Groq and Anthropic are untried. A person checks every draft.
- PDF quotations are read only when the text can be selected; scanned pages are never read.
- No invoices or payment. Budgets compare and ask for a reason; they are not an accounting system.
- When loading past orders, a month left out is read as no orders that month.
- Ask Stores answers about the forecast, dispatches and budgets; these were not tried with a real model.
