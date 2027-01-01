# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Support Ticket Assistant: final project, AI developers course (HUJI). Solo (Idan). Submission due 2027-01-10.
A support agent pastes a ticket about the FICTIONAL ArteriQ cath lab imaging software; the app returns category, urgency and a draft answer grounded in the manuals with page citations, plus a team manager dashboard.
Spec: docs/PRD.md. Dashboard spec: docs/DASHBOARD_SPEC.md (Hebrew). Decisions: docs/wiki/decisions.md.

## Rules
1. Always plan before you change code. Show the plan, then execute. Plan with the stronger model and execute with the faster one: in Claude Code, run `/model opusplan` (a CLAUDE.md line cannot switch the model by itself).
2. After each change: an end-to-end check (frontend -> /tickets), a regression run of the full test suite (below), and edge cases (empty text, very long text, Hebrew, English, a question the manuals don't cover).
3. Run the /security-review skill at every stage. API keys only in env vars, never in code or commits.
4. Git: the project lives in the GitHub repo with two long-lived branches, `main` and `dev`. Every new feature gets its own branch from `dev` and merges back into `dev`. Once a feature branch is merged into `dev`, delete it (locally and on GitHub). Nothing ever goes into `main` without an explicit instruction from Idan. Commit after each finished piece of code.
5. Project memory (the Obsidian-style second memory) lives in docs/wiki/: after every stage of code, update docs/wiki/log.md, and the relevant page (architecture, database, decisions, evaluation).
6. For a separate kind of work (UI, infrastructure, evaluation) use a sub-agent.

## Commands
```bash
# backend (Python 3.12, FastAPI)
cd backend && pip install -r requirements.txt
GEMINI_API_KEY= DATABASE_URL= python -m pytest -q                                   # full suite, offline
GEMINI_API_KEY= DATABASE_URL= python -m pytest -q tests/test_sla.py::test_targets_match_the_spec
uvicorn app.main:app --reload --port 8000

# frontend (static, no build step)
cd frontend && python -m http.server 5500                                 # http://localhost:5500

# knowledge base: run after ANY change in data/ (never edit the generated files by hand)
pip install -r scripts/requirements.txt && python scripts/build_kb.py

# evaluation (results go in docs/wiki/evaluation.md)
python scripts/eval.py --keyword-baseline                                 # retrieval only, no key
GEMINI_API_KEY=... python scripts/eval.py --local [--set holdout] [--judge] [--only T04,T17] [--md FILE]
python scripts/eval.py --from-log logs.txt --set holdout                  # score ANALYSIS_JSON lines a deployed backend logged
```
- The tests assume no model and no database. `app/main.py` calls `load_dotenv()` at import, so a filled `backend/.env` makes the tests call Gemini and fail. The empty `GEMINI_API_KEY=` / `DATABASE_URL=` prefix prevents that (dotenv never overrides a variable that is already set).
- `tests/test_db.py` Postgres tests are skipped unless `TEST_DATABASE_URL` points at a Postgres where schemas can be created.
- `FAKE_MODEL=1` (with no key) runs the app with the deterministic `FakeProvider` in `app/llm.py`.

## Architecture
Two Railway services, each built only from its own folder (`/backend`, `/frontend`), in two environments, `dev` and `main` (branch = environment). That is why `build_kb.py` copies what each service needs out of `data/`.

- `backend/app/main.py` builds everything at import: the provider (`llm.get_provider()`), the RAG `Pipeline` and the `TicketStore`. On start, background threads warm the embedding index and, behind env flags, analyze tickets.
- `rag.py`, per ticket: classify (one Gemini JSON call: facts, category, English search query; urgency is computed in code from the facts by the guide's severity table, `urgency_from_facts`) -> hybrid retrieval (Gemini embeddings in a numpy array + BM25 from `kb.py`, merged with RRF, top 6) -> answer (one call that sees only those chunks and marks `[cN]`; the server turns markers into doc + page from chunk metadata, never from model text). `_second_look` re-asks when the draft says "not in docs" although relevant passages were retrieved. `clinical_question` skips the answer call.
- `llm.py`: Gemini over REST with httpx (no SDK), fallback model on 503, pacing, a daily call cap (`MAX_MODEL_CALLS_PER_DAY`).
- `kb.py`: BM25 over `app/kb/chunks.json`, with a small Hebrew-to-English glossary (manuals are English, tickets Hebrew or English).
- `tickets.py`: Pydantic models and `TicketStore` (agents are a fictional registry in `admin.py`, editable in the admin screen, no login): every read comes from memory, every change is written through to Postgres (`db.py`) when `DATABASE_URL` is set. An empty DB gets the 20 sample tickets. DB unreachable on start -> memory only, and `/health` shows `"storage": "memory"`.
- `dashboard.py` + `sla.py`: `Filters` is shared by `GET /tickets` and `GET /dashboard`, so every dashboard number has a matching inbox list (each number carries the exact inbox query; `tests/test_drill.py` checks the counts match). The SLA clock runs 24/7 and pauses while the status is `pending`; time spent resolved before a reopen is not counted; days follow Asia/Jerusalem.
- `demo.py`: ~400 fixed-seed demo tickets (ids `D001`...), `demo=True`, never sent to the model. Seeded only when `SEED_DEMO_TICKETS=1`; on every start the whole demo history is shifted so its newest activity is now.
- `frontend/app.js`: one-file SPA in plain JS, Hebrew RTL UI, hash routes (`#/inbox`, `#/ticket/<id>`, `#/new`, `#/kb`, `#/dashboard`, `#/team`, `#/admin`). After any change to `app.js` or `style.css`, bump its `?v=` in `index.html`, or phones keep the old file. `config.js` holds `API_URL`; in the cloud the frontend Dockerfile regenerates it from the `API_URL` service variable.

Statuses: `new, open, pending, escalated, resolved`. Categories (8): `CATEGORIES` in `tickets.py`.

## Data and database
- `data/manuals/`: the knowledge base (md source + PDF; text comes from the md, page numbers from the PDF). `data/tickets/sample_tickets.json` (T01-T20) and `holdout_tickets.json` are the evaluation sets with expected answers. Those expected answers must never reach the app: `build_kb.py` strips them when it writes `backend/app/kb/seed_tickets.json`.
- Schema: `backend/db/schema.sql`, safe to re-run (`add column if not exists`), applied as a Supabase migration, never by the app. dev uses schema `dev`, main uses `public`. Add new columns to `dev` first and to `public` just before the merge, and before the new code starts, or its writes fail. Details: docs/wiki/database.md.
- Startup flags `ANALYZE_SEEDS_ON_START` (`1` or `force`), `ANALYZE_HOLDOUT_ON_START`, `ANALYZE_FRESH_ON_START` and `CLASSIFY_COMPLAINTS_ON_START` cost model calls and rerun on every restart while on: set them back to `0` right after a deliberate run. They start only after the index warm-up. Full env var table: docs/wiki/architecture.md.

## Hard rules for the answers
- Answer only from retrieved manual chunks. If nothing relevant is retrieved, say so and suggest escalation. Never invent steps.
- Every answer cites doc + page.
- Answer in the ticket's language. No English sentences inside a Hebrew reply.
- No data from Idan's workplace, ever. All people, sites, phones and emails are fictional (.example domains).
- Clinical questions (what a measurement means for a patient, treatment) are never answered: category clinical_question, reply that it goes to the treating physician.
