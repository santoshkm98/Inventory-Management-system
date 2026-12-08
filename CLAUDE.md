# Stock & Requests POC

## Stack
React (Vite) + FastAPI + SQLite + JWT auth. Synthetic seed data shaped like the client's Excel files.

## Rules
- Read SPEC.md before any feature work. If something is ambiguous, ask.
- Do only what I ask. No extra restyling or additions.
- Edit existing code in place. Don't append override rules.
- Show changes as exact find/replace snippets with the file and location.
  If a file has many changes, give the full file.
- UI: sleek, restrained palette. Minimal copy, no helper/explanatory text.
- Design is approved before UI code is written. See DESIGN.md.

## Commands
- Backend: `cd backend && uvicorn app.main:app --reload`
- Frontend: `cd frontend && npm run dev`
- Tests: `cd backend && pytest`

## Definition of done
Feature works in the browser, tests pass, PROGRESS.md updated.
