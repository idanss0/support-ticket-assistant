# Support Ticket Assistant

> **בקצרה:** עוזר AI לנציגי תמיכה טכנית. הנציג פותח פנייה (בעברית או באנגלית) על תוכנת ניתוח דימות לחדרי צנתורים, והמערכת מחזירה נושא, דחיפות וטיוטת תשובה שנכתבה רק מתוך מדריכי התוכנה, עם מספר עמוד לכל טענה. שאלה קלינית לא נענית ומועברת לרופא, וכשהמדריכים לא עונים המערכת אומרת את זה ומבקשת את הפרטים החסרים. יש גם דשבורד למנהל הצוות עם SLA. התוכנה (ArteriQ) והמדריכים שלה בדיוניים, כדי שלא ייכנס לפרויקט שום מידע ממקום עבודה אמיתי. פרויקט גמר בקורס מפתחי AI, האוניברסיטה העברית. עידן נויאס.

**Live demo:** https://frontend-main-3ff4f949.up.railway.app

A support agent opens a ticket about ArteriQ Workstation, a cath lab imaging analysis product. The app classifies the ticket, finds the relevant passages in the product manuals, and drafts a reply in the ticket's language that cites a document and page for every statement. A team manager dashboard tracks volume, SLA and how useful the AI drafts were.

Final project, AI developers course, Hebrew University. Built solo by Idan Navias.

## Contents
- [Who it is for and what it does](#who-it-is-for-and-what-it-does)
- [Why the product is fictional](#why-the-product-is-fictional)
- [How the AI part works](#how-the-ai-part-works)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Run it locally](#run-it-locally)
- [Evaluation](#evaluation)
- [Known limits](#known-limits)
- [Project structure](#project-structure)
- [How it was built](#how-it-was-built)

## Who it is for and what it does

Tier 1 support agents at a medical imaging vendor get tickets from hospitals: images that don't arrive from the angiography system, license errors after a hardware change, a crash during a procedure, a calibration that fails. The answer is usually somewhere in a 17-page service guide or the release notes, and finding it takes time. The app puts a grounded first draft in front of the agent, and the agent decides what to send.

The interface is in Hebrew (RTL) and works on a phone and a desktop:

| Screen | What it does |
|---|---|
| Inbox (`#/inbox`) | All tickets with status, category, urgency, requester and assigned agent. Search, filters, sort, counter cards. |
| Ticket (`#/ticket/<id>`) | The AI classification (editable), the draft reply with page citations, a reply editor, "helpful / not helpful" feedback, escalation to Tier 2 with a reason, history, and related manual passages with "insert into reply". |
| New ticket (`#/new`) | Requester details and ticket text. While the agent types, matching manual passages appear, in case the answer is already there. |
| Knowledge base (`#/kb`) | Search the manuals, see the passage with section and page, open the full page or the PDF. |
| Dashboard (`#/dashboard`) | For the team manager: KPIs (open now, SLA met, time to first response, Tier 2 rate), opened vs resolved over time, breakdowns by urgency, category and hospital, an agent table, and an AI section (manual coverage, % helpful, routing accuracy). Every number opens the inbox filtered to exactly the tickets behind it. Spec: [docs/DASHBOARD_SPEC.md](docs/DASHBOARD_SPEC.md) (Hebrew). |

The live demo has about 400 generated demo tickets (ids `D001`...) spread over six months, so the dashboard has something to show. They are marked "demo", never go to the model, and a switch hides them.

## Why the product is fictional

The approved proposal planned to use public product manuals. There is no public manual of real cath lab software that includes troubleshooting (only FDA 510(k) summaries, brochures and DICOM conformance statements), and data from my own workplace was never an option. So the knowledge base is a fictional product, ArteriQ Workstation 4.2 by the fictional Northwind Cardio Imaging, written with AI help from public information only:

- `data/manuals/arteriq_user_and_service_guide.pdf`: User and Service Guide, 17 pages, with error codes (AQ-xxx), troubleshooting and a severity table.
- `data/manuals/arteriq_release_notes_4_2.pdf`: Release Notes, 5 pages, with known issues.

All people, hospitals, phone numbers and emails in the app are fictional too (`.example` domains, numbers that can't be real). See [docs/wiki/decisions.md](docs/wiki/decisions.md), section 1.

## How the AI part works

Every new ticket goes through three steps in `backend/app/rag.py`:

1. **Classify.** One Gemini call returns JSON with a fixed schema: one of 8 categories, an English search query (tickets are mostly Hebrew, the manuals are English), up to 3 manual sections that could explain the symptom, and facts about the ticket (impact: none / partial / blocked, is a procedure running, may measurements be wrong, does it need medical judgement). **Urgency is computed in code** from those facts, using the guide's severity table (section 12.2). When the model chose the level itself, it leaned one level too high.
2. **Retrieve.** Hybrid search over 113 chunks (one per manual section or table row, each with its PDF page): Gemini embeddings (`gemini-embedding-001`, cosine over a numpy array) plus BM25 keyword search on the English query and on the original text, merged with reciprocal rank fusion. The top 6 chunks go on, plus the sections triage picked. Keywords catch exact strings like `AQ-203`; embeddings catch paraphrases like "stuck" vs "freezes".
3. **Answer.** A second Gemini call sees only those passages, numbered `[c1]`, `[c2]` and so on, and must answer in the ticket's language, mark each statement with its passage, and return a status: `answered`, `partial`, `not_in_docs`, `needs_more_info` or `clinical`.

How the answers stay grounded:
- **Citations come from metadata, never from model text.** The server replaces `[cN]` with "(User and Service Guide, p. 14)" from the chunk it points to. The model can't invent a page.
- **Clinical questions are not answered.** A ticket that needs medical judgement (what a measurement means for a patient) skips the answer call and gets a fixed reply that routes it to the treating physician.
- **"Not in the docs" is said out loud,** with a suggestion to escalate to Tier 2 and a request for what support needs (error code, version, what the user did).
- **A second look before giving up.** If the draft says "not in docs", cites nothing, or only asks for details while relevant passages were retrieved, a separate call judges those passages one by one, and the draft is asked again with the ones that help.
- **Situation filter.** Steps written for a live procedure are left out when triage says no procedure is running.
- **Language check.** A draft in the wrong script, with English sentences inside a Hebrew reply, or with stray letters from other alphabets is rejected and asked again (up to twice).
- **An agent's own text is never overwritten**, and a model error is stored on the ticket with a retry button. A request never fails because of the model.

Models: `gemini-3.5-flash-lite` for generation, with `gemini-3.1-flash-lite` as a fallback when the main model is overloaded (503). Gemini is called over REST with `httpx`, no SDK. A daily cap (`MAX_MODEL_CALLS_PER_DAY`, default 400) protects the free tier, because the demo has no login.

Without `GEMINI_API_KEY` the app still runs, with keyword search and manual classification.

## Architecture

```mermaid
flowchart LR
    agent([Support agent / manager]) --> fe["Frontend<br/>static SPA, plain JS<br/>Hebrew RTL"]
    fe -- REST --> be["Backend<br/>FastAPI"]
    be --> rag["RAG pipeline<br/>classify, retrieve, answer"]
    rag -- "generate JSON, embed" --> gem[(Google Gemini API)]
    rag --> kb["Knowledge base<br/>113 chunks, BM25 + vectors in memory"]
    be --> store["TicketStore<br/>reads from memory"]
    store -- "write-through" --> db[(Supabase Postgres)]
```

- **Two Railway services**, each built only from its own folder (`backend/`, `frontend/`), in two environments: `dev` (branch `dev`) and `main` (branch `main`, the live demo). `scripts/build_kb.py` copies what each service needs out of `data/`, because a service can't see the rest of the repo.
- **Supabase Postgres** keeps tickets, feedback and Tier 2 escalations, so they survive when the free server sleeps. One project, two schemas: `dev` and `public` (main), each written by its own role that can only touch its own tables. If the database is unreachable, the app starts in memory only and `/health` says so. Details: [docs/wiki/database.md](docs/wiki/database.md).
- **The embedding index is not stored.** It is rebuilt from the manuals on each start, in a background thread. Until it's ready, search is keyword only.
- **SLA** (`backend/app/sla.py`): a 24/7 clock that pauses while a ticket waits for the customer. Targets (first response / resolution): critical 1h / 8h, high 4h / 24h, medium 8h / 3 days, low 24h / 5 days. The dashboard and the inbox share one filter model, so each dashboard number carries the exact inbox query behind it, and a test checks that the counts match.

Component notes and the full env var table: [docs/wiki/architecture.md](docs/wiki/architecture.md).

### API

| Endpoint | What |
|---|---|
| `GET /health` | Status, model connected, index ready, storage (database or memory) |
| `GET /meta` | Agents, hospitals and answer statuses for the UI |
| `GET /tickets`, `POST /tickets` | List with filters; create (runs the AI flow) |
| `GET /tickets/{id}`, `PATCH /tickets/{id}` | Read; edit status, classification, reply, assignment |
| `POST /tickets/{id}/analyze` | Run or rerun the AI flow |
| `POST /tickets/{id}/feedback`, `POST /tickets/{id}/escalate` | Helpful / not helpful; hand off to Tier 2 |
| `GET /dashboard`, `GET /stats` | Dashboard numbers; inbox counters |
| `GET /kb/search`, `GET /kb/docs`, `GET /kb/pages/{doc}/{page}` | Knowledge base search, documents, full page |

## Tech stack

| Part | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, uvicorn |
| AI | Google Gemini (generation and embeddings) over REST, BM25, reciprocal rank fusion, numpy |
| Frontend | HTML, CSS and one JS file, no framework and no build step |
| Database | Supabase Postgres, psycopg 3 (plain SQL, no Supabase SDK) |
| Hosting | Railway (Docker), environments `dev` and `main` |
| Tests | pytest: 107 tests, offline, with a fake model |

The vector store is a numpy array, not ChromaDB as in the course exercises. With 113 chunks an exact search takes microseconds, and a vector database would add a dependency and nothing else. Swapping it in is a small change in `VectorIndex` in `rag.py`. See [decisions.md](docs/wiki/decisions.md), section 6.

## Run it locally

You need Python 3.12 and, for the AI part, a Gemini API key from Google AI Studio.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env                                 # then fill in GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```

In a second terminal:
```bash
cd frontend
python -m http.server 5500                              # open http://localhost:5500
```

To try it without a key, leave `GEMINI_API_KEY` empty and start the backend with a deterministic fake model: `FAKE_MODEL=1 uvicorn app.main:app --port 8000`. Without `DATABASE_URL`, tickets live in memory, reset on restart, and start from the 20 sample tickets.

### Tests

From `backend/`:
```bash
GEMINI_API_KEY= DATABASE_URL= python -m pytest -q        # 107 passed, 4 skipped
```
- The tests assume no model and no database. `app/main.py` loads `backend/.env`, so with a real key there the tests would call Gemini. The empty prefix prevents that, because dotenv never overrides a variable that is already set. In PowerShell: `$env:GEMINI_API_KEY=""; $env:DATABASE_URL=""; python -m pytest -q`.
- Use `python -m pytest`, not plain `pytest`. The tests import the `app` package from the current folder, and in a fresh virtual environment plain `pytest` can't find it.
- The 4 skipped tests need a real Postgres (`TEST_DATABASE_URL`).

### Knowledge base and evaluation

From the repo root:
```bash
pip install -r scripts/requirements.txt
python scripts/build_kb.py                                      # after ANY change in data/
python scripts/eval.py --keyword-baseline                       # retrieval only, no key needed
GEMINI_API_KEY=... python scripts/eval.py --local [--set holdout] [--only T04,T17] [--md FILE]
```
The expected answers for the evaluation tickets live only in `data/tickets/` and never reach the app: `build_kb.py` strips them.

## Evaluation

Every run, ticket by ticket: [docs/wiki/evaluation.md](docs/wiki/evaluation.md).

There are 47 tickets with expected answers, each set written before it was first run:

| Set | Tickets | Written by |
|---|---|---|
| Samples | T01-T20 (16 Hebrew, 4 English) | AI, together with the manual |
| Held-out 1 | T21-T30 | Idan: short and realistic, no error codes |
| Held-out 2-4 | T31-T35, H36-H47 | A separate Claude writer that saw only the product description and the manual's topics |

**The first clean test** was held-out 1, before any fix based on it: category 80%, urgency 70%, answer vs escalate 70%, cites an expected page 50%. The same version scored 100%, 95%, 95% and 100% on the samples. The samples were too easy: keyword search alone finds an expected page for all 18 tickets that have one.

**After the fixes** (run 10, all 47 tickets, 2026-12-16):

| Set | Answer vs escalate correct | Cites an expected page | Urgency exact |
|---|---|---|---|
| Samples (20) | 19/20 | 16/16 (run 5) | 19/20 |
| Held-out 1 (10) | 10/10 | 8/8 | 7/10 |
| Held-out 2 (5) | 5/5 | - | - |
| Held-out 3 (6) | 6/6 | 5/6 | - |
| Held-out 4 (6) | 6/6 | - | - |

"-" means the run didn't record it. "Answer vs escalate correct" means the app answered when the manual covers the ticket, and said it doesn't (suggesting escalation) when it doesn't.

How much to trust these numbers:
- The fixes were written after reading the answers to held-out 1 and some of the blind tickets, so those are no longer clean tests. **No fully unseen set has been run on the final version.**
- Answers change between runs with no code change (5 to 8 tickets change status from run to run), so one ticket is noise. Run 11, after the language fixes, came out one ticket lower on three of the cells above.
- Still open: on a ticket the manual doesn't cover, the reply sometimes adds a filler sentence from a neighbouring section. Urgency on the human-written tickets is right 7 times out of 10. The last-resort fix for stray Arabic letters inside Hebrew words maps letters by sound and misses some words.

## Known limits

- **No login.** Agents pick their name from a fixed list of five fictional agents; a real system would take it from the sign-in. Because the demo is public, the backend caps model calls per day and real (non-demo) tickets at 300.
- **Free tiers.** Railway sleeps the services when idle, so the first request after a while is slow and the index is rebuilt. Supabase pauses a free project after about a week without activity; the app then falls back to memory until the project is restored and the backend restarted ([database.md](docs/wiki/database.md)).
- **Small, fictional knowledge base.** Two documents, 22 pages. The approach is meant for a real manual set, but it hasn't been tested on one.
- **No CSAT** on the dashboard, because there is no survey data.

## Project structure

```
backend/
  app/
    main.py          endpoints, startup (provider, pipeline, store)
    rag.py           classify, hybrid retrieval, answer, second look, language check
    llm.py           Gemini over REST, fallback model, pacing, daily cap, FakeProvider
    kb.py            chunks + BM25, Hebrew-to-English glossary
    tickets.py       models, categories, agents, TicketStore (memory + write-through)
    db.py            Postgres access
    dashboard.py     shared filters, dashboard numbers, drill-down queries
    sla.py           SLA clock
    demo.py          ~400 fixed-seed demo tickets
    kb/              generated by scripts/build_kb.py, don't edit by hand
  db/schema.sql      database schema (applied as a Supabase migration)
  tests/             pytest suite
frontend/            index.html, app.js, style.css, config.js, manuals/ (PDFs)
data/
  manuals/           the two ArteriQ documents (markdown source + PDF)
  tickets/           sample and held-out tickets with expected answers
  eval/              logs of the Gemini evaluation runs
scripts/
  build_kb.py        builds the chunks and copies data to backend/ and frontend/
  eval.py            evaluation: keyword baseline, local run, deployed backend, logs
docs/
  PRD.md             product requirements (Hebrew)
  DASHBOARD_SPEC.md  dashboard spec (Hebrew)
  wiki/              project memory: architecture, database, decisions, evaluation, log
CLAUDE.md            working rules for the coding agent
```

## How it was built

The app was built with Claude Code as the coding agent, under the rules in [CLAUDE.md](CLAUDE.md): plan before each change, run the full test suite and edge cases after it, a security review at each stage, a branch per feature merged into `dev`, and nothing into `main` without my approval. `docs/wiki/` is the project's running memory: [log.md](docs/wiki/log.md) records each stage, [decisions.md](docs/wiki/decisions.md) what was decided and why, and [evaluation.md](docs/wiki/evaluation.md) every evaluation run, including the ones that went badly.
