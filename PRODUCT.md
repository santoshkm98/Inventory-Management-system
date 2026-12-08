# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack
React (Vite) frontend, FastAPI backend, SQLite, JWT auth. Set in CLAUDE.md.

## Users
Store Manager, Production and Procurement staff at a Bengaluru manufacturing and assembly business, working on desktop at their desk or on the shop floor. They check stock, raise replenishment requests, track what is in production and receive goods. Admin manages users. Viewer is read-only. All roles see all divisions.

## Product Purpose
A proof of concept replacing Excel-based stock and procurement tracking with one shared place to see stock, low-stock status, requests and production batches. Success is a clear demo of the full loop: stock falls low, an alert fires, a request is raised, goods are received, stock rises.

## Positioning
Product requests net off existing stock, so only the shortfall is requested; items already in stock or already on open requests are never requested again. Low-stock and request events notify in-app and by email.

## Operating Context
Four divisions: AF9 Accessories Assembly, Kit Assembly, RHD / RHE Assembly and Plastic Parts. Stock is the sum of an append-only ledger of opening, receipt, issue and adjustment entries. Requests move Requested, Ordered, Received, or Cancelled, with no approval step. Production batches move Planned, In Production, Completed and issue items on start. Details are in SPEC.md.

## Capabilities and Constraints
- Capabilities and rules: SPEC.md. Approved design direction: DESIGN.md.
- Out of scope for the POC: the Procurement List page, the plastic raw material calculator, Excel import through the app, approvals, purchase orders, partial receipts, WhatsApp or SMS, finished-goods stock, product editing UI, fourth division.
- Desktop first, minimum width 1024.
- Visual direction beyond DESIGN.md is undecided.

## Brand Commitments
Neutral placeholder app name for the demo. No client logo or branding yet.

## Evidence on Hand
The default seed and the tests use invented data only. The demo may load real parts, vendors, customers, bills of materials and forecasts from the client's Excel files into the local database at seed time; stock, movements, requests, orders, batches and users are always invented. Real client names never go into code, tests or docs. No client logo, testimonials or proof assets exist; do not fabricate them.

## Product Principles
- Stock status is readable at a glance; the next action sits beside the problem.
- Never request what is already in stock or already on order.
- The ledger is the source of truth; history is never edited.
- Minimal copy; the interface shows state, not explanations.
- Keep the POC small; anything outside SPEC.md is a later decision.

## Accessibility & Inclusion
WCAG AA baseline: sufficient contrast, visible focus on all controls, full keyboard use. Status is never conveyed by colour alone; chips carry text.
