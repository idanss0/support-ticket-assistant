"""Support ticket assistant - API skeleton.

v1 target: POST /tickets -> category + urgency + answer grounded in manuals + sources.
Right now /tickets returns a stub so the frontend and the deploy can be tested end to end.
"""
import os
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()

app = FastAPI(title="Support Ticket Assistant", version="0.1.0")

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class TicketIn(BaseModel):
    text: str = Field(min_length=5, max_length=4000)


class Source(BaseModel):
    doc: str
    page: int


class TicketOut(BaseModel):
    category: str
    urgency: Literal["low", "medium", "high", "critical"]
    answer: str
    sources: list[Source]
    stub: bool = False


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": app.version}


@app.post("/tickets", response_model=TicketOut)
def create_ticket(ticket: TicketIn) -> TicketOut:
    # TODO (Dec 22-27): classify with the LLM, retrieve from ChromaDB, answer only from retrieved chunks.
    return TicketOut(
        category="other",
        urgency="low",
        answer=f"[stub] קיבלתי פנייה באורך {len(ticket.text)} תווים. החיבור למודל עוד לא בנוי.",
        sources=[],
        stub=True,
    )
