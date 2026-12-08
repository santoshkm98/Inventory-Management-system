# Test guide: the full buying flow and alternative parts

Tick each step. If something differs, note the screen, the number on the page (REQ, ORD, PO or part) and what you saw.

## Before you start
1. Fresh demo data is required (new tables, new roles). From `backend`: `.venv\Scripts\python tasks.py seed --fresh --demo`, then `.venv\Scripts\python tasks.py run`. In `frontend`: `npm run dev`.
2. Dates and quantities depend on the day you create the data. Use what your screens show.
3. Password for every demo user is on the sign-in page. All people and vendors are made up; do not send the demo emails to real addresses.

| Sign in as | Role |
|---|---|
| Casey Brooks | Admin |
| Sam Rivera | Procurement |
| Morgan Ellis | Purchase Manager |
| Alex Morgan | Store Manager |
| Jamie Lee | Production |
| Drew Parker | Engineer |
| Quinn Avery | Quality |
| Riley Chen | Viewer |

## A. Switch it on (Admin)
- [ ] Profile menu, **Automatic preparation**. It says Trial.
- [ ] As Sam, open a requisition at "To quote" while in Trial: drafts show, with no Confirm button.
- [ ] As Casey, choose **On** and save. Wait about 20 seconds.

## B. Ask vendors (Sam)
- [ ] **Buying, Shortfalls**: pick a part, **Raise requisition**.
- [ ] The page shows **Why this quantity** with the orders behind it.
- [ ] Within a few seconds **Messages to vendors** lists one enquiry per approved vendor (some parts have only one).
- [ ] **View and edit** one, change a line, **Save changes**, then **Confirm**.
- [ ] Edit it again and save: it asks to be confirmed again.
- [ ] **Send** opens your mail app with To, Subject and message. For a very long message it copies it: paste with Ctrl+V.
- [ ] **Mark as sent**. The vendor now appears under Quotes. No email contains stock levels or customer orders.

## C. Replies, comparison, negotiation (Sam)
- [ ] **Record quote** for each vendor. Enter freight and tax for one. The comparison shows **Full cost**.
- [ ] To see a split suggestion: let every vendor offer less than the full quantity.
- [ ] When all have replied, **Suggested vendor** appears and the comparison starts on that vendor.
- [ ] Quote above the last paid price (see the part page). A **Counter-offer** appears in Messages to vendors. It names no other vendor.
- [ ] Confirm, send, mark as sent. Record the revised quote with **Revise**.
- [ ] Reminder: after a reply date passes with no quote, a **Reminder** appears (needs the date to pass).

## D. Decide and order (Sam, then Morgan)
- [ ] Choose a vendor, or press **Split** and enter quantities that add up. A split or a dearer choice needs a reason.
- [ ] **Send for approval**. As Morgan, approve.
- [ ] As Sam, **Issue purchase orders**. A **Purchase order** message appears for each vendor. Confirm, send, mark as sent.
- [ ] Record the vendor's delivery date. If none is recorded after the reply days, or the date passes, a **Delivery follow-up** appears.
- [ ] **Change or cancel PO**: write what the vendor should read. As Morgan, approve. A message appears to confirm and send.
- [ ] As Alex, **Receiving**: receive goods, reject a few with a reason.

## E. Alternative parts
- [ ] As Casey the mode is On. As Drew, **Alternatives**, **All**: one approved record exists from the start (a Nut part in the demo data). Open **Evidence**.
- [ ] The order waiting for that part now shows **Used instead of** on its page. This was applied without asking because it was already approved for that product.
- [ ] A second record is **Waiting** (proposed automatically). As Drew, approve. It is still not usable.
- [ ] As Quinn, approve. It becomes Approved, and is used on waiting orders if free stock covers them.
- [ ] As Jamie or Sam, **Use the original again**. It stays on the original.
- [ ] As Drew, open a part in Stock: add a specification; **Add datasheet**, paste "Material grade: G2" lines, **Read specifications** (needs an AI key; values are marked AI suggested; check each, and type any it misses).
- [ ] **Propose** a candidate for a product. A part failing a mandatory specification cannot be proposed from the list.
- [ ] On a requisition for a short part: **Original or alternative** compares ready date and price.

## F. Dates and numbers
- [ ] As Jamie, open an order, **Change due date** with a reason. The history shows it.
- [ ] Pick one short part and follow it: dashboard, part page, Shortfalls, order page, requisition. The figures for the same date match.

## G. Roles
- [ ] Viewer sees no prices and no buying screens. Engineer and Quality see Alternatives, not Buying.
- [ ] The word "Agent" appears nowhere. **AI suggested** appears only on AI wording or AI-read values.

## Known limits
- Nothing is emailed by the app, and it cannot tell whether you really sent a message.
- Replies are typed or uploaded by a person.
- Rejected quantities count as delivered on the purchase order; the shortage then shows again in planning.
- Specifications in the demo are made up. A real part needs its own, entered by Engineering.
- Not included: reading a mailbox, a vendor portal, several warehouses, plastic material grades, production capacity, payments, spending limits for ordering without approval.
- The older automated tests were not updated and are expected to fail.

## H. Market risks (real sources; needs internet)
- [ ] As Sam, open **Market risks** in the side menu. Press **Check now** (about a minute).
- [ ] **Sources** lists each source as Read or Not read, with the reason. The news search is often rate-limited.
- [ ] **Watched parts** shows 2 or 3 parts with **Possible match**. To choose your own, add `MARKET_WATCH_PARTS=` with part codes to `backend/.env` and restart.
- [ ] Open a notice's **original source** and compare it with the quote shown.
- [ ] Other countries' measures show **Watch only** and add nothing to To do. Today's results may all be like this.
- [ ] **Confirm** a part's material. High risk appears only if a qualifying notice exists; none may exist.
- [ ] **Dismiss** needs a note; **Mark reviewed** moves it to Reviewed.

