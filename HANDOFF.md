# Handoff note: Stock & Requests POC

## 1. Goal
A stores and procurement POC for a manufacturer. It shows stock status, forecast cover, procurement requests and received orders across four divisions: AF9 Accessories Assembly, Kit Assembly, RHD / RHE Assembly and Plastic Parts. All data is synthetic, shaped like the client's Excel files. No real client names go into code, tests or docs.

## 2. Stack and key files
- React 19 + Vite 8 in `frontend/`, FastAPI + SQLAlchemy + SQLite + JWT in `backend/`.
- Read first: `SPEC.md`, `DESIGN.md` ("The Stockroom Daybook"), `PROGRESS.md`, `CLAUDE.md`.
- Backend:
  - `app/services/` holds `forecast.py`, `forecast_views.py`, `movement.py`, `most_used.py`, `stock.py` and `dashboard.py`.
  - `app/routers/`, `app/importer.py`, `app/demo_catalogue.py` and `app/seed.py`.
  - `tasks.py` runs `seed [--fresh] [--demo] [--from-excel <folder>]`.
- Frontend:
  - `src/pages/` holds Dashboard, Stock, Forecast, CommonParts and the rest.
  - `src/components/Visuals.jsx` and `MostUsed.jsx`, `src/lib/visuals.js` and `src/styles.css`.

## 3. Done
- Backend steps 1–5b and the frontend (step 6) are built.
- Step 7 is built: four divisions, Stock master with types, Procurement requests, Forecast, Common parts, an Excel importer and an invented demo catalogue.
- Visuals are built and checked in the browser at 1440 and 375px:
  - division gauges
  - "vs last week" on the Out and Low cards (tick bars removed as duplicates)
  - a Stock movement list (last 8 weeks, numbers always visible)
  - a Forecast heatmap
  - a "Most used" view on Stock master
- Frontend tests (72) and the build pass. Ruff is clean. SPEC.md and PROGRESS.md are updated.

## 4. In progress when we stopped
Nothing is half-edited. The visuals work is finished. The backend tests for it, `tests/test_visuals_api.py` (40 tests), have not been run.

## 5. Decisions and why
- Real parts with invented stock levels. Out and Low shares per division follow the reference dashboard.
- No "Component" type. The Procurement List and RM Calculator pages are not built.
- Forecast and Orders received stay separate.
- The default seed builds an invented catalogue, because the user did not want their Excel in the project.
- Computed, never stored: on hand, status, cover, requirement and last-week counts.
- The stock-flow ribbon reference was skipped as decoration.
- All times are in IST.

## 6. Known issues
- The user's last pytest run was 971 passed, 1 failed. I fixed that test by adding `empty_db`, but it hasn't been re-run.
- The Forecast heatmap truncates the long division label ("AF9 Accessories Asse…"). It is cosmetic, and I haven't changed it.
- I didn't check the dark theme or the 768 and 1024 widths for the new visuals.
- A scratch API (port 8000, scratch DB) and the Vite dev server (5173) may still be running. Stray node processes can be left.
- Open question to the user: keep or drop the parts-per-assembly (BOM) lists. They turn assembly forecasts into per-part requirements and find common parts. Recommended: keep.

## 7. Next steps
1. The user runs `cd backend`, then `.venv\Scripts\python tasks.py test`, and pastes any failures.
2. Fix any failures test-first.
3. Get the BOM answer. If "drop", enter forecasts per part per division and update SPEC.
4. Check the dark theme and the 768 and 1024 widths for the new visuals.
5. Do the user's screen review, then fix their feedback.

## 8. Preferences
- Follow TDD. Write tests first and give the pytest commands. The user runs them, not me.
- Read SPEC.md before feature work and ask if anything is ambiguous.
- Do only what's asked, with no extra restyling or additions.
- Edit existing code in place and don't append override rules.
- Show changes as exact find/replace snippets with file and location. Give the full file if there are many changes.
- UI: sleek, restrained palette, minimal copy and no helper text. Colour means state only. Get design approved before UI code.
- Use fictional names only, and show times in IST.
- Done means it works in the browser, tests pass and PROGRESS.md is updated.
- Bash heredocs with quotes fail here. Use the Write tool or Python edit scripts.
