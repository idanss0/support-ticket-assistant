"""Ticket store: in memory, written through to Postgres (Supabase) when DATABASE_URL is set.

All reads come from memory. Every change is also written to the database, so tickets, analyses,
feedback and Tier 2 escalations survive a server restart (on Railway's free plan, every sleep).
On start the store loads the tickets from the database. An empty database (or no database) is filled
with the 20 sample tickets, without their expected answers.
If the database can't be reached on start, the app still runs, in memory only, and /health says so.
"""
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .admin import registry
from .attachments import Attachment
from .db import Database
from .evaluation import HOLDOUT_IDS
from .validate import clean_email, clean_phone
from .versions import guess_version  # noqa: F401 - used by the models below

log = logging.getLogger("tickets")

Status = Literal["new", "open", "pending", "escalated", "resolved"]
Urgency = Literal["low", "medium", "high", "critical"]
# How a ticket was resolved (required when it moves to "resolved"). Hebrew labels: RESOLUTION_HE in main.py.
RESOLUTION_CODES = ["docs_steps", "config_change", "software_update", "tier2_fix", "field_service", "user_training",
                    "referred", "no_fault_found", "duplicate", "no_response"]
NOTE_KINDS = ("note", "waiting", "reopen")
MAX_NOTES = 200  # per ticket: the app has no sign-in, so a script must not be able to grow one ticket without end
CATEGORIES = ["dicom_images", "licensing", "installation_update", "performance_crash",
              "access", "analysis_reports", "clinical_question", "other"]
MAX_TICKETS = 300
# the highest number among the held-out evaluation ids of the form T<n> (T35): new tickets start above it
_HOLDOUT_MAX = max((int(m.group(1)) for i in HOLDOUT_IDS if (m := re.fullmatch(r"T(\d+)", i))), default=0)
HEB = re.compile(r"[֐-׿]")

# The support agents live in app/admin.py (edited in the agents screen, kept in the database).
# The app has no login, so the agent who opens a ticket picks their name from the active agents.


def clean_agent(v: str) -> str:
    """An agent id for a new opener or handler: must be an active agent. Empty is allowed."""
    v = (v or "").strip()
    if v and v not in registry.active_ids():
        raise ValueError("agent: one of the active agents")
    return v


def agent_name(aid: str) -> str:
    return registry.name(aid) or aid


def now() -> datetime:
    return datetime.now(timezone.utc)


class Source(BaseModel):
    doc: str
    page: int
    doc_id: str = ""
    section: str = ""


class RetrievedChunk(BaseModel):
    """A manual chunk the retrieval step found for this ticket (shown in the UI, used by the evaluation)."""
    chunk_id: str
    doc_id: str
    doc: str
    section: str
    title: str
    page: int
    rrf: float = 0.0
    cosine: float = 0.0


class Feedback(BaseModel):
    helpful: Optional[bool] = None
    comment: str = ""


class Escalation(BaseModel):
    tier: int = 2
    reason: str
    note: str = ""
    at: datetime


class Event(BaseModel):
    at: datetime
    type: str
    text: str


class ComplaintAI(BaseModel):
    """What triage found about a possible complaint (app/complaints.py). Set again on every analysis."""
    level: Literal["none", "possible_complaint", "potentially_reportable"] = "none"
    alleges_deficiency: bool = False
    clinical_data_affected: bool = False  # images, measurements, reports or patient identity lost, wrong or degraded
    patient_impact: Literal["none", "delay", "possible_harm", "reported_harm"] = "none"
    evidence: str = ""                 # a short quote from the text the model saw
    warning_words: list[str] = []      # words the code net found (app/complaints.py)
    at: datetime


class ComplaintDecision(BaseModel):
    """A Tier 2 agent's decision on a possible complaint. Only added, never edited or deleted; the last one counts."""
    decision: Literal["complaint_reportable", "complaint_not_reportable", "not_complaint"]
    rationale: str
    by: str                            # agent id, Tier 2
    at: datetime


class Note(BaseModel):
    """An internal work note on a ticket: never part of the answer to the customer. Notes are only added, never
    edited or deleted (like an audit log). kind: note (free text), waiting (what the customer was asked for when the
    ticket moved to pending), reopen (why a resolved ticket was opened again)."""
    at: datetime
    by: str            # agent id
    text: str
    kind: str = "note"


class ReplyOutcome(BaseModel):
    """What became of the model's draft answer, recorded when the ticket is resolved (app/reply_outcome.py).
    as_is: the draft went out unchanged; edited: the agent changed it but kept most of it; discarded: the agent
    deleted it or wrote a different answer. similarity: 0..1 between the draft and the final answer."""
    outcome: Literal["as_is", "edited", "discarded"]
    similarity: float
    at: datetime


class StatusChange(BaseModel):
    """One step of the status history, used for the SLA clock (app/sla.py)."""
    status: str
    at: datetime


class Ticket(BaseModel):
    id: str
    text: str
    subject: str
    language: Literal["he", "en"]
    requester: str = ""          # requester's name
    requester_phone: str = ""
    requester_email: str = ""
    requester_site: str = ""     # hospital / site
    product_version: str = ""    # ArteriQ version installed at the site (app/versions.py), "" = not known
    channel: Literal["phone", "email", "portal"] = "portal"
    opened_by: str = ""          # agent id (AGENTS) who opened the ticket
    assigned_to: str = ""        # agent id who handles it, "" = not assigned
    sample: bool = False
    demo: bool = False           # generated demo history (app/demo.py), never sent to the model
    status: Status = "new"
    # filled by the model once the RAG flow exists; None = not analyzed yet
    category: Optional[str] = None
    urgency: Optional[Urgency] = None
    answer: str = ""
    answer_by: Literal["none", "model", "agent"] = "none"
    model_answer: str = ""       # the draft exactly as the model wrote it, kept when the agent edits the answer
    reply_outcome: Optional[ReplyOutcome] = None  # set when the ticket is resolved (app/reply_outcome.py)
    sources: list[Source] = []
    model_connected: bool = False
    # RAG details. answer_status: answered | partial | not_in_docs | needs_more_info | clinical
    answer_status: Optional[str] = None
    search_query: str = ""
    classification_reason: str = ""
    retrieved: list[RetrievedChunk] = []
    escalation_suggested: Optional[str] = None  # not_in_docs | clinical
    analyzed_at: Optional[datetime] = None
    analysis_error: str = ""
    model: str = ""
    feedback: Feedback = Feedback()
    escalation: Optional[Escalation] = None
    events: list[Event] = []
    notes: list[Note] = []       # internal work notes, oldest first
    attachments: list[Attachment] = []  # files on the ticket (app/attachments.py), oldest first
    complaint_ai: Optional[ComplaintAI] = None   # possible regulatory complaint, from triage
    complaint_decisions: list[ComplaintDecision] = []  # Tier 2 decisions, oldest first
    # filled when the ticket is resolved (required then), cleared when it is opened again
    resolution: str = ""         # what fixed it, written by the agent who closed the ticket
    resolution_code: Optional[str] = None  # one of RESOLUTION_CODES
    resolved_by: str = ""        # agent id
    status_history: list[StatusChange] = []
    first_response_at: Optional[datetime] = None  # first time the ticket left "new"
    resolved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


def make_subject(text: str, n: int = 70) -> str:
    lines = text.strip().splitlines()
    if not lines:
        return ""
    first = lines[0]
    return first if len(first) <= n else first[: n - 1].rsplit(" ", 1)[0] + "…"


class TicketStore:
    def __init__(self, db: Optional[Database] = None) -> None:
        self._lock = threading.Lock()
        self._tickets: dict[str, Ticket] = {}
        self._next = 1
        self.db = db
        self.storage = "database" if db else "memory"
        self.db_error = ""  # last write error, shown on /health
        # tickets whose last write failed: written again (their current row) before the next write, and
        # writes of other tables (feedback, escalation, demo history) kept whole, until the database takes them
        self._unsaved: set[str] = set()
        self._redo: list = []
        self._write_lock = threading.RLock()

    # ---------- start ----------

    def load(self, seed_path: Path) -> None:
        """Load the tickets from the database; seed the 20 samples if there are none."""
        if self.db is not None:
            try:
                rows = self.db.load_tickets()
                if rows:
                    for r in rows:
                        t = Ticket(**r)
                        self._tickets[t.id] = t
                    self._next = self._first_free()
                    log.info("loaded %d tickets from the database", len(rows))
                    if migrated := self.backfill_status_history():
                        log.info("built a status history for %d older tickets", migrated)
                    if n := self.backfill_samples(seed_path):
                        log.info("added requester and agent details to %d sample tickets", n)
                    return
                self.seed(seed_path)
                self.db.upsert_tickets([self._row(t) for t in self._tickets.values()])
                log.info("database was empty: saved the %d sample tickets", len(self._tickets))
                return
            except Exception as e:  # noqa: BLE001 - the demo keeps running without the database
                log.error("database unreachable, running in memory only: %s", _short(e))
                self.db, self.storage, self.db_error = None, "memory", f"database unreachable on start: {_short(e)}"
                self._tickets.clear()
        self.seed(seed_path)

    def seed(self, path: Path) -> None:
        seeds = json.loads(path.read_text(encoding="utf-8"))
        start = now()
        # spread the samples over the last 3 days, newest last; channels vary for a realistic inbox
        channels = ["phone", "email", "portal"]
        for i, s in enumerate(seeds):
            created = start - timedelta(minutes=(len(seeds) - i) * 205)
            t = self._new(s["text"], channel=channels[i % 3], created=created, tid=s["id"])
            t.sample = True
            _apply_seed_people(t, s)
        self._next = max(len(seeds) + 1, self._first_free())

    def backfill_samples(self, path: Path) -> int:
        """Sample tickets saved before the requester and agent fields existed get the fictional values
        from the seed file (only when opened_by is empty, so later edits stay). Returns how many changed."""
        seeds = {s["id"]: s for s in json.loads(path.read_text(encoding="utf-8"))}
        changed = []
        for t in self._tickets.values():
            s = seeds.get(t.id)
            if t.sample and not t.opened_by and s and s.get("opened_by"):
                _apply_seed_people(t, s)
                changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def backfill_status_history(self) -> int:
        """Tickets saved before the status history existed: "new" at creation and, if the status is now
        something else, a move to it at the last update (also used as first response, and as the
        resolution time if resolved). See docs/DASHBOARD_SPEC.md. Returns how many changed."""
        changed = []
        for t in self._tickets.values():
            if t.status_history:
                continue
            t.status_history = [StatusChange(status="new", at=t.created_at)]
            if t.status != "new":
                t.status_history.append(StatusChange(status=t.status, at=t.updated_at))
                t.first_response_at = t.updated_at
                if t.status == "resolved":
                    t.resolved_at = t.updated_at
            changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def backfill_versions(self) -> int:
        """Tickets saved before the version field existed get the version their site ran that day
        (app/versions.py). Tickets that say the site is still on 3.x stay without one. Returns how many changed."""
        changed = []
        for t in self._tickets.values():
            if t.product_version:
                continue
            v = guess_version(t.requester_site, t.text, t.created_at)
            if v:
                t.product_version = v
                changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def site_versions(self) -> dict[str, str]:
        """The version on each site's newest ticket that has one (the new-ticket form fills it in)."""
        out: dict[str, tuple] = {}
        for t in self._tickets.values():
            if t.requester_site and t.product_version:
                cur = out.get(t.requester_site)
                if cur is None or t.created_at > cur[0]:
                    out[t.requester_site] = (t.created_at, t.product_version)
        return {k: v for k, (_, v) in sorted(out.items())}

    def add_demo(self, tickets: list[Ticket]) -> int:
        """Add the generated demo history (app/demo.py) once: skipped if demo tickets already exist."""
        with self._lock:
            if any(t.demo for t in self._tickets.values()):
                return 0
            for t in tickets:
                self._tickets[t.id] = t
        self._write(lambda: self.db.insert_demo([self._row(t) for t in tickets],
                                                [(t.id, t.feedback.helpful, t.resolved_at) for t in tickets
                                                 if t.feedback.helpful is not None],
                                                [(t.id, t.escalation.tier, t.escalation.reason, t.escalation.note,
                                                  t.escalation.at) for t in tickets if t.escalation]),
                    [t.id for t in tickets], keep=True)
        return len(tickets)

    def _max_number(self) -> int:
        nums = [int(m.group(1)) for tid in self._tickets if (m := re.fullmatch(r"T(\d+)", tid))]
        return max(nums, default=0)

    def _first_free(self) -> int:
        """The next ticket number: above every ticket in the store and above the held-out evaluation ids
        (T21-T35, app/evaluation.py), so a real ticket opened on a database without them never takes one
        of those ids and is not treated as an evaluation ticket."""
        return max(self._max_number(), _HOLDOUT_MAX) + 1

    def _new(self, text: str, channel: str, created: datetime, tid: Optional[str] = None, subject: str = "",
             **people: str) -> Ticket:
        tid = tid or f"T{self._next:02d}"
        self._next += 1
        people = {k: (v or "").strip() for k, v in people.items()}
        opener = registry.name(people.get("opened_by", ""))
        t = Ticket(id=tid, text=text.strip(), subject=subject.strip() or make_subject(text), language="he" if HEB.search(text) else "en",
                   channel=channel, created_at=created, updated_at=created, **people,
                   events=[Event(at=created, type="created",
                                 text=f"הפנייה נפתחה על ידי {opener}" if opener else "הפנייה התקבלה")],
                   status_history=[StatusChange(status="new", at=created)])
        self._tickets[tid] = t
        return t

    # ---------- reads ----------

    def list(self) -> list[Ticket]:
        return sorted(self._tickets.values(), key=lambda t: t.created_at, reverse=True)

    def get(self, tid: str) -> Optional[Ticket]:
        return self._tickets.get(tid)

    # ---------- writes (memory first, then the database) ----------

    def create(self, text: str, requester: str = "", channel: str = "portal", subject: str = "", **people: str) -> Ticket:
        """people: requester_phone, requester_email, requester_site, product_version, opened_by, assigned_to
        (checked by TicketCreate). An empty subject is made from the text's first line."""
        with self._lock:
            if sum(1 for x in self._tickets.values() if not x.demo) >= MAX_TICKETS:
                raise OverflowError("store full")
            t = self._new(text, channel, now(), subject=subject, requester=requester, **people)
        self.save(t)
        return t

    def touch(self, t: Ticket, type_: str, text: str) -> Ticket:
        """Add a history event and save the ticket."""
        t.updated_at = now()
        t.events.append(Event(at=t.updated_at, type=type_, text=text))
        self.save(t)
        return t

    def set_status(self, t: Ticket, status: str, at: Optional[datetime] = None) -> None:
        """Change the status and keep the SLA fields up to date (no save; the caller saves)."""
        at = at or now()
        if status == t.status:
            return
        t.status = status
        t.status_history.append(StatusChange(status=status, at=at))
        if t.first_response_at is None and status != "new":
            t.first_response_at = at
        t.resolved_at = at if status == "resolved" else None

    def add_note(self, t: Ticket, by: str, text: str, kind: str = "note", save: bool = True) -> Note:
        n = Note(at=now(), by=by, text=text.strip(), kind=kind)
        t.notes.append(n)
        t.updated_at = n.at
        if save:
            self.save(t)
        return n

    def fill_demo_resolutions(self, resolve) -> int:
        """Resolved demo tickets saved before resolutions existed get one from resolve(t) -> (code, text)
        (app/demo.py, deterministic per ticket id). Returns how many changed."""
        changed = []
        for t in self._tickets.values():
            if t.demo and t.status == "resolved" and not t.resolution_code:
                t.resolution_code, t.resolution = resolve(t)
                t.resolved_by = t.assigned_to
                changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def fill_demo_reply_outcomes(self, fill) -> int:
        """Resolved demo tickets saved before reply outcomes existed get one from fill(t) (app/reply_outcome.py,
        deterministic per ticket id). Tickets that already have one are left as they are. Returns how many changed."""
        changed = []
        for t in self._tickets.values():
            if t.demo and t.status == "resolved" and t.reply_outcome is None:
                t.reply_outcome = fill(t)
                if t.reply_outcome is not None:
                    changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def shift_demo_to(self, at: datetime) -> timedelta:
        """Move every time on every demo ticket by the same delta, so the newest demo activity is at `at` (run on
        each start). The history is generated once, when it is seeded; without this it ages, and the default
        30-day dashboard empties and its SLA share falls day by day. Gaps between steps stay as they were, so
        every count and SLA result is the same as on the day it was seeded. Saved like place_demo_at_risk.
        Returns the delta (zero when the history is already current, within a minute, or there is none)."""
        with self._lock:
            demo = [t for t in self._tickets.values() if t.demo]
            if not demo:
                return timedelta(0)
            dumps = [t.model_dump() for t in demo]
            delta = at - max(_latest(d) for d in dumps)
            if delta < timedelta(minutes=1):
                return timedelta(0)
            moved = [Ticket.model_validate(_shift(d, delta)) for d in dumps]
            for t in moved:
                self._tickets[t.id] = t
        self._write(lambda: self.db.upsert_tickets([self._row(t) for t in moved]), [t.id for t in moved])
        return delta

    def place_demo_at_risk(self, shifts) -> "list[str]":
        """Move every time on a few demo tickets by the same delta (app/team.py demo_at_risk_shifts), so their
        SLA clock sits near its target now. Gaps between steps stay as they were. Demo tickets only."""
        changed = []
        for t, delta in shifts:
            if not t.demo or not delta:
                continue
            moved = Ticket.model_validate(_shift(t.model_dump(), delta))
            self._tickets[t.id] = moved
            changed.append(moved)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return [t.id for t in changed]

    def fill_demo_complaints(self, fill) -> int:
        """Demo tickets get their complaint flag and decisions from fill(t) (app/demo.py complaint_for,
        deterministic per ticket id). Run on every start, so a change to the rule reaches the stored demo history;
        a ticket whose flag and decisions come out the same (times aside) is left as it was and not written.
        Demo tickets refuse decisions from people, so nothing typed is lost. Returns how many changed."""
        kinds = ("complaint_flag", "complaint_decision")

        def gist(t):
            c = t.complaint_ai.model_dump(exclude={"at"}) if t.complaint_ai else None
            return c, [(d.decision, d.by, d.rationale) for d in t.complaint_decisions]

        changed = []
        for t in (x for x in self._tickets.values() if x.demo):
            old = (t.complaint_ai, t.complaint_decisions, t.events)
            had = t.complaint_ai is not None
            before = gist(t)
            t.complaint_ai, t.complaint_decisions = None, []
            t.events = [e for e in t.events if e.type not in kinds]
            fill(t)
            if had and gist(t) == before:
                t.complaint_ai, t.complaint_decisions, t.events = old
            else:
                changed.append(t)
        if changed:
            self._write(lambda: self.db.upsert_tickets([self._row(t) for t in changed]), [t.id for t in changed])
        return len(changed)

    def attachment_bytes(self) -> int:
        return sum(a.size for t in self._tickets.values() for a in t.attachments)

    def add_attachment(self, t: Ticket, a: Attachment, data: bytes, event_text: str) -> None:
        """The file's bytes and the ticket row are written together (one transaction in the database)."""
        from .attachments import files
        t.attachments.append(a)
        t.updated_at = a.at
        t.events.append(Event(at=a.at, type="attachment", text=event_text))
        try:
            files.put(self.db, self._row(t), a, data)
        except Exception:
            t.attachments.remove(a)
            t.events.pop()
            raise

    def remove_attachment(self, t: Ticket, a: Attachment, event_text: str) -> None:
        """The file's bytes are deleted and the ticket row saved in one transaction; memory changes only after."""
        from .attachments import files
        before, events_len, updated = list(t.attachments), len(t.events), t.updated_at
        t.attachments = [x for x in t.attachments if x.id != a.id]
        t.updated_at = now()
        t.events.append(Event(at=t.updated_at, type="attachment", text=event_text))
        try:
            files.delete(self.db, self._row(t), a.id)
        except Exception:
            t.attachments, t.updated_at = before, updated
            del t.events[events_len:]
            raise

    def save(self, t: Ticket) -> None:
        self._write(lambda: self.db.upsert_tickets([self._row(t)]), [t.id])

    def add_feedback(self, t: Ticket, helpful: bool, comment: str, event_text: str) -> Ticket:
        t.feedback = Feedback(helpful=helpful, comment=comment)
        t.updated_at = now()
        t.events.append(Event(at=t.updated_at, type="feedback", text=event_text))
        self._write(lambda: self.db.add_feedback(self._row(t), helpful, comment), [t.id], keep=True)
        return t

    def add_escalation(self, t: Ticket, reason: str, note: str, event_text: str) -> Ticket:
        t.escalation = Escalation(reason=reason, note=note, at=now())
        self.set_status(t, "escalated", t.escalation.at)
        t.updated_at = t.escalation.at
        t.events.append(Event(at=t.updated_at, type="escalated", text=event_text))
        esc = t.escalation
        self._write(lambda: self.db.add_escalation(self._row(t), esc.tier, reason, note, esc.at), [t.id], keep=True)
        return t

    def _write(self, fn, ids=(), keep: bool = False) -> None:
        """Run one database write. ids: the tickets it writes. If it fails, the app keeps serving from memory,
        the ids are remembered and their current rows written again before the next write (keep=True keeps fn
        itself too, for a write that also adds a row to another table). db_error stays set until every failed
        write has gone through."""
        if self.db is None:
            return
        with self._write_lock:
            self._retry_failed()
            try:
                fn()
            except Exception as e:  # noqa: BLE001 - keep serving from memory, report on /health
                self._unsaved.update(ids)
                if keep:
                    self._redo.append(fn)
                self._failed(e)
                return
            self._unsaved.difference_update(ids)  # just written with the current row
            if not self._unsaved and not self._redo:
                self.db_error = ""

    def _retry_failed(self) -> None:
        if self._redo:
            pending, self._redo = self._redo, []
            for i, fn in enumerate(pending):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    self._redo = pending[i:]
                    self._failed(e)
                    return
        if self._unsaved:
            rows = [self._row(self._tickets[i]) for i in sorted(self._unsaved) if i in self._tickets]
            try:
                if rows:
                    self.db.upsert_tickets(rows)
            except Exception as e:  # noqa: BLE001
                self._failed(e)
                return
            log.info("wrote %d tickets whose earlier write had failed", len(rows))
            self._unsaved.clear()

    def _failed(self, e: Exception) -> None:
        self.db_error = f"last write failed: {_short(e)}"
        log.error("database write failed (%d tickets and %d other writes wait for a retry): %s",
                  len(self._unsaved), len(self._redo), _short(e))

    @staticmethod
    def _row(t: Ticket) -> dict:
        return t.model_dump(exclude={"feedback", "escalation"})


PEOPLE_FIELDS = ("requester", "requester_phone", "requester_email", "requester_site", "opened_by", "assigned_to")


def _apply_seed_people(t: Ticket, s: dict) -> None:
    """Fictional requester and agent details of a sample ticket (data/tickets/sample_tickets.json)."""
    r = s.get("requester") or {}
    t.requester = r.get("name", "")
    t.requester_phone = r.get("phone", "")
    t.requester_email = r.get("email", "")
    t.requester_site = r.get("site", "")
    t.opened_by = s.get("opened_by", "") if s.get("opened_by") in registry.ids() else ""
    t.assigned_to = s.get("assigned_to", "") if s.get("assigned_to") in registry.ids() else ""
    if t.opened_by and t.events and t.events[0].type == "created":
        t.events[0].text = f"הפנייה נפתחה על ידי {agent_name(t.opened_by)}"


def _short(e: Exception) -> str:
    """Error text without the connection string."""
    return f"{type(e).__name__}: {str(e).splitlines()[0][:200]}" if str(e) else type(e).__name__


class _PeopleChecks(BaseModel):
    """Basic validation of the requester's contact details and the agent ids (create and update)."""

    @field_validator("requester_phone", check_fields=False)
    @classmethod
    def _phone(cls, v):
        return None if v is None else clean_phone(v)

    @field_validator("requester_email", check_fields=False)
    @classmethod
    def _email(cls, v):
        return None if v is None else clean_email(v)

    @field_validator("opened_by", "assigned_to", check_fields=False)
    @classmethod
    def _agent(cls, v):
        return None if v is None else clean_agent(v)

    @field_validator("product_version", check_fields=False)
    @classmethod
    def _version(cls, v):
        if v is None:
            return v
        v = v.strip()
        if v not in registry.versions():
            raise ValueError("product_version: one of the versions in the settings")
        return v

    @field_validator("subject", check_fields=False)
    @classmethod
    def _subject(cls, v):
        if v is None:
            return v
        v = " ".join(v.split())  # one line: the subject is shown in lists and headers
        if v and len(v) < 3:
            raise ValueError("subject: at least 3 characters")
        return v

    @field_validator("requester", "requester_site", check_fields=False)
    @classmethod
    def _strip(cls, v):
        return None if v is None else v.strip()


class TicketCreate(_PeopleChecks):
    # the form asks for a short subject and the description apart; an API call without a subject gets one
    # from the text's first line
    subject: str = Field(default="", max_length=150)
    text: str = Field(min_length=5, max_length=4000)
    requester: str = Field(default="", max_length=120)
    requester_phone: str = Field(default="", max_length=30)
    requester_email: str = Field(default="", max_length=254)
    requester_site: str = Field(default="", max_length=120)
    product_version: str = Field(max_length=20)  # required: the version installed at the site
    channel: Literal["phone", "email", "portal"] = "portal"
    # every new ticket has an opener; with no handler picked, the opener handles it (same as the form)
    opened_by: str = Field(max_length=40)
    assigned_to: str = Field(default="", max_length=40)

    @field_validator("text")
    @classmethod
    def _text(cls, v):
        # spaces and line breaks alone pass min_length but leave no text (and no subject) to work with
        if not v.strip():
            raise ValueError("text: empty")
        return v

    @model_validator(mode="after")
    def _opener_and_handler(self):
        if not self.opened_by:
            raise ValueError("opened_by: required, one of the agents")
        if not self.assigned_to:
            self.assigned_to = self.opened_by
        return self


class TicketUpdate(_PeopleChecks):
    subject: Optional[str] = Field(default=None, max_length=150)
    status: Optional[Status] = None
    answer: Optional[str] = Field(default=None, max_length=6000)
    category: Optional[Literal[tuple(CATEGORIES)]] = None  # type: ignore[valid-type]
    urgency: Optional[Urgency] = None
    # requester details can be corrected; assigned_to "" takes the ticket off the agent. opened_by stays as created.
    requester: Optional[str] = Field(default=None, max_length=120)
    requester_phone: Optional[str] = Field(default=None, max_length=30)
    requester_email: Optional[str] = Field(default=None, max_length=254)
    requester_site: Optional[str] = Field(default=None, max_length=120)
    product_version: Optional[str] = Field(default=None, max_length=20)
    assigned_to: Optional[str] = Field(default=None, max_length=40)
    # resolving (status "resolved") needs a resolution and its code; resolved_by defaults to the handler.
    # On a ticket that is already resolved they correct the documented resolution.
    resolution: Optional[str] = Field(default=None, max_length=2000)
    resolution_code: Optional[Literal[tuple(RESOLUTION_CODES)]] = None  # type: ignore[valid-type]
    resolved_by: Optional[str] = Field(default=None, max_length=40)
    # an optional note that goes with a status change: what the customer was asked for (pending), why the
    # ticket was opened again (from resolved). Saved as a work note.
    status_note: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("status")
    @classmethod
    def _not_escalated(cls, v):
        # an escalation needs its reason and Tier 2 record, which only the escalate endpoint writes
        if v == "escalated":
            raise ValueError('status "escalated" is not set here: use POST /tickets/{id}/escalate with a reason')
        return v

    @field_validator("resolved_by")
    @classmethod
    def _resolver(cls, v):
        return None if v is None else clean_agent(v)


class ComplaintDecisionIn(BaseModel):
    """POST /tickets/{id}/complaint-decision. The server also checks that `by` is a Tier 2 agent."""
    decision: Literal["complaint_reportable", "complaint_not_reportable", "not_complaint"]
    rationale: str = Field(min_length=1, max_length=2000)
    by: str = Field(min_length=1, max_length=40)

    @field_validator("by")
    @classmethod
    def _by(cls, v):
        v = clean_agent(v)
        if not v:
            raise ValueError("by: required, one of the active agents")
        return v

    @field_validator("rationale")
    @classmethod
    def _rationale(cls, v):
        return v.strip()


class NoteIn(BaseModel):
    by: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("by")
    @classmethod
    def _by(cls, v):
        v = clean_agent(v)
        if not v:
            raise ValueError("by: required, one of the active agents")
        return v

    @field_validator("text")
    @classmethod
    def _text(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("text: empty")
        return v


class FeedbackIn(BaseModel):
    helpful: bool
    comment: str = Field(default="", max_length=1000)


class EscalateIn(BaseModel):
    reason: Literal["not_in_docs", "clinical", "needs_remote_access", "bug_suspected", "other"]
    note: str = Field(default="", max_length=1000)


def _latest(value):
    """The latest datetime inside a ticket dump (shift_demo_to)."""
    if isinstance(value, datetime):
        return value
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    found = [x for x in (_latest(v) for v in items) if x is not None]
    return max(found, default=None)


def _shift(value, delta):
    """Every datetime inside a ticket dump, moved by delta (shift_demo_to, place_demo_at_risk)."""
    if isinstance(value, datetime):
        return value + delta
    if isinstance(value, dict):
        return {k: _shift(v, delta) for k, v in value.items()}
    if isinstance(value, list):
        return [_shift(v, delta) for v in value]
    return value
