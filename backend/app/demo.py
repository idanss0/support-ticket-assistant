"""Demo history for the team manager dashboard (docs/DASHBOARD_SPEC.md).

About 400 fictional tickets spread over the last 6 months, with first responses, waits on the customer,
Tier 2 escalations, resolutions and agent feedback. Everything is generated here with a fixed random seed:
no call goes to the model, the answers are short canned texts marked as demo answers, and every ticket has
demo=True and an id that starts with D. Sites, people, emails (.example) and phones (x-000-xxxx) are made up.
"""
import random
from datetime import datetime, timedelta
from typing import Optional

from .sla import DEFAULT_TARGETS as TARGETS  # demo history is generated against the spec's targets
from .versions import version_at
from .complaints import DECISION_HE, LEVEL_HE, level_of, warning_words
from .tickets import (ComplaintAI, ComplaintDecision, Escalation, Event, Feedback, StatusChange, Ticket, agent_name,
                      make_subject)

COUNT = 400
DAYS = 180
SEED = 1717

URGENCY_W = {"critical": 6, "high": 18, "medium": 46, "low": 30}
CATEGORY_W = {"dicom_images": 18, "performance_crash": 18, "analysis_reports": 16, "installation_update": 14,
              "access": 14, "licensing": 10, "other": 6, "clinical_question": 4}
# share of answers the manuals do not cover, per category (the rest: answered / partial / needs more info)
NOT_IN_DOCS = {"installation_update": .24, "performance_crash": .22, "dicom_images": .12, "access": .08,
               "analysis_reports": .08, "licensing": .05, "other": .30}
STATUS_HE = {"new": "חדשה", "open": "בטיפול", "pending": "ממתינה ללקוח", "escalated": "הועברה לדרג 2", "resolved": "נפתרה"}
REASON_HE = {"not_in_docs": "אין תשובה במסמכים", "clinical": "שאלה קלינית", "needs_remote_access": "דרושה גישה מרחוק",
             "bug_suspected": "חשד לבאג"}

# fictional sites: (name, email domain, phone prefix, language, weight)
SITES = [
    ("מרכז רפואי הדרים", "hadarim-med", "03", "he", 14),
    ("המרכז הרפואי שפלה", "shfela-mc", "08", "he", 11),
    ("בית החולים נווה צפון", "neve-tzafon", "04", "he", 10),
    ("מרכז הלב כרמל מערב", "carmel-west", "04", "he", 9),
    ("מרכז רפואי גבעת אלון", "givat-alon", "02", "he", 8),
    ("בית החולים עמק הירדן", "emek-hayarden", "04", "he", 6),
    ("המרכז הרפואי חוף דרום", "hof-darom", "08", "he", 6),
    ("בית החולים מעלה השחר", "maale-hashahar", "02", "he", 4),
    ("מכון הלב ים התיכון", "yam-hatichon", "09", "he", 4),
    ("Riverside Heart Institute", "riverside-heart", "555", "en", 8),
    ("St. Aldric Medical Center", "st-aldric", "555", "en", 7),
    ("Northgate Cardiac Center", "northgate-cardiac", "555", "en", 5),
    ("Lakeview Regional Hospital", "lakeview-regional", "555", "en", 4),
    ("Harbor Point Medical", "harbor-point", "555", "en", 3),
]
HE_FIRST = ["רונית", "אבי", "מיכל", "יואב", "שירה", "דוד", "נועה", "אלון", "טל", "הילה", "גיל", "ענבל", "עידו", "ליאת", "רועי"]
HE_LAST = ["שגיא", "לוי", "ברק", "אורן", "גולן", "דהן", "שמיר", "קורן", "אלמוג", "רז", "נחום", "פרץ"]
EN_FIRST = ["Laura", "Mark", "Priya", "James", "Elena", "Tom", "Grace", "Omar", "Nina", "Paul"]
EN_LAST = ["Whitfield", "Okafor", "Brennan", "Castillo", "Lindqvist", "Moreau", "Hale", "Tanaka"]
HE_ROLES = ["טכנאי/ת צנתורים", "אחראי/ת מערכות מידע", "אח/ות צנתורים", "פיזיקאי/ת רפואי/ת"]

TEXTS = {
    "dicom_images": {
        "he": ["הסרטים מהצנתור האחרון לא מגיעים מה-PACS לתחנה, הסטטוס נשאר בהמתנה.",
               "התמונות נפתחות מפוקסלות אחרי הייבוא מהאנגיוגרף.",
               "חסרות סדרות בבדיקה שהתקבלה מה-PACS, רק חלק מהזוויות מופיעות.",
               "שליחת סדרה חזרה ל-PACS נכשלת עם שגיאת חיבור.",
               "שם המטופל לא מופיע בכותרת התמונה אחרי הייבוא."],
        "en": ["Runs from today's case are not arriving from PACS, the study stays pending.",
               "Imported cine loops look pixelated on the workstation.",
               "Send to PACS fails with an association error.",
               "Some series are missing after a query/retrieve from PACS."],
    },
    "performance_crash": {
        "he": ["המערכת נורא איטית בפתיחת בדיקה, לוקח כמעט דקה.",
               "התוכנה קופאת כשלוחצים על ייצוא.",
               "מקבלים הודעה שאין מספיק זיכרון באמצע ניתוח.",
               "התחנה נסגרת לבד אחרי עדכון הלילה.",
               "גלילה בין פריימים נתקעת בסרטים ארוכים."],
        "en": ["The workstation freezes when exporting a report.",
               "Opening a study takes almost a minute since this morning.",
               "Application closes unexpectedly during QCA analysis.",
               "Out of memory warning when loading long runs."],
    },
    "analysis_reports": {
        "he": ["הדוח לא נשמר אחרי שסוגרים את הבדיקה.",
               "המדידות נראות שונות מהמדידות הידניות, איך מכיילים?",
               "הלוגו של בית החולים לא מופיע בדוח המודפס.",
               "פתיחת דוח לוקחת הרבה זמן להיטען.",
               "איך מוסיפים שדה הערות לתבנית הדוח?"],
        "en": ["Report template lost our custom fields after the update.",
               "How do we recalibrate the catheter for QCA measurements?",
               "Printed report is cut off on the right side.",
               "Can we export the report as PDF to a network folder?"],
    },
    "installation_update": {
        "he": ["העדכון לגרסה 4.2 נעצר באמצע עם שגיאה.",
               "צריך להתקין את התוכנה על תחנה חדשה בחדר 3.",
               "אחרי העדכון התוסף של הדוחות לא נטען.",
               "השירות ברקע לא עולה אחרי הפעלה מחדש של השרת."],
        "en": ["The 4.2 update stops halfway with an installer error.",
               "We need to install the software on a new review station.",
               "Background service does not start after a server reboot."],
    },
    "access": {
        "he": ["למה אני עף מהמערכת כל הזמן בלי סיבה?",
               "משתמש חדש לא מצליח להתחבר, כתוב שהסיסמה לא תקינה.",
               "איך נותנים הרשאת עריכת דוחות לרופא מתמחה?",
               "החשבון ננעל אחרי כמה ניסיונות התחברות."],
        "en": ["Users get logged out every few minutes.",
               "New fellow cannot sign in, password rejected.",
               "How do I give report editing rights to a resident?"],
    },
    "licensing": {
        "he": ["הודעה שהרישיון יפוג בעוד 7 ימים, איך מחדשים?",
               "מודול ה-QCA מופיע כלא מורשה.",
               "הוספנו תחנה ואין לה רישיון."],
        "en": ["License expiry warning on two stations.",
               "QCA module shows as unlicensed after the update.",
               "How many concurrent users does our license allow?"],
    },
    "clinical_question": {
        "he": ["האם לפי המדידה הזאת כדאי להכניס סטנט?",
               "איזה ערך FFR נחשב משמעותי אצל מטופל כזה?"],
        "en": ["Based on this stenosis value, should we stent?",
               "What FFR cutoff should we use for this patient?"],
    },
    "other": {
        "he": ["אפשר לקבל הדרכה לצוות החדש?",
               "איפה מוצאים את מדריך המשתמש בעברית?",
               "רוצים לשנות את שם התחנה במערכת."],
        "en": ["Can we schedule a training session for new staff?",
               "Where can I find the release notes for 4.2?",
               "We want to rename a station in the system."],
    },
}

ANSWER = {
    "he": {"answered": "תשובת דמו: הצעדים לפתרון מופיעים במדריך, בפרק המתאים לנושא הפנייה.",
           "partial": "תשובת דמו: המדריך מכסה חלק מהבעיה. מומלץ לבדוק גם את הגדרות התחנה.",
           "not_in_docs": "תשובת דמו: אין תשובה במסמכים. מומלץ להעביר לדרג 2.",
           "needs_more_info": "תשובת דמו: צריך פרטים נוספים מהלקוח (גרסה, הודעת שגיאה וצילום מסך).",
           "clinical": "תשובת דמו: זו שאלה קלינית, והיא לא נענית בתמיכה. מעבירים לגורם הקליני."},
    "en": {"answered": "Demo answer: the steps are in the manual section that covers this issue.",
           "partial": "Demo answer: the manual covers part of this. Also check the station settings.",
           "not_in_docs": "Demo answer: the manuals do not cover this. Suggest Tier 2.",
           "needs_more_info": "Demo answer: we need more details (version, error message, screenshot).",
           "clinical": "Demo answer: this is a clinical question and support does not answer it."},
}


def _pick(rng: random.Random, weights: dict):
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _answer_status(rng: random.Random, category: str) -> str:
    if category == "clinical_question":
        return "clinical"
    nid = NOT_IN_DOCS[category]
    return _pick(rng, {"not_in_docs": nid, "answered": (1 - nid) * .70, "partial": (1 - nid) * .23,
                       "needs_more_info": (1 - nid) * .07})


def _minutes(rng: random.Random, target: int, on_time: float, skew: float = 1.0) -> float:
    """A duration that meets the target with probability on_time, otherwise overruns it.
    skew > 1 puts most of the on-time durations well inside the target."""
    if rng.random() < on_time:
        return target * (.03 + .89 * rng.random() ** skew)
    return target * rng.uniform(1.08, 2.6)


def generate(now: datetime, count: int = COUNT, seed: int = SEED) -> list[Ticket]:
    rng = random.Random(seed)
    tier1 = {"dana": 40, "yossi": 35, "maya": 25}
    site_w = {s[0]: s[4] for s in SITES}
    site_by = {s[0]: s for s in SITES}
    out: list[Ticket] = []
    for i in range(count):
        # more tickets in recent months (growing install base), any hour, busier in the daytime
        day = int(DAYS * (rng.random() ** 1.25))
        hour = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 2, 3, 6, 9, 10, 10, 9, 8, 9, 9, 8, 7, 5, 4, 3, 3, 2, 2, 1])[0]
        created = (now - timedelta(days=day)).replace(hour=hour, minute=rng.randrange(60), second=rng.randrange(60),
                                                      microsecond=0)
        if created > now:
            created -= timedelta(days=1)
        site, domain, prefix, site_lang, _ = site_by[_pick(rng, site_w)]
        lang = site_lang if rng.random() < .9 else ("en" if site_lang == "he" else "he")
        category = _pick(rng, CATEGORY_W)
        urgency = _pick(rng, URGENCY_W)
        if category == "clinical_question" and urgency == "low":
            urgency = "medium"
        text = rng.choice(TEXTS[category][lang])
        status_ans = _answer_status(rng, category)
        suggested = status_ans if status_ans in ("not_in_docs", "clinical") else None
        escalate = rng.random() < (.85 if suggested else .08)
        reason = suggested or rng.choice(["needs_remote_access", "bug_suspected"])
        opener = _pick(rng, tier1)
        handler = rng.choice(["omer", "lior"]) if escalate else opener
        if site_lang == "he":
            name = f"{rng.choice(HE_FIRST)} {rng.choice(HE_LAST)}"
            phone = f"{prefix}-000-{rng.randrange(1000, 9999)}"
        else:
            name = f"{rng.choice(EN_FIRST)} {rng.choice(EN_LAST)}"
            phone = f"555-01{rng.randrange(10, 99)}"
        email = f"user{rng.randrange(100, 999)}@{domain}.example"

        # ---- timeline (minutes of active time; a wait on the customer pauses the clock) ----
        resp_t, res_t = TARGETS[urgency]
        first = _minutes(rng, resp_t, .86, skew=2.2)
        total = max(first + 5, _minutes(rng, res_t, .87))
        steps: list[tuple[str, datetime]] = [("new", created), ("open", created + timedelta(minutes=first))]
        stuck = day > 3 and rng.random() < .025  # a few old tickets stay open (the backlog)
        if escalate:
            at = created + timedelta(minutes=first + (total - first) * rng.uniform(.1, .4))
            steps.append(("escalated", at))
            steps.append(("resolved", created + timedelta(minutes=total)))
        else:
            if rng.random() < .3:
                a1 = (total - first) * rng.uniform(.15, .6)
                wait = rng.uniform(60, 48 * 60)
                p = created + timedelta(minutes=first + a1)
                steps.append(("pending", p))
                steps.append(("open", p + timedelta(minutes=wait)))
                end = created + timedelta(minutes=total + wait)
            else:
                end = created + timedelta(minutes=total)
            steps.append(("resolved", end))
        if stuck:
            steps = steps[:-1]
        steps = [(s, at) for s, at in steps if at <= now]

        analyzed = created + timedelta(seconds=rng.randrange(20, 90))
        events = [Event(at=created, type="created", text=f"הפנייה נפתחה על ידי {agent_name(opener)}"),
                  Event(at=analyzed, type="analyzed", text=f"סיווג דמו: {category}, {urgency}")]
        escalation: Optional[Escalation] = None
        for s, at in steps[1:]:
            if s == "escalated":
                escalation = Escalation(reason=reason, at=at, note="העברת דמו")
                events.append(Event(at=at, type="escalated", text=f"הועברה לדרג 2: {REASON_HE[reason]}"))
                events.append(Event(at=at, type="assigned", text=f"שויכה ל{agent_name(handler)}"))
            else:
                events.append(Event(at=at, type="status", text=f"סטטוס: {STATUS_HE[s]}"))
        status = steps[-1][0]
        first_response_at = steps[1][1] if len(steps) > 1 else None
        resolved_at = steps[-1][1] if status == "resolved" else None
        feedback = Feedback()
        if status == "resolved" and status_ans in ("answered", "partial") and rng.random() < .55:
            feedback = Feedback(helpful=rng.random() < (.82 if status_ans == "answered" else .55))
            events.append(Event(at=resolved_at, type="feedback",
                                text="התשובה המוצעת סומנה: " + ("עזרה" if feedback.helpful else "לא עזרה")))
        if escalation is None:
            handler = opener  # the escalation did not happen yet (still before it in time)

        out.append(Ticket(
            id=f"D{i + 1:03d}", text=text, subject=make_subject(text), language=lang,
            requester=name, requester_phone=phone, requester_email=email, requester_site=site,
            product_version=version_at(site, created),
            channel=_pick(rng, {"phone": 35, "email": 30, "portal": 35}),
            opened_by=opener, assigned_to=handler, demo=True, status=status, category=category, urgency=urgency,
            answer=ANSWER[lang][status_ans], answer_by="model", answer_status=status_ans,
            escalation_suggested=suggested, analyzed_at=analyzed, model="demo",
            classification_reason="demo history, no model call", feedback=feedback, escalation=escalation,
            events=sorted(events, key=lambda e: e.at),
            status_history=[StatusChange(status=s, at=at) for s, at in steps],
            first_response_at=first_response_at, resolved_at=resolved_at,
            created_at=created, updated_at=steps[-1][1],
        ))
        t = out[-1]
        if t.status == "resolved":
            t.resolution_code, t.resolution = resolution_for(t)
            t.resolved_by = t.assigned_to
        complaint_for(t, now)
    return out


# Canned resolutions for the demo history, one per code and language. Generic on purpose: no steps, settings or
# values that the manuals don't have.
RESOLUTION_TEXT = {
    "docs_steps": {"he": "בוצעו השלבים מהמדריך יחד עם המשתמש, והבעיה נפתרה. הלקוח אישר.",
                   "en": "Went through the guide's steps with the user and the issue was fixed. Customer confirmed."},
    "config_change": {"he": "תוקנה הגדרה בתחנה לפי המדריך. נבדק עם המשתמש שהכול עובד.",
                      "en": "Corrected a workstation setting per the guide. Checked with the user that it works."},
    "software_update": {"he": "האתר עודכן לגרסה המומלצת, והבעיה לא חזרה אחרי העדכון.",
                        "en": "The site was updated to the recommended version and the issue did not return."},
    "tier2_fix": {"he": "דרג 2 איתר את הגורם ותיקן בחיבור מרחוק. הלקוח אישר שהבעיה נפתרה.",
                  "en": "Tier 2 found the cause and fixed it over remote access. Customer confirmed."},
    "field_service": {"he": "נשלח טכנאי לאתר והוחלף רכיב חומרה בתחנה. נבדק אחרי ההחלפה.",
                      "en": "A field engineer visited the site and replaced a hardware part. Tested after the swap."},
    "user_training": {"he": "המערכת עבדה כמצופה. הודרך המשתמש איך לבצע את הפעולה.",
                      "en": "The system worked as designed. Showed the user how to do it."},
    "referred": {"he": "שאלה קלינית: הלקוח הופנה לרופא המטפל, לפי הנוהל.",
                 "en": "Clinical question: the customer was referred to the treating physician, per procedure."},
    "no_fault_found": {"he": "לא שוחזרה תקלה בבדיקה משותפת. סוכם עם הלקוח לפתוח פנייה חדשה אם יחזור.",
                       "en": "Could not reproduce in a joint check. Agreed to open a new ticket if it returns."},
    "duplicate": {"he": "כפילות של פנייה פתוחה מאותו אתר. הטיפול ממשיך בפנייה המקורית.",
                  "en": "Duplicate of an open ticket from the same site. Handled in the original ticket."},
    "no_response": {"he": "לא התקבלה תשובה מהלקוח אחרי שלוש פניות. נסגרה, ואפשר לפתוח מחדש.",
                    "en": "No reply from the customer after three attempts. Closed, can be reopened."},
}


# What usually closes a ticket of each category when the first line handled it (no escalation), so the demo
# doesn't close a training request with "setting changed" or a login problem with a hardware swap.
CLOSE_MIX = {
    "dicom_images": {"docs_steps": 40, "config_change": 35, "no_fault_found": 10, "user_training": 5,
                     "duplicate": 5, "no_response": 5},
    "performance_crash": {"docs_steps": 30, "config_change": 30, "software_update": 15, "no_fault_found": 15,
                          "duplicate": 5, "no_response": 5},
    "analysis_reports": {"user_training": 35, "docs_steps": 35, "config_change": 20, "duplicate": 5,
                         "no_response": 5},
    "installation_update": {"docs_steps": 40, "software_update": 30, "config_change": 20, "duplicate": 5,
                            "no_response": 5},
    "access": {"config_change": 40, "docs_steps": 30, "user_training": 20, "duplicate": 5, "no_response": 5},
    "licensing": {"docs_steps": 60, "config_change": 25, "duplicate": 10, "no_response": 5},
    "other": {"user_training": 45, "docs_steps": 35, "config_change": 15, "no_response": 5},
}
HARDWARE = {"dicom_images", "performance_crash", "installation_update"}  # where a field visit makes sense


def resolution_for(t: Ticket) -> tuple[str, str]:
    """A resolution code and canned text for a resolved demo ticket, the same for the same ticket id every time
    (its own random stream, so the rest of the demo history is unchanged)."""
    rng = random.Random(f"resolution-{t.id}")
    if t.category == "clinical_question" or t.answer_status == "clinical":
        code = "referred"
    elif t.escalation is not None:
        w = ({"tier2_fix": 55, "software_update": 15, "field_service": 15, "config_change": 15}
             if t.escalation.reason == "bug_suspected" else
             {"tier2_fix": 45, "config_change": 30, "field_service": 15, "no_fault_found": 10})
        if t.category not in HARDWARE:
            w["tier2_fix"] += w.pop("field_service")
        code = _pick(rng, w)
    elif t.answer_status == "needs_more_info":
        code = _pick(rng, {"no_response": 40, "docs_steps": 30, "user_training": 30})
    else:
        code = _pick(rng, CLOSE_MIX.get(t.category, CLOSE_MIX["other"]))
    return code, RESOLUTION_TEXT[code][t.language]


# ---------- possible complaints (app/complaints.py) ----------
# A demo text alleges a deficiency when it reports something broken, not a question or a request. The facts are
# the ones a correct triage would give, and the level comes from the same rule as live tickets
# (complaints.level_of), so a fault that touched no clinical data (slow, installer, print layout, PACS connection)
# is not flagged. Two texts can touch a patient (measurements that differ, the patient's name missing from the
# images): those are "may be reportable". Decisions are by the Tier 2 agents, with short canned reasons; every
# resolved flagged ticket has one, because a flagged ticket can't be closed without it.
COMPLAINT_CATEGORIES = {"dicom_images", "performance_crash", "analysis_reports", "installation_update"}
PATIENT_TEXTS = ("המדידות נראות שונות", "שם המטופל לא מופיע")
CLINICAL_DATA_TEXTS = PATIENT_TEXTS + (
    "Imported cine loops look pixelated", "התמונות נפתחות מפוקסלות", "Some series are missing", "חסרות סדרות",
    "הדוח לא נשמר", "Application closes unexpectedly during QCA", "התחנה נסגרת לבד")
NOT_A_REPORT = ("איך", "How", "Can ", "צריך", "We need")
DECISION_TEXT = {
    "complaint_reportable": {"he": "נבדק מול הנוהל: תקלה שעלולה להשפיע על החלטה טיפולית. הועבר לצוות הרגולציה לדיווח.",
                             "en": "Checked against the procedure: a fault that could affect a treatment decision. "
                                   "Passed to regulatory for reporting."},
    "complaint_not_reportable": {"he": "תלונה על תקלה במוצר, ללא השפעה על מטופל. נרשמה במערכת התלונות, לא נדרש דיווח.",
                                 "en": "Product fault, no effect on a patient. Logged as a complaint, no report needed."},
    "not_complaint": {"he": "אחרי בדיקה: הבעיה מחוץ למוצר (רשת או הגדרות האתר). לא תלונה.",
                      "en": "After review: the cause is outside the product (network or site setup). Not a complaint."},
}


def complaint_for(t: Ticket, now: datetime) -> None:
    """The complaint flag and decisions of a demo ticket, from its own random stream (the rest of the demo history
    is unchanged)."""
    rng = random.Random(f"complaint-{t.id}")
    alleges = t.category in COMPLAINT_CATEGORIES and not t.text.startswith(NOT_A_REPORT) and (
        not t.text.rstrip().endswith("?") or t.text.startswith(PATIENT_TEXTS))
    patient = t.text.startswith(PATIENT_TEXTS)
    data = alleges and t.text.startswith(CLINICAL_DATA_TEXTS)
    impact = "possible_harm" if patient else "none"
    level = level_of(alleges, impact, False, warning_words(t.text), data)
    t.complaint_ai = ComplaintAI(level=level, alleges_deficiency=alleges, clinical_data_affected=data,
                                 patient_impact=impact,
                                 evidence=t.text[:120] if level != "none" else "", at=t.analyzed_at)
    if level != "none":
        t.events.append(Event(at=t.analyzed_at, type="complaint_flag",
                              text=f"סומנה: {LEVEL_HE[level]}. נציג/ת דרג 2 צריך/ה להחליט ולתעד."))
    # who decides, and when: before the close for a resolved ticket, otherwise most open ones are decided already
    if level == "none":
        # a few the flag missed: Tier 2 found a product fault after an escalation and logged it as a complaint
        missed = t.status == "resolved" and t.escalation is not None and rng.random() < .2
        if not missed:
            return
        decision = "complaint_not_reportable"
    else:
        if t.status != "resolved" and rng.random() < .35:
            return  # still waiting for a decision
        w = ({"complaint_reportable": 30, "complaint_not_reportable": 60, "not_complaint": 10} if patient else
             {"complaint_reportable": 3, "complaint_not_reportable": 62, "not_complaint": 35})
        decision = _pick(rng, w)
    end = t.resolved_at or now
    at = t.analyzed_at + (end - t.analyzed_at) * rng.uniform(.3, .9)
    by = t.assigned_to if t.assigned_to in ("omer", "lior") else rng.choice(["omer", "lior"])
    t.complaint_decisions = [ComplaintDecision(decision=decision, rationale=DECISION_TEXT[decision][t.language],
                                               by=by, at=at)]
    t.events.append(Event(at=at, type="complaint_decision",
                          text=f"החלטת תלונה: {DECISION_HE[decision]} ({agent_name(by)})"))
    t.events.sort(key=lambda e: e.at)
