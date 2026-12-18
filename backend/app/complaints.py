"""Possible regulatory complaints: the model reports facts, code sets the flag, a Tier 2 agent decides.

Why: a medical device maker must treat every report that a released device did not perform as it should as a
complaint, review it, and decide whether it has to be reported to the regulator (21 CFR 820.35 under the FDA's
QMSR from Feb 2026, ISO 13485 clause 8.2.2; reporting under 21 CFR 803). Support sees these reports first.
The flag only says "a person should look at this"; the decision and its reason are recorded by a person.

How: triage (rag.py) fills three facts: alleges_deficiency, patient_impact and a short quote. The level is
computed here, as urgency is computed from facts (rag.urgency_from_facts):
  none                    no deficiency alleged and no warning words
  possible_complaint      a deficiency is alleged, or a warning word is in the text
  potentially_reportable  a deficiency is alleged and a patient may have been or was harmed (possible_harm,
                          reported_harm, or measurements that may be wrong)
Warning words are a second net in code, for the case where the model says "no deficiency" but the ticket uses
a word that should always reach a person. They can raise the level to possible_complaint, never lower it.
The text the words are checked on is the masked text the model saw (app/phi.py), which keeps these words.
"""
import re
from typing import Optional

LEVELS = ("none", "possible_complaint", "potentially_reportable")
PATIENT_IMPACTS = ("none", "delay", "possible_harm", "reported_harm")
DECISIONS = ("complaint_reportable", "complaint_not_reportable", "not_complaint")
MIN_RATIONALE = 20
MAX_DECISIONS = 20

LEVEL_HE = {"none": "", "possible_complaint": "תלונה אפשרית", "potentially_reportable": "ייתכן אירוע מדווח"}
DECISION_HE = {"complaint_reportable": "תלונה, נדרש דיווח לרגולטור",
               "complaint_not_reportable": "תלונה, לא נדרש דיווח",
               "not_complaint": "לא תלונה"}
IMPACT_HE = {"none": "לא צוין מטופל", "delay": "עיכוב בטיפול במטופל",
             "possible_harm": "ייתכן נזק למטופל", "reported_harm": "דווח על נזק למטופל"}

# Words that should always reach a person. Hebrew forms with and without the common prefixes.
_WARN = [
    r"נפגע(?:ה)?", r"פציעה", r"נזק\s+למטופל", r"צילום\s+חוזר", r"חזרנו\s+על\s+(?:ה)?(?:צילום|הזרקה|בדיקה)",
    r"הזרקה\s+נוספת", r"(?:של|ל)מטופל\s+אחר", r"מטופלים\s+(?:התחלפו|הוחלפו)", r"החלפת\s+מטופלים",
    r"טיפול\s+שגוי", r"החלטה\s+(?:קלינית|טיפולית)\s+(?:על\s+סמך|לפי)",
    r"injur(?:y|ed|ies)", r"\bharm(?:ed)?\b", r"re-?acquir\w*", r"repeat(?:ed)?\s+(?:the\s+)?(?:acquisition|injection|run)",
    r"wrong\s+patient", r"(?:another|other|different)\s+patient'?s", r"patients?\s+(?:were\s+)?(?:mixed|swapped)",
    r"wrong\s+treatment", r"treated\s+(?:based\s+on|according\s+to)",
]
_WARN_RE = re.compile("|".join(f"(?:{w})" for w in _WARN), re.I)


def warning_words(text: str) -> list[str]:
    seen = []
    for m in _WARN_RE.finditer(text or ""):
        w = m.group(0).strip()
        if w.lower() not in (s.lower() for s in seen):
            seen.append(w)
    return seen[:5]


def level_of(alleges_deficiency: bool, patient_impact: str, measurements_may_be_wrong: bool,
             words: list[str]) -> str:
    harm = patient_impact in ("possible_harm", "reported_harm") or measurements_may_be_wrong
    if alleges_deficiency and harm:
        return "potentially_reportable"
    if alleges_deficiency or words or patient_impact == "reported_harm":
        return "possible_complaint"
    return "none"


def assess(facts: dict, text: str) -> dict:
    """The complaint part of triage, from the classify output and the text the model saw."""
    impact = facts.get("patient_impact")
    if impact not in PATIENT_IMPACTS:
        impact = "none"
    alleges = facts.get("alleges_deficiency") is True
    words = warning_words(text)
    level = level_of(alleges, impact, bool(facts.get("measurements_may_be_wrong")), words)
    evidence = " ".join(str(facts.get("complaint_evidence") or "").split())[:300] if level != "none" else ""
    return {"level": level, "alleges_deficiency": alleges, "patient_impact": impact, "evidence": evidence,
            "warning_words": words}


def flagged(t) -> bool:
    return t.complaint_ai is not None and t.complaint_ai.level != "none"


def last_decision(t) -> Optional[str]:
    return t.complaint_decisions[-1].decision if t.complaint_decisions else None


def state_of(t) -> str:
    """For the inbox filter: none | awaiting (flagged, no decision yet) | reportable | complaint | not_complaint."""
    d = last_decision(t)
    if d == "complaint_reportable":
        return "reportable"
    if d == "complaint_not_reportable":
        return "complaint"
    if d == "not_complaint":
        return "not_complaint"
    return "awaiting" if flagged(t) else "none"


FILTER_VALUES = ("flagged", "awaiting", "reportable", "decided")


def matches(t, value: str) -> bool:
    s = state_of(t)
    if value == "flagged":
        return flagged(t)
    if value == "awaiting":
        return s == "awaiting"
    if value == "reportable":
        return s == "reportable"
    if value == "decided":
        return bool(t.complaint_decisions)
    return True
