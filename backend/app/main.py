"""Support ticket assistant - API.

Ticket inbox (tickets.py, kept in Supabase Postgres when DATABASE_URL is set), knowledge base (kb.py), and the RAG flow (rag.py):
a new ticket is classified, the manuals are searched, and a draft answer with page
sources is written. Without GEMINI_API_KEY the app still runs, with keyword search only
and no model fields. See docs/wiki/architecture.md.
"""
import logging
from contextlib import asynccontextmanager
import os
import threading
import time
from collections import deque
from pathlib import Path
from datetime import date, datetime, timedelta
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi import Path as Path_
from fastapi.middleware.cors import CORSMiddleware

from . import attachments as att
from . import complaints, phi
from .admin import AgentIn, AgentPatch, SettingsIn, gate, registry
from .dashboard import Filters, build as build_dashboard, il_day, matches, with_ as with_filters
from .db import open_database
from .evaluation import is_evaluation
from .kb import HEB, get_kb, tokenize
from .llm import ModelCapReached, ModelError, get_provider
from .rag import Analysis, Pipeline
from .gaps import GapAdvisor, build as build_gaps
from .reply_outcome import demo_outcome_for, outcome_of
from .reply_templates import TemplateFiller, TemplateIn, TemplatePatch, templates
from .similar import TicketVectors, similar_to
from .sla import ticket_clock
from .team import build as build_team, demo_at_risk_shifts
from .tickets import (CATEGORIES, ComplaintAI, ComplaintDecision, ComplaintDecisionIn, MAX_NOTES, RESOLUTION_CODES, Event, EscalateIn, FeedbackIn, NoteIn, RetrievedChunk, Source, Ticket,
                      TicketCreate, TicketStore, TicketUpdate, agent_name, clean_agent, make_subject, now)

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("api")


_provider = get_provider()
pipeline: Optional[Pipeline] = Pipeline(_provider) if _provider else None
ticket_vectors: Optional[TicketVectors] = TicketVectors(_provider) if _provider else None  # similar tickets
gap_advisor = GapAdvisor(_provider)  # names for the knowledge gap groups (app/gaps.py)
template_filler = TemplateFiller(_provider)  # "insert template" on the ticket page (app/reply_templates.py)
_analysis_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()

_db = open_database(os.getenv("DATABASE_URL", "").strip() or None)
registry.load(_db)  # agents and settings first: the ticket store names agents when it seeds
templates.load(_db)
store = TicketStore(_db)
store.load(Path(__file__).parent / "kb" / "seed_tickets.json")
if _n := store.backfill_versions():  # tickets saved before the version field existed (app/versions.py)
    log.info("set the product version on %d tickets", _n)
if os.getenv("SEED_DEMO_TICKETS") == "1":  # dev only: the dashboard's demo history (app/demo.py, no model calls)
    from .demo import generate as _demo_tickets
    if _n := store.add_demo(_demo_tickets(now())):
        log.info("added %d demo tickets", _n)
if any(t.demo for t in store.list()):  # demo history saved before resolutions existed
    # the history was generated on the day it was seeded: move it so its newest activity is now, or the default
    # 30-day dashboard slowly empties (app/tickets.py shift_demo_to)
    if _d := store.shift_demo_to(now()):
        log.info("moved the demo history forward by %s", _d)
    from .demo import resolution_for as _demo_resolution
    if _n := store.fill_demo_resolutions(_demo_resolution):
        log.info("documented a resolution on %d resolved demo tickets", _n)
    if _n := store.fill_demo_reply_outcomes(demo_outcome_for):
        log.info("set the reply outcome on %d resolved demo tickets", _n)
    from .demo import complaint_for as _demo_complaint
    if _n := store.fill_demo_complaints(lambda t: _demo_complaint(t, now())):
        log.info("set the complaint flag on %d demo tickets", _n)
    if _ids := store.place_demo_at_risk(demo_at_risk_shifts(store.list(), now())):
        log.info("placed demo tickets near their SLA target: %s", ", ".join(_ids))

STATUS_HE = {"new": "חדשה", "open": "בטיפול", "pending": "ממתינה ללקוח", "escalated": "הועברה לדרג 2", "resolved": "נפתרה"}
REASON_HE = {"not_in_docs": "אין תשובה במסמכים", "clinical": "שאלה קלינית", "needs_remote_access": "דרושה גישה מרחוק",
             "bug_suspected": "חשד לבאג", "other": "אחר"}


RESOLUTION_HE = {"docs_steps": "לפי שלבים מהמדריך", "config_change": "שינוי הגדרות", "software_update": "עדכון תוכנה",
                 "tier2_fix": "תוקן בדרג 2 או בפיתוח", "field_service": "טכנאי או חומרה", "user_training": "הדרכת משתמש",
                 "referred": "הופנה לגורם אחר (רופא, IT של האתר)", "no_fault_found": "לא נמצאה תקלה", "duplicate": "כפילות של פנייה אחרת", "no_response": "הלקוח לא חזר"}
assert list(RESOLUTION_HE) == RESOLUTION_CODES
MIN_RESOLUTION = 10  # characters: "בוצע" is not a resolution another agent can reuse


ANSWER_STATUS_HE = {"answered": "נענתה מהמסמכים", "partial": "תשובה חלקית", "not_in_docs": "אין תשובה במסמכים",
                    "needs_more_info": "חסר מידע מהלקוח", "clinical": "שאלה קלינית"}


class _PerMinute:
    """At most `limit` calls in any 60 seconds (the same pattern as the template fill, app/reply_templates.py).
    The demo has no sign-in, so this keeps anonymous requests from using up the daily model cap."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._calls: deque = deque()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        t = time.monotonic()
        with self._lock:
            while self._calls and t - self._calls[0] > 60:
                self._calls.popleft()
            if len(self._calls) >= self.limit:
                return False
            self._calls.append(t)
            return True


SEARCHES_PER_MINUTE = 20  # knowledge base searches in auto mode (one embedding call each); over it: keywords only
REANALYZE_PER_MINUTE = 5  # "analyze again" on a ticket (several model calls each); over it: 429
_search_limit = _PerMinute(SEARCHES_PER_MINUTE)
_reanalyze_limit = _PerMinute(REANALYZE_PER_MINUTE)
MODEL_BUSY_HE = "המודל לא זמין כרגע. אפשר לנסות שוב בעוד דקה."
MODEL_CAP_HE = "הגענו למכסת הקריאות היומית למודל, ולכן הפנייה לא נותחה. אפשר לנתח אותה שוב מחר."
REANALYZE_LIMIT_HE = "נשלחו יותר מדי בקשות ניתוח בדקה האחרונה. אפשר לנסות שוב בעוד דקה."


def _model_connected() -> bool:
    return pipeline is not None


def _warm_index() -> None:
    try:
        pipeline.index.ensure()
    except ModelError as e:
        log.warning("index warm-up failed, will retry on first use: %s", e)
    if ticket_vectors is not None:  # one batch call: the real tickets' vectors for "similar tickets"
        ticket_vectors.ensure(store.list())


def _analyze_seeds(force: bool = False) -> None:
    """Optional (ANALYZE_SEEDS_ON_START=1): after start, analyze every ticket that has no analysis yet
    (sample tickets and tickets added straight to the database, for example a test set), one by one, so
    the inbox shows categories. "force" also analyzes the sample tickets again even if they already have
    an analysis (used for an evaluation run). Costs about 2 model calls per analyzed ticket."""
    import time
    gap = float(os.getenv("SEED_GAP_SECONDS", "8"))
    for t in sorted(store.list(), key=lambda x: x.id):
        if t.demo:
            continue  # demo history is never sent to the model
        if not t.analyzed_at or (force and t.sample):
            analyze_ticket(t, force=force and t.sample)
            time.sleep(gap)
    log.info("tickets without analysis analyzed")


def _analyze_holdout() -> None:
    """Optional (ANALYZE_HOLDOUT_ON_START=1): run the held-out test tickets through the flow and log one
    ANALYSIS_JSON line each, for scripts/eval.py --set holdout --from-log. They are not saved and never
    appear in the inbox."""
    _analyze_set("holdout_tickets.json", "holdout")


def _analyze_fresh() -> None:
    """Optional (ANALYZE_FRESH_ON_START=1): the fresh set F01-F15 (app/kb/fresh_tickets.json), written after the last
    fix and meant to run once on the final version, for scripts/eval.py --set fresh --from-log. Same flow as the
    held-out run; each line also carries the seconds the analysis took. Not saved, never in the inbox."""
    _analyze_set("fresh_tickets.json", "fresh")


def _analyze_set(filename: str, flag: str) -> None:
    import json
    path = Path(__file__).parent / "kb" / filename
    items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    gap = float(os.getenv("SEED_GAP_SECONDS", "8"))
    # HOLDOUT_VERSION: the version to use for test tickets that have none (empty = unknown)
    default_version = os.getenv("HOLDOUT_VERSION", "")
    failed: list[str] = []
    for h in items:
        version = h.get("version") or default_version
        a, seconds = None, None
        # one retry after a pause; any error (not only ModelError) is logged per ticket and the run goes on,
        # so one bad response can't end the whole one-time run
        for attempt in (1, 2):
            try:
                t0 = time.perf_counter()
                a = pipeline.analyze(phi.masked(h["text"], h["language"]), h["language"], version)
                seconds = round(time.perf_counter() - t0, 1)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("%s %s failed (attempt %d): %s: %s", flag, h["id"], attempt, type(e).__name__, e)
                if attempt == 1:
                    time.sleep(gap * 2)
        if a is not None:
            rec = {"id": h["id"], flag: True, "language": h["language"], "version": version,
                   "category": a.category,
                   "urgency": a.urgency, "answer_status": a.answer_status, "search_query": a.search_query,
                   "sources": a.sources, "retrieved": [{"doc": r["doc"], "page": r["page"], "title": r["title"][:60]}
                                                       for r in a.retrieved],
                   "semantic": any(r.get("cosine") for r in a.retrieved), "answer": a.answer, "model": a.model,
                   "triage": a.triage, "reason": a.reason, "seconds": seconds}
            log.info("ANALYSIS_JSON %s", json.dumps(rec, ensure_ascii=False))
        else:
            failed.append(h["id"])
        time.sleep(gap)
    log.info("%s tickets analyzed: %d%s", flag, len(items) - len(failed),
             f" (failed: {', '.join(failed)})" if failed else "")


def _classify_complaint_set() -> None:
    """Optional (CLASSIFY_COMPLAINTS_ON_START=1): run the labeled complaint set (app/kb/complaint_eval_tickets.json,
    text only; the expected answers stay in data/tickets/complaint_tickets.json) through the triage step and log one
    COMPLAINT_JSON line each, for scripts/eval_complaints.py --from-log. One model call a ticket; nothing is saved."""
    import json
    import time
    path = Path(__file__).parent / "kb" / "complaint_eval_tickets.json"
    items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    gap = float(os.getenv("SEED_GAP_SECONDS", "8"))
    for h in items:
        try:
            cls = pipeline.classify(phi.masked(h["text"], h["language"]))
            rec = {"id": h["id"], "complaint": cls["complaint"],
                   "facts": {k: cls.get(k) for k in ("alleges_deficiency", "clinical_data_affected", "patient_impact",
                                                     "measurements_may_be_wrong", "complaint_evidence")},
                   "model": pipeline.provider.name}
        except ModelError as e:
            rec = {"id": h["id"], "error": str(e)[:300]}
        log.info("COMPLAINT_JSON %s", json.dumps(rec, ensure_ascii=False))
        time.sleep(gap)
    log.info("complaint set classified: %d", len(items))


def _warm_then_runs() -> None:
    _warm_index()
    log.info("index warm-up done, starting the startup runs")
    _startup_runs()


def _startup_runs() -> None:
    seeds = os.getenv("ANALYZE_SEEDS_ON_START", "")
    if seeds in ("1", "force"):
        _analyze_seeds(force=seeds == "force")
    if os.getenv("ANALYZE_HOLDOUT_ON_START") == "1":
        _analyze_holdout()
    if os.getenv("ANALYZE_FRESH_ON_START") == "1":
        _analyze_fresh()
    if os.getenv("CLASSIFY_COMPLAINTS_ON_START") == "1":
        _classify_complaint_set()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if pipeline is not None:  # embed the manuals in the background, so the first ticket is fast
        log.info("model connected: %s", pipeline.provider.name)
        if (os.getenv("ANALYZE_SEEDS_ON_START") in ("1", "force") or os.getenv("ANALYZE_HOLDOUT_ON_START") == "1"
                or os.getenv("ANALYZE_FRESH_ON_START") == "1" or os.getenv("CLASSIFY_COMPLAINTS_ON_START") == "1"):
            # warm-up first, then the runs: otherwise the first ticket's "seconds" includes embedding the
            # manuals (about a minute on a fresh container) and the reported max is the warm-up, not an analysis
            threading.Thread(target=_warm_then_runs, daemon=True).start()
        else:
            threading.Thread(target=_warm_index, daemon=True).start()
    else:
        log.info("no GEMINI_API_KEY: running without a model (keyword search only)")
    yield


app = FastAPI(title="Support Ticket Assistant", version="0.3.0", lifespan=lifespan)

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Admin-Key"],
)


def _set_complaint(t: Ticket, c: dict, at: datetime) -> None:
    """Store the complaint level (app/complaints.py) and add a history line when it rises to a new level."""
    before = t.complaint_ai.level if t.complaint_ai else "none"
    t.complaint_ai = ComplaintAI(**c, at=at)
    if c["level"] != "none" and c["level"] != before:
        t.events.append(Event(at=at, type="complaint_flag",
                              text=f"סומנה: {complaints.LEVEL_HE[c['level']]}. נציג/ת דרג 2 צריך/ה להחליט ולתעד."))


def _apply(t: Ticket, a: Analysis) -> None:
    t.category, t.urgency = a.category, a.urgency
    t.search_query, t.classification_reason = a.search_query, a.reason
    t.retrieved = [RetrievedChunk(**r) for r in a.retrieved]
    t.answer_status, t.escalation_suggested = a.answer_status, a.escalation_suggested
    t.sources = [Source(**s) for s in a.sources]
    t.model, t.model_connected, t.analysis_error = a.model, True, ""
    t.analyzed_at = now()
    c = (a.triage or {}).get("complaint")
    if c:
        _set_complaint(t, c, t.analyzed_at)
    t.model_answer = a.answer  # kept as the model wrote it, for the AI reliability numbers (app/reply_outcome.py)
    if t.answer_by != "agent":  # never overwrite what the agent wrote
        t.answer, t.answer_by = a.answer, "model"


def _log_analysis(t: Ticket, triage: Optional[dict] = None) -> None:
    """One JSON line per analysis. scripts/eval.py --from-log scores these lines against the expected
    answers, which stay outside the app."""
    import json
    rec = {"id": t.id, "sample": t.sample, "language": t.language, "category": t.category, "urgency": t.urgency,
           "answer_status": t.answer_status, "search_query": t.search_query,
           "sources": [s.model_dump() for s in t.sources],
           "retrieved": [{"doc": r.doc, "page": r.page, "title": r.title[:60]} for r in t.retrieved],
           "semantic": any(r.cosine for r in t.retrieved),
           "answer": t.answer if t.answer_by == "model" else "", "model": t.model,
           "triage": triage or {}, "reason": t.classification_reason}
    log.info("ANALYSIS_JSON %s", json.dumps(rec, ensure_ascii=False))


def model_text_raw(t: Ticket) -> str:
    if t.subject and t.subject != make_subject(t.text):
        return f"{t.subject}\n\n{t.text}"
    return t.text


def model_text(t: Ticket) -> str:
    """What the model reads: the text, with the subject on top when the agent wrote one (a subject made from the
    text's first line would only repeat it, so tickets without their own subject read as before), with patient
    identifiers masked (app/phi.py)."""
    return phi.masked(model_text_raw(t), t.language)


def analyze_ticket(t: Ticket, force: bool = False) -> Ticket:
    """Run the RAG flow on a ticket. A model error is stored on the ticket, the request does not fail."""
    if pipeline is None or t.demo:
        return t
    with _locks_guard:
        lock = _analysis_locks.setdefault(t.id, threading.Lock())
    with lock:
        if t.analyzed_at and not force:
            return t
        try:
            a = pipeline.analyze(model_text(t), t.language, t.product_version)
            _apply(t, a)
            _log_analysis(t, a.triage)
            note = f"סווג אוטומטית: {t.category}, {t.urgency}. {ANSWER_STATUS_HE.get(t.answer_status, '')}"
            store.touch(t, "analyzed", note)
        except ModelError as e:
            log.warning("analysis failed for %s: %s", t.id, e)
            t.analysis_error = MODEL_CAP_HE if isinstance(e, ModelCapReached) else MODEL_BUSY_HE
            t.updated_at = now()
            store.save(t)
    return t


def customer_docs(sources: list) -> list[dict]:
    """The Hebrew customer guides that cover a section the answer cites (catalog "covers"), so the agent can
    send the customer a guide in their language. Worked out when the ticket is read, so it follows the catalog."""
    cited = set()
    for s in sources:
        s = s if isinstance(s, dict) else s.model_dump()
        num = (s.get("section") or "").split(" ")[0].rstrip(".")
        if num:
            cited.add((s.get("doc_id"), num))
    out = []
    for d in get_kb().docs:
        if d.get("kind") != "customer_guide":
            continue
        hits = [f"{cov['doc_id']} {n}" for cov in d.get("covers", []) for n in cov["sections"] if (cov["doc_id"], n) in cited]
        if hits:
            out.append({"id": d["id"], "title": d["title"], "short_he": d.get("short_he", ""), "language": d["language"],
                        "pdf": d["pdf"], "pages": d["pages"], "covers_cited": hits})
    return out


def _related_from(t: Ticket) -> dict:
    kb = get_kb()
    by_id = {c["id"]: c for c in kb.chunks}
    results = []
    for r in t.retrieved:
        c = by_id.get(r.chunk_id)
        if c:
            results.append({**kb.result_meta(c),
                            "snippet": c["text"] if len(c["text"]) <= 260 else c["text"][:259].rsplit(" ", 1)[0] + "…",
                            "score": r.rrf})
    return {"query": t.search_query, "terms": [], "glossary_terms": [], "results": results, "mode": "hybrid"}


def _get(tid: str) -> Ticket:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, "ticket not found")
    return t


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": app.version, "model_connected": _model_connected(),
            "model": pipeline.provider.name if pipeline else None,
            "index_ready": bool(pipeline and pipeline.index.matrix is not None),
            # only whether a database write or load failed: the error text (host, port) stays in the server log,
            # because this endpoint is public
            "storage": store.storage, "storage_error": bool(store.db_error or registry.db_error or templates.db_error),
            "admin_key_set": bool(gate.key())}



DB_PING_EVERY = 60.0  # seconds: /health/db runs at most one query a minute, however often it is called
_db_ping = {"at": None, "ok": False}
_db_ping_lock = threading.Lock()


@app.get("/health/db")
def health_db() -> dict:
    """A real read from the database, for the keep-supabase-awake workflow (.github/workflows). /health alone
    is not enough: Railway resumes a sleeping backend without restarting it, so a wake-up reads nothing.
    Answers only ok, error or none, never the error text, because the endpoint is public."""
    if _db is None:
        return {"database": "none"}
    with _db_ping_lock:
        now_s = time.monotonic()
        if _db_ping["at"] is None or now_s - _db_ping["at"] >= DB_PING_EVERY:
            try:
                _db.ping()
                ok = True
            except Exception as e:  # noqa: BLE001 - any failure is "error" to the caller; details go to the log
                log.warning("database ping failed: %s", e)
                ok = False
            _db_ping.update(at=now_s, ok=ok)
        return {"database": "ok" if _db_ping["ok"] else "error"}

def _agents_out() -> list[dict]:
    return [a.model_dump() for a in registry.agents()]


@app.get("/meta")
def meta() -> dict:
    return {"categories": CATEGORIES, "statuses": list(STATUS_HE), "model_connected": _model_connected(),
            "answer_statuses": ANSWER_STATUS_HE, "resolution_codes": RESOLUTION_HE, "agents": _agents_out(),
            "sites": sorted({t.requester_site for t in store.list() if t.requester_site}),
            "versions": registry.versions(), "site_versions": store.site_versions()}


# ---------- tickets ----------

def _filters(status, urgency, category, q, assigned_to, opened_by, site, version, channel, language, answer_status,
             escalated, sla, date_from, date_to, resolved_from, resolved_to, demo, resolution=None,
             complaint=None, reply=None, evaluation=None) -> Filters:
    return Filters(status=status or None, urgency=urgency or None, category=category or None, q=q,
                   assigned_to=assigned_to or None, opened_by=opened_by or None, site=site or None,
                   version=version or None,
                   channel=channel or None, language=language or None, answer_status=answer_status or None,
                   escalated={"1": True, "0": False}.get(escalated or ""), sla=sla or None,
                   date_from=date_from, date_to=date_to, resolved_from=resolved_from, resolved_to=resolved_to,
                   demo=demo != "0", resolution=resolution or None, complaint=complaint or None,
                   reply=reply or None, evaluation={"1": True, "0": False}.get(evaluation or ""))


class _FilterParams:
    """The filters the inbox and the dashboard share (app/dashboard.py Filters)."""

    def __init__(self, status: Optional[str] = Query(default=None, max_length=20),
                 urgency: Optional[str] = Query(default=None, max_length=20),
                 category: Optional[str] = Query(default=None, max_length=40),
                 q: str = Query(default="", max_length=200),
                 assigned_to: Optional[str] = Query(default=None, max_length=40),
                 opened_by: Optional[str] = Query(default=None, max_length=40),
                 site: Optional[str] = Query(default=None, max_length=120),
                 version: Optional[str] = Query(default=None, max_length=20),
                 channel: Optional[str] = Query(default=None, max_length=20),
                 language: Optional[str] = Query(default=None, max_length=5),
                 answer_status: Optional[str] = Query(default=None, max_length=30),
                 escalated: Optional[str] = Query(default=None, pattern="^[01]?$"),
                 sla: Optional[str] = Query(default=None, pattern="^(met|breached)?$"),
                 date_from: Optional[date] = Query(default=None, alias="from"),
                 date_to: Optional[date] = Query(default=None, alias="to"),
                 resolved_from: Optional[date] = None, resolved_to: Optional[date] = None,
                 resolution: Optional[str] = Query(default=None, max_length=30),
                 complaint: Optional[str] = Query(default=None, pattern="^(flagged|awaiting|reportable|decided)?$"),
                 reply: Optional[str] = Query(default=None, pattern="^(as_is|edited|discarded)?$"),
                 evaluation: Optional[str] = Query(default=None, pattern="^[01]?$"),
                 demo: Optional[str] = Query(default="1", pattern="^[01]?$")) -> None:
        self.filters = _filters(status, urgency, category, q, assigned_to, opened_by, site, version, channel, language,
                                answer_status, escalated, sla, date_from, date_to, resolved_from, resolved_to, demo,
                                resolution, complaint, reply, evaluation)


LIST_FIELDS = {"resolution_code", "id", "subject", "language", "requester", "requester_site", "product_version", "channel", "opened_by", "assigned_to",
               "sample", "demo", "status", "category", "urgency", "created_at", "updated_at", "answer_by"}


@app.get("/tickets")
def list_tickets(p: _FilterParams = Depends()) -> list[dict]:
    """status: one status, "active" for new + open + pending (the inbox's "open" card) or "open_now" (also
    escalated). category: one category, or "unclassified". assigned_to: an agent id, or "none".
    from / to: created between these days (Israel time). demo=0 leaves the demo history out."""
    t_now = now()
    return [{**t.model_dump(include=LIST_FIELDS), "sla": clock_of(t, t_now), "files": len(t.attachments),
             "complaint": complaints.state_of(t), "evaluation": is_evaluation(t)}
            for t in store.list() if matches(t, p.filters, t_now)]


def clock_of(t: Ticket, at) -> Optional[dict]:
    return ticket_clock(t.urgency, t.created_at, t.first_response_at, t.resolved_at, t.status_history, at, t.status)


@app.get("/dashboard")
def dashboard(p: _FilterParams = Depends()) -> dict:
    """All the numbers of the team manager dashboard (docs/DASHBOARD_SPEC.md). Without from / to: last 30 days."""
    return build_dashboard(store.list(), p.filters, now(), _agents_out())


@app.get("/team")
def team(demo: str = Query(default="1", pattern="^[01]$")) -> dict:
    """The team manager screen (app/team.py): live queues, not tied to a date range. demo=0 leaves the demo
    history out."""
    return build_team(store.list(), now(), _agents_out(), demo == "1")


def _gap_pool(f: Filters) -> list:
    """The tickets in the dashboard's range and filters (last 30 days by default), any answer status."""
    today = il_day(now())
    f = with_filters(f, date_from=f.date_from or today - timedelta(days=29), date_to=f.date_to or today,
                     answer_status=None)
    t_now = now()
    return [t for t in store.list() if matches(t, f, t_now)]


@app.get("/dashboard/gaps")
def knowledge_gaps(p: _FilterParams = Depends(), partial: str = Query(default="0", pattern="^[01]$")) -> dict:
    """Knowledge gaps: real tickets the manuals could not answer, grouped by topic, with a suggested article
    for each group (app/gaps.py). partial=1 adds the tickets that got a partial answer."""
    return build_gaps(_gap_pool(p.filters), ticket_vectors, gap_advisor, partial == "1")


@app.post("/dashboard/gaps/refresh")
def refresh_knowledge_gaps(p: _FilterParams = Depends(), partial: str = Query(default="0", pattern="^[01]$")) -> dict:
    """Name every group again (one model call). At most once a minute."""
    if not gap_advisor.can_refresh():
        raise HTTPException(429, "refreshed less than a minute ago")
    return build_gaps(_gap_pool(p.filters), ticket_vectors, gap_advisor, partial == "1", refresh=True)


@app.post("/tickets", response_model=Ticket)
def create_ticket(body: TicketCreate) -> Ticket:
    try:
        t = store.create(body.text, body.requester, body.channel, subject=body.subject, requester_phone=body.requester_phone,
                         requester_email=body.requester_email, requester_site=body.requester_site,
                         product_version=body.product_version, opened_by=body.opened_by, assigned_to=body.assigned_to)
    except OverflowError:
        raise HTTPException(429, "too many tickets in this demo")
    # The code's warning-word net runs first, so a ticket that says a patient was hurt is flagged even when the
    # model is off or its call fails. A successful analysis replaces this with the model's facts plus the same net.
    _set_complaint(t, complaints.assess({}, t.text), now())
    store.save(t)  # analyze_ticket saves only when it runs; with the model off the flag must still reach the database
    return analyze_ticket(t)


@app.get("/tickets/{tid}")
def get_ticket(tid: str) -> dict:
    t = _get(tid)
    if pipeline is not None and not t.analyzed_at and not t.analysis_error:
        analyze_ticket(t)  # sample tickets are analyzed the first time they are opened
    related = _related_from(t) if t.retrieved else get_kb().search(t.text, limit=5)
    return {**t.model_dump(mode="json"), "evaluation": is_evaluation(t), "related": related, "customer_docs": customer_docs(t.sources),
            "sla": clock_of(t, now()), "privacy": phi.view(model_text_raw(t), t.language)}


@app.get("/tickets/{tid}/similar")
def similar_tickets(tid: str) -> dict:
    """Up to 3 earlier real tickets about the same problem, with what was done in them (app/similar.py).
    Kept apart from GET /tickets/{tid}, so the ticket opens at once even when a vector has to be made."""
    t = _get(tid)
    return similar_to(t, store.list(), ticket_vectors)


@app.post("/tickets/{tid}/analyze", response_model=Ticket)
def reanalyze(tid: str) -> Ticket:
    if pipeline is None:
        raise HTTPException(503, "model not connected: GEMINI_API_KEY is not set on the server")
    t = _get(tid)
    if t.demo:
        raise HTTPException(400, "demo ticket: not sent to the model")
    if not _reanalyze_limit.allow():
        raise HTTPException(429, REANALYZE_LIMIT_HE)
    return analyze_ticket(t, force=True)


@app.patch("/tickets/{tid}", response_model=Ticket)
def update_ticket(tid: str, body: TicketUpdate) -> Ticket:
    t = _get(tid)
    # A flagged possible complaint can't be closed before a Tier 2 agent has recorded a decision on it.
    if body.status == "resolved" and t.status != "resolved" and complaints.flagged(t) and not t.complaint_decisions:
        raise HTTPException(400, "הפנייה סומנה כתלונה אפשרית. לפני הסגירה נציג/ת דרג 2 צריך/ה לתעד אם זו תלונה "
                                 "ואם נדרש דיווח")
    # A close without a resolution is refused before anything else in the request is applied.
    if body.status == "resolved" or (t.status == "resolved" and body.status in (None, "resolved") and (
            body.resolution is not None or body.resolution_code is not None or body.resolved_by is not None)):
        _resolution_from(body, t)
    if body.status_note and body.status_note.strip():
        _check_note_room(t)
    if body.subject is not None and body.subject and body.subject != t.subject:
        old_subject = t.subject
        t.subject = body.subject
        store.touch(t, "subject", f"הנושא שונה (היה: {old_subject[:80]})")
    if body.answer is not None and body.answer != t.answer:
        t.answer = body.answer
        t.answer_by = "agent" if body.answer.strip() else "none"
        store.touch(t, "answer", "טיוטת התשובה נשמרה")
    if body.category is not None and body.category != t.category:
        t.category = body.category
        store.touch(t, "category", f"קטגוריה עודכנה ידנית: {body.category}")
    if body.urgency is not None and body.urgency != t.urgency:
        t.urgency = body.urgency
        store.touch(t, "urgency", f"דחיפות עודכנה ידנית: {body.urgency}")
    if body.status is not None and body.status != t.status:
        _change_status(t, body)
    elif t.status == "resolved" and (body.resolution is not None or body.resolution_code is not None
                                     or body.resolved_by is not None):
        _fix_resolution(t, body)
    elif body.status_note and body.status_note.strip():
        store.add_note(t, t.assigned_to or t.opened_by, body.status_note, "note")
    if body.assigned_to is not None and body.assigned_to != t.assigned_to:
        t.assigned_to = body.assigned_to
        store.touch(t, "assigned", f"שויכה ל{agent_name(t.assigned_to)}" if t.assigned_to else "השיוך לנציג הוסר")
    if body.product_version is not None and body.product_version != t.product_version:
        before, t.product_version = t.product_version, body.product_version
        store.touch(t, "version", f"הגרסה שונתה מ-{before} ל-{t.product_version}" if before
                    else f"הגרסה נקבעה: {t.product_version}")
    contact = {f: getattr(body, f) for f in ("requester", "requester_phone", "requester_email", "requester_site")
               if getattr(body, f) is not None and getattr(body, f) != getattr(t, f)}
    if contact:
        for f, v in contact.items():
            setattr(t, f, v)
        store.touch(t, "requester", "פרטי הפונה עודכנו")
    return t


def _resolution_from(body: TicketUpdate, t: Ticket) -> tuple[str, str, str]:
    """The resolution a PATCH that resolves the ticket must carry: text (at least MIN_RESOLUTION characters), code,
    and who resolved it (default: the handler, else the opener)."""
    text = (body.resolution if body.resolution is not None else t.resolution).strip()
    code = body.resolution_code or t.resolution_code
    by = body.resolved_by if body.resolved_by is not None else (t.resolved_by or t.assigned_to or t.opened_by)
    if len(text) < MIN_RESOLUTION:
        raise HTTPException(400, f"כדי לסגור את הפנייה צריך לתאר את הפתרון (לפחות {MIN_RESOLUTION} תווים)")
    if not code:
        raise HTTPException(400, "כדי לסגור את הפנייה צריך לבחור סוג פתרון")
    return text, code, by


def _change_status(t: Ticket, body: TicketUpdate) -> None:
    """A status change. To "resolved": needs the resolution (checked before anything changes). From "resolved":
    the old resolution stays in the history and the fields are cleared, so the next close documents a new one.
    status_note becomes a work note (what the customer was asked for, why it was opened again)."""
    old, new = t.status, body.status
    note = (body.status_note or "").strip()
    who = t.assigned_to or t.opened_by
    if new == "resolved":
        text, code, by = _resolution_from(body, t)
        t.resolution, t.resolution_code, t.resolved_by = text, code, by
        store.set_status(t, new)
        t.reply_outcome = outcome_of(t, t.resolved_at or now())  # what became of the model's draft
        if note:
            store.add_note(t, by or who, note, "note", save=False)
        store.touch(t, "status", f"סטטוס: {STATUS_HE[new]} · {RESOLUTION_HE[code]}")
        return
    if old == "resolved":
        _clear_resolution(t)
    store.set_status(t, new)
    if note:
        kind = "waiting" if new == "pending" else "reopen" if old == "resolved" else "note"
        store.add_note(t, who, note, kind, save=False)
    store.touch(t, "status", f"סטטוס: {STATUS_HE[new]}" + (" (נפתחה מחדש)" if old == "resolved" else ""))


def _clear_resolution(t: Ticket) -> None:
    """A resolved ticket that is opened again (or escalated): the old resolution goes into the history."""
    if t.resolution_code:
        prev = f"{RESOLUTION_HE.get(t.resolution_code, t.resolution_code)}: {t.resolution}"
        t.events.append(Event(at=now(), type="resolution_cleared",
                              text=f"הפתרון הקודם ({prev[:300]}{'…' if len(prev) > 300 else ''})"))
    t.resolution, t.resolution_code, t.resolved_by = "", None, ""


def _fix_resolution(t: Ticket, body: TicketUpdate) -> None:
    """Correct the documented resolution of a resolved ticket (or document one on a ticket closed before the field
    existed)."""
    text, code, by = _resolution_from(body, t)
    if (text, code, by) == (t.resolution, t.resolution_code, t.resolved_by):
        return
    t.resolution, t.resolution_code, t.resolved_by = text, code, by
    store.touch(t, "resolution", f"הפתרון עודכן · {RESOLUTION_HE[code]}")


@app.post("/tickets/{tid}/notes", response_model=Ticket)
def add_note(tid: str, body: NoteIn) -> Ticket:
    """An internal work note (not sent to the customer). Notes are only added, never edited or deleted."""
    t = _get(tid)
    _check_note_room(t)
    store.add_note(t, body.by, body.text)
    return t


@app.post("/tickets/{tid}/complaint-decision", response_model=Ticket)
def complaint_decision(tid: str, body: ComplaintDecisionIn) -> Ticket:
    """A Tier 2 agent records whether this is a complaint and whether it must be reported, with the reason.
    Works on any ticket, flagged or not (the flag can miss). Decisions are only added; the last one counts.
    There is no sign-in, so the agent is the one picked in the form: the server checks the tier, not the person."""
    t = _get(tid)
    if t.demo:
        raise HTTPException(400, "פניית דמו: אין תיעוד החלטות עליה")
    agent = registry.get(body.by)
    if agent is None or agent.tier != 2:
        raise HTTPException(403, "רק נציג/ת דרג 2 מתעד/ת החלטה על תלונה")
    if len(body.rationale) < complaints.MIN_RATIONALE:
        raise HTTPException(400, f"צריך לכתוב את הנימוק להחלטה (לפחות {complaints.MIN_RATIONALE} תווים)")
    if len(t.complaint_decisions) >= complaints.MAX_DECISIONS:
        raise HTTPException(409, f"לפנייה הזו כבר יש {complaints.MAX_DECISIONS} החלטות, וזה המקסימום")
    at = now()
    t.complaint_decisions.append(ComplaintDecision(decision=body.decision, rationale=body.rationale, by=body.by, at=at))
    first = len(t.complaint_decisions) == 1
    store.touch(t, "complaint_decision",
                f"{'החלטת תלונה' if first else 'החלטת התלונה עודכנה'}: {complaints.DECISION_HE[body.decision]} "
                f"({agent.name})")
    return t


def _check_note_room(t: Ticket) -> None:
    if len(t.notes) >= MAX_NOTES:
        raise HTTPException(409, f"לפנייה הזו כבר יש {MAX_NOTES} הערות, וזה המקסימום")


# ---------- attachments (app/attachments.py) ----------

AID = Path_(pattern=r"^f[0-9a-f]{20}$")


@app.post("/tickets/{tid}/attachments", response_model=Ticket)
async def upload_attachment(tid: str, request: Request, name: str = Query(min_length=1, max_length=255),
                            by: str = Query(default="", max_length=40)) -> Ticket:
    """One file per request, the raw bytes as the body (no multipart). name: the file's name (its extension
    decides the type, the content must match it). by: the agent who attached it (default: the handler)."""
    t = _get(tid)
    try:
        by = clean_agent(by) or t.assigned_to or t.opened_by
    except ValueError:
        raise HTTPException(422, "by: one of the active agents")
    if len(t.attachments) >= att.MAX_PER_TICKET:
        raise HTTPException(409, f"לפנייה כבר יש {att.MAX_PER_TICKET} קבצים, וזה המקסימום")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > att.MAX_FILE_BYTES:
        raise HTTPException(413, att.HE["big"])
    chunks, size = [], 0
    async for chunk in request.stream():  # read with a cap, whatever the header says
        size += len(chunk)
        if size > att.MAX_FILE_BYTES:
            raise HTTPException(413, att.HE["big"])
        chunks.append(chunk)
    data = b"".join(chunks)
    clean = att.clean_name(name)
    try:
        mime, kind = att.check(clean, data)
    except att.Rejected as e:
        raise HTTPException(415, str(e))
    if store.attachment_bytes() + len(data) > att.MAX_TOTAL_BYTES:
        raise HTTPException(507, "נגמר המקום לקבצים בסביבה הזו")
    a = att.Attachment(id=att.new_id(), name=clean, size=len(data), type=mime, kind=kind, by=by, at=now())
    try:
        store.add_attachment(t, a, data, f"צורף קובץ: {clean}" + (f" ({agent_name(by)})" if by else ""))
    except Exception as e:  # noqa: BLE001 - the database refused: the upload fails, nothing half-saved
        log.error("attachment save failed for %s: %s", tid, type(e).__name__)
        raise HTTPException(503, "שמירת הקובץ נכשלה, אפשר לנסות שוב")
    return t


@app.get("/tickets/{tid}/attachments/{aid}")
def download_attachment(tid: str, aid: str = AID, download: str = Query(default="0", pattern="^[01]$")) -> Response:
    """Pictures open in the browser (the ticket shows them as thumbnails); every other file downloads. The
    headers keep the browser from running anything in the file."""
    from urllib.parse import quote
    t = _get(tid)
    a = next((x for x in t.attachments if x.id == aid), None)
    data = att.files.get(store.db, tid, aid) if a else None
    if a is None or data is None:
        raise HTTPException(404, "file not found")
    inline = a.kind == "image" and download != "1"
    ascii_name = "".join(ch if ch.isascii() and ch.isprintable() and ch not in '"\\;' else "_" for ch in a.name)
    return Response(content=data, media_type=a.type, headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; "
                               f"filename*=UTF-8''{quote(a.name)}",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
        "Cross-Origin-Resource-Policy": "cross-origin",
        "Cache-Control": "private, max-age=3600",
    })


@app.delete("/tickets/{tid}/attachments/{aid}", response_model=Ticket)
def delete_attachment(tid: str, aid: str = AID, by: str = Query(default="", max_length=40)) -> Ticket:
    """Removes the file for good (for example one sent by mistake with patient details); the history keeps its
    name and who removed it."""
    t = _get(tid)
    a = next((x for x in t.attachments if x.id == aid), None)
    if a is None:
        raise HTTPException(404, "file not found")
    try:
        by = clean_agent(by) or t.assigned_to or t.opened_by
    except ValueError:
        raise HTTPException(422, "by: one of the active agents")
    try:
        store.remove_attachment(t, a, f"קובץ נמחק: {a.name}" + (f" ({agent_name(by)})" if by else ""))
    except Exception as e:  # noqa: BLE001
        log.error("attachment delete failed for %s: %s", tid, type(e).__name__)
        raise HTTPException(503, "מחיקת הקובץ נכשלה, אפשר לנסות שוב")
    return t


@app.post("/tickets/{tid}/feedback", response_model=Ticket)
def ticket_feedback(tid: str, body: FeedbackIn) -> Ticket:
    t = _get(tid)
    return store.add_feedback(t, body.helpful, body.comment,
                              "התשובה המוצעת סומנה: " + ("עזרה" if body.helpful else "לא עזרה"))


@app.post("/tickets/{tid}/escalate", response_model=Ticket)
def escalate(tid: str, body: EscalateIn) -> Ticket:
    t = _get(tid)
    if t.status == "resolved":
        _clear_resolution(t)
    return store.add_escalation(t, body.reason, body.note, f"הועברה לדרג 2: {REASON_HE[body.reason]}")


@app.get("/stats")
def stats(p: _FilterParams = Depends()) -> dict:
    """Counts for the inbox's cards. They follow every inbox filter except status and category, which the cards
    set themselves, so a card's number is what the list shows after pressing it."""
    f = with_filters(p.filters, status=None, category=None)
    t_now = now()
    ts = [t for t in store.list() if matches(t, f, t_now)]

    def count(attr: str) -> dict:
        out: dict[str, int] = {}
        for t in ts:
            key = getattr(t, attr) or "unclassified"
            out[key] = out.get(key, 0) + 1
        return out

    return {
        "total": len(ts),
        "by_status": count("status"),
        "by_urgency": count("urgency"),
        "by_category": count("category"),
        "feedback": {"helpful": sum(1 for t in ts if t.feedback.helpful is True),
                     "not_helpful": sum(1 for t in ts if t.feedback.helpful is False)},
    }


# ---------- admin: agents and settings ----------

ADMIN_REFUSED = {
    "unset": (503, "admin code not set on the server (ADMIN_KEY, 8+ characters)"),
    "locked": (429, "too many wrong admin codes, try again in 10 minutes"),
    "wrong": (401, "wrong admin code"),
}


def require_admin(request: Request, x_admin_key: str = Header(default="", max_length=200)) -> None:
    """Every change in the admin screens needs the admin code in the X-Admin-Key header (app/admin.py AdminGate)."""
    fwd = request.headers.get("x-forwarded-for", "")
    # Railway's proxy appends the real client address as the last entry
    client = fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "?")
    refused = gate.check(x_admin_key, client)
    if refused:
        code, msg = ADMIN_REFUSED[refused]
        raise HTTPException(code, msg)


@app.post("/admin/check", dependencies=[Depends(require_admin)])
def admin_check() -> dict:
    """The settings screens ask for the code once and check it here before keeping it for the session."""
    return {"ok": True}


@app.get("/agents")
def list_agents() -> list[dict]:
    """All agents, inactive ones too, each with how many of its tickets are open now (not resolved)."""
    open_by: dict[str, int] = {}
    for t in store.list():
        if t.status != "resolved" and t.assigned_to:
            open_by[t.assigned_to] = open_by.get(t.assigned_to, 0) + 1
    return [{**a.model_dump(), "open_tickets": open_by.get(a.id, 0)} for a in registry.agents()]


@app.post("/agents", dependencies=[Depends(require_admin)])
def add_agent(body: AgentIn) -> dict:
    try:
        return registry.add_agent(body).model_dump()
    except OverflowError:
        raise HTTPException(429, "too many agents")


@app.patch("/agents/{aid}", dependencies=[Depends(require_admin)])
def update_agent(aid: str, body: AgentPatch) -> dict:
    try:
        return registry.update_agent(aid, body).model_dump()
    except KeyError:
        raise HTTPException(404, "agent not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/settings")
def get_settings() -> dict:
    return registry.settings()


@app.put("/settings", dependencies=[Depends(require_admin)])
def put_settings(body: SettingsIn) -> dict:
    return registry.update_settings(body)


# ---------- reply templates (app/reply_templates.py) ----------

@app.get("/templates")
def list_templates() -> list[dict]:
    return [t.model_dump() for t in templates.all()]


@app.post("/templates", dependencies=[Depends(require_admin)])
def add_template(body: TemplateIn) -> dict:
    try:
        return templates.add(body).model_dump()
    except OverflowError:
        raise HTTPException(429, "too many templates")


@app.patch("/templates/{template_id}", dependencies=[Depends(require_admin)])
def update_template(body: TemplatePatch, template_id: str = Path_(pattern=r"^t\d{2,3}$")) -> dict:
    try:
        return templates.update(template_id, body).model_dump()
    except KeyError:
        raise HTTPException(404, "template not found")


@app.post("/tickets/{tid}/templates/{template_id}/fill")
def fill_template(tid: str, template_id: str = Path_(pattern=r"^t\d{2,3}$")) -> dict:
    """The template fitted to this ticket, for the editor. Nothing is saved: the agent edits and saves."""
    t = _get(tid)
    tpl = templates.get(template_id)
    if tpl is None or not tpl.active:
        raise HTTPException(404, "template not found")
    kb = get_kb()
    return template_filler.fill(tpl, t, registry.name(t.assigned_to or t.opened_by) or "",
                                {c["id"]: c for c in kb.chunks})


# ---------- knowledge base ----------

@app.get("/kb/docs")
def kb_docs() -> list[dict]:
    return get_kb().docs


@app.get("/kb/search")
def kb_search(q: str = Query(min_length=2, max_length=300), limit: int = Query(default=8, ge=1, le=20),
              mode: str = Query(default="auto", pattern="^(auto|keyword)$"),
              lang: str = Query(default="", pattern="^(|en|he)$"), customer: bool = False) -> dict:
    """auto = hybrid (embeddings + keywords) when the model is connected; keyword = BM25 only
    (used for search-as-you-type, so typing does not spend embedding calls).
    lang / customer filter by the document's language and whether it can be sent to a customer.
    Hybrid search covers the English documents the AI answers from; for a Hebrew query the Hebrew customer
    guides that match its words (up to 3) come first."""
    kb = get_kb()
    # over the per-minute limit, auto falls back to keywords without an error (the results stay useful)
    if pipeline is not None and mode == "auto" and lang != "he" and _search_limit.allow():
        try:
            mq = phi.masked(q)  # the query is embedded by the model; an agent may paste ticket text into it
            hits = pipeline.retrieve(mq, extra_keyword_query=mq, k=limit if not customer else 20)
            words = set(tokenize(q))
            by_id = {c["id"]: c for c in kb.chunks}
            results = [{**kb.result_meta(by_id[h["chunk_id"]]), "snippet": kb._snippet(h["text"], words),
                        "score": h["rrf"]} for h in hits if kb.doc_ok(h["doc_id"], lang, customer)][:limit]
            if results:
                top = results[0]["score"] or 1.0
                for r in results:
                    r["score"] = round(r["score"] / top, 3)
            if lang != "en" and HEB.search(q):  # a Hebrew query: the matching Hebrew guides come first
                guides = kb.search(q, 3, lang="he")["results"]
                results = guides + results[:max(limit - len(guides), 1)]
            return {"query": q, "terms": [], "glossary_terms": [], "results": results, "mode": "hybrid"}
        except ModelError as e:
            log.warning("semantic search failed, keyword only: %s", e)
    return {**kb.search(q, limit, lang=lang, customer_only=customer), "mode": "keyword"}


@app.get("/kb/pages/{doc_id}/{page}")
def kb_page(doc_id: str, page: int) -> dict:
    kb = get_kb()
    text = kb.page(doc_id, page)
    if text is None:
        raise HTTPException(404, "page not found")
    doc = next(d for d in kb.docs if d["id"] == doc_id)
    return {"doc_id": doc_id, "doc": doc["title"], "page": page, "pages": doc["pages"], "pdf": doc["pdf"], "text": text}
