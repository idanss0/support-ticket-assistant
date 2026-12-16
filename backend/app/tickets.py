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

from pydantic import BaseModel, Field

from .db import Database

log = logging.getLogger("tickets")

Status = Literal["new", "open", "pending", "escalated", "resolved"]
Urgency = Literal["low", "medium", "high", "critical"]
CATEGORIES = ["dicom_images", "licensing", "installation_update", "performance_crash",
              "access", "analysis_reports", "clinical_question", "other"]
MAX_TICKETS = 300
HEB = re.compile(r"[֐-׿]")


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


class Ticket(BaseModel):
    id: str
    text: str
    subject: str
    language: Literal["he", "en"]
    requester: str = ""
    channel: Literal["phone", "email", "portal"] = "portal"
    sample: bool = False
    status: Status = "new"
    # filled by the model once the RAG flow exists; None = not analyzed yet
    category: Optional[str] = None
    urgency: Optional[Urgency] = None
    answer: str = ""
    answer_by: Literal["none", "model", "agent"] = "none"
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
    created_at: datetime
    updated_at: datetime


def make_subject(text: str, n: int = 70) -> str:
    first = text.strip().splitlines()[0]
    return first if len(first) <= n else first[: n - 1].rsplit(" ", 1)[0] + "…"


class TicketStore:
    def __init__(self, db: Optional[Database] = None) -> None:
        self._lock = threading.Lock()
        self._tickets: dict[str, Ticket] = {}
        self._next = 1
        self.db = db
        self.storage = "database" if db else "memory"
        self.db_error = ""  # last write error, shown on /health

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
                    self._next = self._max_number() + 1
                    log.info("loaded %d tickets from the database", len(rows))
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
            t = self._new(s["text"], requester="", channel=channels[i % 3], created=created, tid=s["id"])
            t.sample = True
        self._next = max(len(seeds), self._max_number()) + 1

    def _max_number(self) -> int:
        nums = [int(m.group(1)) for tid in self._tickets if (m := re.fullmatch(r"T(\d+)", tid))]
        return max(nums, default=0)

    def _new(self, text: str, requester: str, channel: str, created: datetime, tid: Optional[str] = None) -> Ticket:
        tid = tid or f"T{self._next:02d}"
        self._next += 1
        t = Ticket(id=tid, text=text.strip(), subject=make_subject(text), language="he" if HEB.search(text) else "en",
                   requester=requester.strip(), channel=channel, created_at=created, updated_at=created,
                   events=[Event(at=created, type="created", text="הפנייה התקבלה")])
        self._tickets[tid] = t
        return t

    # ---------- reads ----------

    def list(self) -> list[Ticket]:
        return sorted(self._tickets.values(), key=lambda t: t.created_at, reverse=True)

    def get(self, tid: str) -> Optional[Ticket]:
        return self._tickets.get(tid)

    # ---------- writes (memory first, then the database) ----------

    def create(self, text: str, requester: str = "", channel: str = "portal") -> Ticket:
        with self._lock:
            if len(self._tickets) >= MAX_TICKETS:
                raise OverflowError("store full")
            t = self._new(text, requester, channel, now())
        self.save(t)
        return t

    def touch(self, t: Ticket, type_: str, text: str) -> Ticket:
        """Add a history event and save the ticket."""
        t.updated_at = now()
        t.events.append(Event(at=t.updated_at, type=type_, text=text))
        self.save(t)
        return t

    def save(self, t: Ticket) -> None:
        self._write(lambda: self.db.upsert_tickets([self._row(t)]))

    def add_feedback(self, t: Ticket, helpful: bool, comment: str, event_text: str) -> Ticket:
        t.feedback = Feedback(helpful=helpful, comment=comment)
        t.updated_at = now()
        t.events.append(Event(at=t.updated_at, type="feedback", text=event_text))
        self._write(lambda: self.db.add_feedback(self._row(t), helpful, comment))
        return t

    def add_escalation(self, t: Ticket, reason: str, note: str, event_text: str) -> Ticket:
        t.escalation = Escalation(reason=reason, note=note, at=now())
        t.status = "escalated"
        t.updated_at = t.escalation.at
        t.events.append(Event(at=t.updated_at, type="escalated", text=event_text))
        self._write(lambda: self.db.add_escalation(self._row(t), t.escalation.tier, reason, note, t.escalation.at))
        return t

    def _write(self, fn) -> None:
        if self.db is None:
            return
        try:
            fn()
            self.db_error = ""
        except Exception as e:  # noqa: BLE001 - keep serving from memory, report on /health
            self.db_error = f"last write failed: {_short(e)}"
            log.error("database write failed: %s", _short(e))

    @staticmethod
    def _row(t: Ticket) -> dict:
        return t.model_dump(exclude={"feedback", "escalation"})


def _short(e: Exception) -> str:
    """Error text without the connection string."""
    return f"{type(e).__name__}: {str(e).splitlines()[0][:200]}" if str(e) else type(e).__name__


class TicketCreate(BaseModel):
    text: str = Field(min_length=5, max_length=4000)
    requester: str = Field(default="", max_length=120)
    channel: Literal["phone", "email", "portal"] = "portal"


class TicketUpdate(BaseModel):
    status: Optional[Status] = None
    answer: Optional[str] = Field(default=None, max_length=6000)
    category: Optional[Literal[tuple(CATEGORIES)]] = None  # type: ignore[valid-type]
    urgency: Optional[Urgency] = None


class FeedbackIn(BaseModel):
    helpful: bool
    comment: str = Field(default="", max_length=1000)


class EscalateIn(BaseModel):
    reason: Literal["not_in_docs", "clinical", "needs_remote_access", "bug_suspected", "other"]
    note: str = Field(default="", max_length=1000)
