"""Support ticket assistant - API.

Done: knowledge base search (keyword, see kb.py), ticket inbox in memory (tickets.py).
Not yet: the model. category, urgency and the suggested answer stay empty until the
RAG flow (classification + retrieval + answer with Gemini) is built. See docs/PRD.md.
"""
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .kb import get_kb
from .tickets import (CATEGORIES, EscalateIn, Escalation, FeedbackIn, Ticket, TicketCreate, TicketStore,
                      TicketUpdate, now)

load_dotenv()

app = FastAPI(title="Support Ticket Assistant", version="0.2.0")

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type"],
)

store = TicketStore()
store.seed(Path(__file__).parent / "kb" / "seed_tickets.json")

STATUS_HE = {"new": "חדשה", "open": "בטיפול", "pending": "ממתינה ללקוח", "escalated": "הועברה לדרג 2", "resolved": "נפתרה"}
REASON_HE = {"not_in_docs": "אין תשובה במסמכים", "clinical": "שאלה קלינית", "needs_remote_access": "דרושה גישה מרחוק",
             "bug_suspected": "חשד לבאג", "other": "אחר"}


def _get(tid: str) -> Ticket:
    t = store.get(tid)
    if not t:
        raise HTTPException(404, "ticket not found")
    return t


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": app.version, "model_connected": False}


@app.get("/meta")
def meta() -> dict:
    return {"categories": CATEGORIES, "statuses": list(STATUS_HE), "model_connected": False}


# ---------- tickets ----------

@app.get("/tickets")
def list_tickets(status: Optional[str] = None, urgency: Optional[str] = None,
                 category: Optional[str] = None, q: str = Query(default="", max_length=200)) -> list[dict]:
    out = []
    for t in store.list():
        if status and t.status != status:
            continue
        if urgency and t.urgency != urgency:
            continue
        if category and t.category != category:
            continue
        if q and q.lower() not in (t.text + " " + t.id + " " + t.requester).lower():
            continue
        out.append(t.model_dump(include={"id", "subject", "language", "requester", "channel", "sample", "status",
                                         "category", "urgency", "created_at", "updated_at", "answer_by"}))
    return out


@app.post("/tickets", response_model=Ticket)
def create_ticket(body: TicketCreate) -> Ticket:
    try:
        t = store.create(body.text, body.requester, body.channel)
    except OverflowError:
        raise HTTPException(429, "too many tickets in this demo, restart the server to reset")
    # TODO (RAG stage): classify + retrieve + draft answer here, set model_connected=True
    return t


@app.get("/tickets/{tid}")
def get_ticket(tid: str) -> dict:
    t = _get(tid)
    related = get_kb().search(t.text, limit=5)
    return {**t.model_dump(mode="json"), "related": related}


@app.patch("/tickets/{tid}", response_model=Ticket)
def update_ticket(tid: str, body: TicketUpdate) -> Ticket:
    t = _get(tid)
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
        t.status = body.status
        store.touch(t, "status", f"סטטוס: {STATUS_HE[body.status]}")
    return t


@app.post("/tickets/{tid}/feedback", response_model=Ticket)
def ticket_feedback(tid: str, body: FeedbackIn) -> Ticket:
    t = _get(tid)
    t.feedback.helpful = body.helpful
    t.feedback.comment = body.comment
    return store.touch(t, "feedback", "התשובה המוצעת סומנה: " + ("עזרה" if body.helpful else "לא עזרה"))


@app.post("/tickets/{tid}/escalate", response_model=Ticket)
def escalate(tid: str, body: EscalateIn) -> Ticket:
    t = _get(tid)
    t.escalation = Escalation(reason=body.reason, note=body.note, at=now())
    t.status = "escalated"
    return store.touch(t, "escalated", f"הועברה לדרג 2: {REASON_HE[body.reason]}")


@app.get("/stats")
def stats() -> dict:
    ts = store.list()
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


# ---------- knowledge base ----------

@app.get("/kb/docs")
def kb_docs() -> list[dict]:
    return get_kb().docs


@app.get("/kb/search")
def kb_search(q: str = Query(min_length=2, max_length=300), limit: int = Query(default=8, ge=1, le=20)) -> dict:
    return get_kb().search(q, limit)


@app.get("/kb/pages/{doc_id}/{page}")
def kb_page(doc_id: str, page: int) -> dict:
    kb = get_kb()
    text = kb.page(doc_id, page)
    if text is None:
        raise HTTPException(404, "page not found")
    doc = next(d for d in kb.docs if d["id"] == doc_id)
    return {"doc_id": doc_id, "doc": doc["title"], "page": page, "pages": doc["pages"], "pdf": doc["pdf"], "text": text}
