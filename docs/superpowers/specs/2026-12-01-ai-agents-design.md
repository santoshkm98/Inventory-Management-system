# Plan: two AI agents

On screen the word "Agent" is never shown; AI wording carries an "AI suggested" chip.

Date: 1 December 2026

1. **Procurement Negotiation and Decision Agent**
2. **Material Substitution and Alternative Sourcing Agent**

## 1. Aim and ground rules

- Both agents work inside the existing flow: order, shortage, enquiry, quotes, decision, purchase order, receive, produce, deliver. No second buying flow.
- The agent does the thinking and the preparation, and moves each case forward by itself until it needs a person.
- **Nothing goes to a supplier until a person has confirmed it.** This is enforced by the app, not left to the AI: the agent has no "send" tool, only "propose".
- **No email or supplier system is connected.** A person sends each confirmed message from their own mail, and a person enters each reply.
- Normal code works out quantities, dates, costs and limits. AI reads documents, chooses the next step from a fixed list, writes messages and explains.
- Existing menus, pages, dashboard and graphs stay. This only adds.

## 2. Where the agent asks a person

### Must confirm
| # | Moment | Who | What they see | If they say no |
|---|---|---|---|---|
| C1 | Enquiries to suppliers | Procurement | Suppliers picked and why, each message, reply-by date | Change suppliers or text; agent redoes it |
| C2 | Each counter-offer (every round) | Procurement | Their offer, what we ask, the evidence for it, the message | Edit, or skip negotiation |
| C3 | Reminder or delivery follow-up | Procurement | Message and why it is due | Dismiss |
| C4 | The supplier choice and purchase order | Procurement; also Purchase Manager above the limit | Offers side by side, recommendation, risks, order letter | Pick another offer with a reason, or send back |
| C5 | Any change to an order already sent, or cancelling it | Procurement, then Purchase Manager | What changes and the effect on orders | Order stays as it is |
| C6 | Buying more than the calculated quantity | Procurement | Calculated and proposed quantity, reason | Calculated quantity is used |
| C7 | A new alternative part | Engineering **and** Quality, each | Specifications side by side, evidence, unknowns | Candidate rejected, with the reason kept |
| C8 | Accepting a later date or a late customer order | Production or order owner | Orders affected and new dates | Agent keeps looking, or stays escalated |

### Does without asking (nothing leaves the company)
Opens a case; gathers stock, purchase and supplier history; raises a request for the calculated quantity; drafts messages; compares offers; sets urgency; creates tasks; replans when facts change; uses an alternative **already approved for that exact product and use** (any purchase of it still goes through C1 and C4).

### Never does
Sends anything; approves; pays; invents a supplier reply, date, count or inspection result; approves technical compatibility; changes a parts list without C7.

### How a confirmation works
- The person confirms the exact content shown. They can edit; figures in edited text are checked again.
- If a fact changes before it is sent (price, quantity, date, offer expired), the confirmation is cancelled and asked again.
- Silence is never a yes. Unanswered items stay **Waiting for you** and turn overdue.
- Similar items can be confirmed together (for example three enquiries), each one visible.
- Who confirmed, when and what exactly is kept and never edited.

## 3. Without email: sending and getting replies in

### Sending
Each supplier gets its own ready draft: **To** (the saved address), **Subject** (with our reference) and a neat message with only that supplier's parts, quantities, dates and terms. No other supplier's name or price appears.

1. **Read and edit:** the draft opens in a box where subject and message can be changed.
2. **Save:** keeps the changes. With no changes there is nothing to save.
3. **Confirm:** a person confirms the exact text. Editing after that asks for confirmation again.
4. **Send:** opens the computer's default mail app with the draft. The person sends it there.
5. **Mark as sent:** asks the date. Opening the mail app does not mark it sent.

**Long or short, Send always works and never blocks.** A short draft opens fully filled in. Mail links have a length limit in some mail programs, so for a long draft the app opens the mail app with To and Subject, copies the whole message at the same moment and shows "Press Ctrl+V to paste". **Download draft file** is also offered for desktop mail programs that open one with everything filled in.

Today's mail button leaves To empty; this fills it. A default mail app must be set up on the computer. Files cannot be attached automatically; the app lists what to attach. A supplier with no saved address shows Add email first. Each supplier has its own button.

The agent counts nothing as sent before Mark as sent. The app cannot check that it was really sent; it records who said so.

### Replies
- **Who:** Procurement. Purchase Manager can also enter them.
- **Where:** the requisition page, one row per supplier, button **Add reply**.
- **How:** upload the PDF or message, paste the text, or type it. Or choose **Declined** or **No reply**.
- **Checking:** with a document, the assistant fills the form (price, quantity, minimum order, delivery days, payment terms, valid until, freight, tax). Code checks each figure appears in the document. The person checks and presses **Save reply**.
- A typed reply with no document is marked **Typed, no document**.
- The original, the values, who entered them and when are kept. A correction is a new version.
- Reuses Read with assistant and Vendor inbox reading.

### Making sure replies are entered
The app cannot force it. It will: put "Enter reply from <supplier>" in To do once the enquiry is marked sent; show days waiting; turn it overdue after the reply-by date and notify Procurement, then the Purchase Manager a day later.

### When the agent starts again
At once when: a confirmation is given, a message is marked sent, or a reply is saved. It evaluates when every supplier has replied or declined, or the reply-by date has passed, or a person presses **Compare now**. A scheduled check catches passed dates. Progress is saved, so a restart continues without repeating a step.

Later, email or a supplier page can replace Mark as sent and Add reply without changing the rest.

## 4. Procurement Agent, step by step

| Step | Agent does | Person does |
|---|---|---|
| 1 Need | Finds the shortage, joins orders needing the same part, checks existing requests | - |
| 2 Suppliers | Picks approved suppliers; looks at past prices, delivery and rejections; drafts enquiries | **C1**, send, mark sent |
| 3 Replies | Waits; prepares reminders (**C3**) | Add reply |
| 4 Evaluate | Compares price, full cost, date, minimum order, payment terms, reliability | - |
| 5 Negotiate | Decides whether it is worth it; sets a target with evidence; drafts counter-offer | **C2**, send, add revised reply |
| 6 Decide | Recommends one offer and says why, including what it gave up | **C4** |
| 7 Order | Prepares the purchase order | Send, mark sent, enter supplier confirmation |
| 8 Follow | Watches the date, replans on delay or rejection | Receive and inspect |
| 9 Close | Closes when accepted goods cover the need | - |

Rules:
- At most 2 negotiation rounds per supplier (a setting). The first price offered is never counted as a saving target met; only the agreed offer counts.
- A target price is never claimed as a saving. Saving = first quote less agreed offer, at full cost.
- One approved supplier (244 of 392 demo parts): it negotiates with that one and says no comparison was possible.
- No history: shown as "No history", not as good.
- Split between suppliers: Phase 3.

## 5. Substitution Agent, step by step

**Starts when** buying cannot meet the date, the part is discontinued, the price rises past a set percentage, or inspection rejects it. A person can also start it.

**Scope first:** bought parts, counted in pieces. Plastic material grades come later.

| Step | Agent does | Person does |
|---|---|---|
| 1 Understand | Collects the part's specifications, which are mandatory, drawings, products using it | - |
| 2 Approved first | Looks for an alternative already approved for that product and use | - |
| 3 Candidates | Otherwise searches parts and documents | - |
| 4 Check | Compares each specification: meets, fails or **unknown**. A failed mandatory one rejects. Unknown is never treated as meets | - |
| 5 History and supply | Past use, rejections, stock, suppliers, price, date | - |
| 6 Proposal | Evidence, cost, date, risks, tests still needed | **C7** Engineering and Quality |
| 7 Apply | Applies the approval to the stated product, orders and dates; buying goes to the Procurement Agent | **C1**, **C4** |

- No candidate with enough evidence: it says so and escalates.
- The AI never decides that two parts are interchangeable.

## 6. The two together
One **case** per shortage. Both agents add options to it, so the same need is never bought twice. When both have options, the case shows them side by side: arrives, full cost, orders saved, approvals still needed. An alternative awaiting C7 is shown as **not usable yet**.

## 7. Screens: inside the existing pages

No major redesign, nothing removed or renamed, and **no new menu**. The existing **requisition page is the agent's case page** (this replaces the separate Agents menu and case page proposed earlier). Same colours, tables and four steps: Request, Approve, Order, Receive.

### One action box, the same everywhere
It sits under the page title. It says what is needed, why, who must act and the buttons. Only the most urgent action is open; any others are counted ("2 more waiting"). Nothing waiting means no box, only the status line.

```text
WAITING FOR YOU · Procurement                    Need by 9 Dec
Send enquiries to 3 suppliers
Locking pin S10 · 1,266 pcs · for 2 orders        Why ▾
[Review and confirm]
```

Status words, the same on every page: **Agent working, Waiting for you, Ready to send, Waiting for reply, Stuck, Done**. Each waiting status names who.

### Where each confirmation appears
| Point | Existing page and step | Shown there |
|---|---|---|
| C1 Enquiries | Requisition, Approve | Supplier rows: why picked, status, Open email, Mark as sent, Add reply |
| C2 Counter-offer | Requisition, Approve | Their price, our ask, evidence, round 1 or 2 |
| C3 Reminder or follow-up | Requisition, Approve or Receive | In that supplier's or order's row |
| C4 Choice and order | Requisition, Approve; managers also in the existing Approvals tab | Offers side by side, recommendation, reason |
| C5 Change or cancel | Requisition, Order | Before and after, orders affected |
| C6 Extra quantity | Requisition, Request | Calculated and proposed |
| C7 Alternative part | Requisition panel "Alternative part"; Engineering and Quality in the Approvals tab | Specifications side by side: meets, fails, unknown |
| C8 Later date | Order page | New date and why |

Also, using what exists: **To do** lists everything waiting for you and opens the right step; the **Requisitions list** shows the status words; **Order page** shows one line such as "Waiting for supplier replies · REQ-1100"; **agent activity** is a closed section at the bottom of the requisition; **agent settings** (limits, rounds, pause) are for Admin only.

Each new box is drawn and approved by you before its code is written. Only roles that can act see buttons; others see the status.

## 7A. Numbers: one meaning everywhere (built first)

### What is wrong today
One part, Clip M6, on a test copy of the demo data:

| Screen | Figure | What it really means |
|---|---|---|
| Dashboard division card, 30 days | Short 940 | Next 30 days; counts only quantities on purchase orders |
| Common parts | Balance -2,890 | Need in this month and the next two, less stock; ignores incoming |
| Shortfalls | Short 2,740 | Same three months, less 150 requested or ordered |
| Part page, Stock list | Needed 6,710 | All open orders and planned batches, any date |
| Shortfalls, dashboard button | Buy 9,650 | 2,740 short plus the 6,910 minimum |

Each can be explained, but the screens do not say it, so they look wrong. Also, a requisition with no purchase order counts as "on order" on some screens and not on others.

### Rules
1. **Fixed words:** On hand; Requested (no purchase order yet); Ordered (purchase order, not yet arrived); Needed (by a date); Short (needed less what is available by that date); Minimum; Buy (short, plus filling the minimum, rounded to the supplier's minimum order).
2. **Every Needed and Short states its date**, for example "Needed by 28 Feb". "All open orders" is said when that is meant.
3. **One standard period:** this month and the next two, on Stock, part page, Common parts, Shortfalls and requisitions. The order page is that order only. The dashboard and Shortfalls keep their period selectors, and the date is always shown.
4. **One calculation** in one place; screens and agents read it. Pages and the AI do no sums of their own.
5. **Click keeps the number:** opening a figure shows the same figure, with the same period, and rows that add up to it.
6. **Same breakdown everywhere** under "Why":
   `Needed by 28 Feb 2,890 - on hand 0 - requested or ordered 150 = short 2,740; + minimum 6,910 = buy 9,650`
7. Incoming is shown as Requested and Ordered separately; any figure that counts one or both says so.

### Done when
A check across every screen with a quantity finds no figure with the same name and period that differs, and every clicked figure adds up. So far only a few parts on some screens have been compared.

## 8. What must be added

**Shared:** separate Requested, Ordered, Confirmed and Accepted supply (today a request with no purchase order can count as on order); cases, steps, confirmations and an activity log; background runner; limits per order and per day; pause for all or one case; no duplicate actions after restart; **trial mode** that records what it would do.

**Procurement:** optional freight and tax on quotes; quote documents kept; supplier history view; demo data with some late and rejected deliveries (there are no rejections today); later, one part split across suppliers.

**Substitution:** part specifications (name, value, unit, mandatory); drawing and datasheet upload (PDFs with selectable text); approved-alternative records (part, alternative, product, conditions, dates, approvers); **Engineering** and **Quality** roles. Demo data for these will be made up and marked so.

**AI service:** uses your configured provider and key. If it is unavailable the case waits and says why; entering and confirming still work.

## 9. Build phases
Each phase ends with something you can try. A copy of the app is saved before each one. Tests are written only if you ask.

| Phase | Builds | You can try |
|---|---|---|
| 0A Numbers (**built 1 Dec 2026**) | Section 7A on all screens | Follow one part from dashboard to order with matching figures |
| 0B Foundation (**built 1 Dec 2026**; limits later) | Cases, confirmations, log, runner, limits, pause, action box on the requisition page | A shortage shows its status, evidence and what is waiting |
| 1 Ask and compare (**built 1 Dec 2026**) | Steps 1 to 4, sending and replies | Confirm enquiries, mark sent, add replies, see the comparison |
| 2 Negotiate and order (**built 1 Dec 2026**) | Steps 5 to 9 | One shortage taken to accepted goods |
| 3 Split orders (**built 1 Dec 2026**) | One part across suppliers | A split recommendation |
| 4 Substitution data (**built 1 Dec 2026**) | Specifications, documents, approvals, two roles | Enter and approve an alternative |
| 5 Substitution Agent (**built 1 Dec 2026**) | Steps 1 to 7 and the joint view | Aim: a delayed part compared with an approved alternative |

## 10. How we know it works
- One demo shortage goes from order to accepted goods, with each C-point stopping the agent.
- Trying to pass a C-point without confirming is refused by the app.
- Restarting in the middle repeats nothing.
- Every number on a requisition traces to a record or document, and section 7A holds.
- Measure per case: staff minutes, confirmations asked, escalations, wrong recommendations.

## 11. Limits to expect
- Without email, people still send messages and enter replies. The saving is in finding, checking, comparing, negotiating strategy, drafting and following up. It is not yet measured.
- It is only as right as the stock, dates and replies entered.
- "Production ready" also needs secure hosting, backups and monitoring, to be planned before real use.

## 12. Not in this plan
Email sending or reading, supplier portal, several warehouses, plastic grade substitution, production capacity planning, payments.

## 13. To confirm before building
1. **C4:** until you say otherwise, today's rule stays: the Purchase Manager approves every purchase, then Procurement confirms and sends. One Procurement confirmation below a limit can be switched on later.
2. **Limits:** proposed Rs 1,00,000 per order (the app's current direct-buy limit); you give the daily figure.
3. **Already-approved alternative:** applied without asking, as listed in section 2.
