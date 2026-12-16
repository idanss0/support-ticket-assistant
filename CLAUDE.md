# CLAUDE.md - Support Ticket Assistant

Final project, AI developers course (HUJI). Solo. Due 2027-01-10.
Spec: docs/PRD.md. Decisions log: docs/wiki/decisions.md.

## Rules
1. Plan before you change code. Show the plan, then execute.
2. After each change: run `pytest` in backend/, then an end-to-end check (frontend -> /tickets), plus edge cases (empty text, very long text, Hebrew, English, a question the manuals don't cover).
3. Run the /security-review skill at the end of each stage. API keys only in env vars, never in code or commits.
4. Small commits after each finished piece of code. All work goes to `dev`. Merge to `main` only after Idan approves.
5. Project memory lives in docs/wiki/ (LLM-wiki style): update docs/wiki/log.md after every task, and the relevant page (architecture, decisions, evaluation).
6. For a separate kind of work (UI, infrastructure, evaluation) use a sub-agent.

## Layout
- backend/  FastAPI app (app/main.py endpoints, app/rag.py RAG flow, app/llm.py Gemini + fake model), tests/, Dockerfile. Railway service root: /backend
- scripts/eval.py scores the flow on the 20 sample tickets (see docs/wiki/evaluation.md)
- backend/db/schema.sql tables (tickets, feedback, escalations). Apply as a Supabase migration; see docs/wiki/database.md
- frontend/ static page (index.html, app.js, style.css), Dockerfile. Railway service root: /frontend
- data/manuals/ the knowledge base: two PDFs about the FICTIONAL ArteriQ cath lab analysis software (see data/manuals/SOURCES.md)
- data/tickets/sample_tickets.json 20 sample tickets with expected category, urgency, source pages (the evaluation set)
- scripts/build_kb.py builds backend/app/kb/*.json and frontend/manuals/*.pdf from data/. Run it after any change in data/. Never edit the generated files by hand.
- The expected answers in sample_tickets.json must never reach the app (seed_tickets.json keeps only id, language, text and the fictional requester and agents).
- Support agents: fixed fictional list AGENTS in backend/app/tickets.py (no login). Changing the tickets table: see docs/wiki/database.md, dev schema first.

## Hard rules for the answers
- Answer only from retrieved manual chunks. If nothing relevant is retrieved, say so and suggest escalation. Never invent steps.
- Every answer cites doc + page.
- No data from Idan's workplace, ever.
- Clinical questions (what a measurement means for a patient, treatment) are never answered: category clinical_question, reply that it goes to the treating physician.
