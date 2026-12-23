"""What became of the model's draft: sent as is, edited, or discarded (decision 20, AI reliability).

The app has no "send" button: agents copy the answer into their mail or the customer portal. So the outcome is
recorded when the ticket is resolved, comparing the answer on the ticket at that moment with the draft the model
wrote (Ticket.model_answer). That is a proxy: it assumes the answer on the ticket is the one that went out.

  as_is      the answer is the model's draft (unchanged, or the same text up to spaces and line breaks)
  edited     the agent changed it, and the final answer is still mostly the draft (similarity >= EDITED_MIN)
  discarded  the agent deleted the draft or wrote a different answer (similarity below EDITED_MIN)
  None       there was no draft to judge (not analyzed, a clinical question, analysis failed)

Similarity is difflib's ratio on the whitespace-normalized texts: 1.0 the same, 0.0 nothing in common.
"""
import random
import re
from datetime import datetime
from difflib import SequenceMatcher
from typing import Optional

from .tickets import ReplyOutcome
from .versions import vkey

EDITED_MIN = 0.5
OUTCOMES = ("as_is", "edited", "discarded")
OUTCOME_HE = {"as_is": "נשלחה כמו שהיא", "edited": "נערכה", "discarded": "נזרקה"}
MAX_COMPARE = 6000  # characters: answers are much shorter; the cap keeps the comparison fast on any input


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def draft_of(t) -> str:
    """The model's draft. Tickets analyzed before model_answer existed still hold it in answer while the agent
    has not edited it."""
    return t.model_answer or (t.answer if t.answer_by == "model" else "")


def similarity(a: str, b: str) -> float:
    a, b = _norm(a)[:MAX_COMPARE], _norm(b)[:MAX_COMPARE]
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return round(SequenceMatcher(None, a, b, autojunk=False).ratio(), 3)


def outcome_of(t, at: datetime) -> Optional[ReplyOutcome]:
    draft = draft_of(t)
    if t.answer_status == "clinical" or not _norm(draft):  # the clinical reply is fixed text from code, not a draft
        return None
    if t.answer_by == "model":
        return ReplyOutcome(outcome="as_is", similarity=1.0, at=at)
    sim = similarity(draft, t.answer)
    if sim == 1.0:
        outcome = "as_is"
    elif sim >= EDITED_MIN:
        outcome = "edited"
    else:
        outcome = "discarded"
    return ReplyOutcome(outcome=outcome, similarity=sim, at=at)


# ---------- demo history (app/demo.py): no agent ever edited these, so the outcome is generated ----------

# share of (as_is, edited, discarded) per answer status
_DEMO_W = {"answered": (62, 30, 8), "partial": (30, 50, 20), "needs_more_info": (45, 40, 15),
           "not_in_docs": (5, 25, 70)}
_DEMO_HARD = {"installation_update", "performance_crash"}  # categories where agents rewrite more


def demo_outcome_for(t) -> Optional[ReplyOutcome]:
    """A fixed outcome for a resolved demo ticket, the same for the same id every time (its own random stream,
    so the rest of the demo history is unchanged). Older versions and hard categories get rewritten more, so
    the breakdown by version and category has something to show."""
    if not t.demo or t.status != "resolved" or not t.resolved_at or t.answer_status not in _DEMO_W:
        return None
    a, e, d = _DEMO_W[t.answer_status]
    if t.category in _DEMO_HARD:
        a, d = a - 10, d + 10
    try:
        old = bool(t.product_version) and vkey(t.product_version) < (4, 2, 0)
    except ValueError:
        old = False
    if old:
        a, d = a - 8, d + 8
    rng = random.Random(f"reply-{t.id}")
    outcome = rng.choices(OUTCOMES, weights=(max(a, 1), e, d))[0]
    sim = {"as_is": 1.0, "edited": round(rng.uniform(.55, .95), 3), "discarded": round(rng.uniform(.05, .45), 3)}[outcome]
    return ReplyOutcome(outcome=outcome, similarity=sim, at=t.resolved_at)
