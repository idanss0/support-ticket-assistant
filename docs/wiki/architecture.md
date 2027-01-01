# Architecture

```
frontend (static SPA)  --HTTP-->  backend (FastAPI)
                                    |- tickets.py   ticket store: memory + write-through to Postgres
                                    |- db.py        Supabase Postgres (tickets, feedback, escalations)
                                    |- kb.py        document chunks + BM25 keyword search (+ Hebrew glossary, Hebrew prefixes)
                                    |- llm.py       Gemini over REST (generate JSON, embed), FakeProvider for tests
                                    |- rag.py       VectorIndex + hybrid retrieval + classify + answer
                                    |- phi.py       hides patient details before any text goes to the model
                                    '- main.py      endpoints
```

## Flow for one ticket
1. **Classify** (`rag.Pipeline.classify`): Gemini returns JSON with a fixed schema: category (8 values),
   the facts behind urgency, an English search query, the manual sections it picks, and a one-line reason.
   Urgency itself is computed in code from those facts by the guide's severity table (`urgency_from_facts`).
2. **Retrieve** (`rag.Pipeline.retrieve`): the English query is embedded and compared with the 156 chunk
   vectors (cosine). BM25 runs on the English query and on the original ticket text. The three rankings are
   merged with reciprocal rank fusion; the top 6 chunks go on, plus the first chunk of each section classify picked.
3. **Answer** (`rag.Pipeline.draft_answer`): Gemini gets only those chunks, numbered [c1]..[c6], and must
   answer in the ticket's language, mark each statement with its chunk id, and return a status.
   The server replaces the markers with document + page from the chunk metadata.
4. **Route**: clinical_question gets a fixed reply (to the physician) and no answer call; not_in_docs suggests
   escalation to Tier 2.

## Index
Built once per server start in a background thread (156 chunks), cached under /tmp by a hash of the chunk texts.
Chunks come from `scripts/build_kb.py` (one per section, one per table row, with PDF page numbers), which reads
the document list from `data/manuals/catalog.json`.

## Documents (2026-12-17)
- English, used for answers (`rag: true`): User and Service Guide (97 chunks), Release Notes 4.2 (16),
  IT and Network Deployment Guide (34, cited as "IT 2.4"), Knowledge Articles (9, cited as "KA 1.1").
- Hebrew customer guides (`rag: false`, `customer_ok: true`): update, license, sign-in, images, disk; 21 chunks.
  They are in the knowledge base screen and its search, never embedded and never in an answer.
- Two views of one knowledge base: `get_kb()` (all documents: KB screen, `/kb/search`, `/kb/docs`) and
  `get_rag_kb()` (English only: the Pipeline and `eval.py`).
- Each Hebrew guide lists the English sections it is based on (`covers`). `GET /tickets/{id}` returns
  `customer_docs`: the Hebrew guides whose covered sections the answer cited. The ticket page shows them under
  the sources ("מסמך ללקוח בעברית") with a PDF link and a copy-link button.
- `/kb/search` takes `lang` (en/he) and `customer=true`. A Hebrew query in hybrid mode puts up to 3 Hebrew guide
  keyword hits first; the rest is the usual hybrid search. Hebrew BM25 tokens also drop a 1-2 letter prefix
  (ו ה ב ל מ ש כ) and the plural endings ים/ות, so "ברישיון" finds "רישיון". English tokens are unchanged.
- References between documents are followed like guide sections: "see IT 5.2" or "KA 2.1" in a passage brings
  that section in as an extra passage.

## Env vars (backend)
| Var | Default | What |
|---|---|---|
| GEMINI_API_KEY | - | Gemini key. Without it the app runs with no model. |
| GEMINI_MODEL | gemini-3.5-flash-lite | generation model |
| GEMINI_EMBED_MODEL | gemini-embedding-001 | embedding model |
| GEMINI_FALLBACK_MODEL | gemini-3.1-flash-lite | used when the main model answers 503 (overloaded); "none" turns it off |
| EMBED_ITEMS_PER_MINUTE | 90 | texts embedded per minute; each text counts as one request on the free tier |
| ANALYZE_SEEDS_ON_START | 0 | 1 = classify the 20 sample tickets after start (about 40 model calls) |
| SEED_GAP_SECONDS | 8 | pause between sample tickets |
| MAX_MODEL_CALLS_PER_DAY | 400 | cap on Gemini calls per server per day (public demo, no sign-in) |
| ALLOWED_ORIGINS | * | frontend origins for CORS |
| ADMIN_KEY | - | Admin code for saving in the admin screens (agents, SLA). 8+ characters; unset or shorter = saving is off (503). Viewing stays open. Set only in Railway, never in the repo. |
| SIMILAR_MIN_SCORE | 0.89 | lowest similarity (cosine, 0-1) for a ticket to show under "פניות דומות" |
| GAP_JOIN_SCORE | 0.89 | lowest similarity for a ticket to join a knowledge gap group |
| DATABASE_URL | - | Postgres connection (Supabase shared pooler). Without it tickets live in memory only. See [database.md](database.md). |
| GEMINI_TEMPERATURE | - (model default) | set only to override; Google advises the default for Gemini 3 models |
| GEMINI_MIN_GAP_SECONDS | 0.5 | smallest pause between two model calls |
| FAKE_MODEL | - | 1 = a fake model that always returns the same answers (English), for local tries without a key |
| SEED_DEMO_TICKETS | - | 1 = add 400 demo tickets with no model calls (dashboard history). Dev and local only |
| ANALYZE_HOLDOUT_ON_START | 0 | 1 = run the held-out tickets through the flow after start and log ANALYSIS_JSON lines (not saved) |
| ANALYZE_FRESH_ON_START | 0 | 1 = run the fresh set F01-F15 through the flow after start and log ANALYSIS_JSON lines with the seconds per analysis (not saved). Meant for one run on the final version |
| HOLDOUT_VERSION | - | product version for held-out and fresh tickets that have none |
| CLASSIFY_COMPLAINTS_ON_START | 0 | 1 = run the labeled complaint set after start and log COMPLAINT_JSON lines (not saved) |

## Evaluation
`scripts/eval.py`, results in [evaluation.md](evaluation.md).

## Similar tickets and knowledge gaps (2026-12-17)
- app/similar.py: one vector per real ticket from its category and English search query (gemini-embedding-001,
  SEMANTIC_SIMILARITY, 768 dims), embedded in one batch call, cached in /tmp by a hash of the text, so a ticket is
  embedded again only when its query changes. GET /tickets/{id}/similar: up to 3 earlier real tickets at or above
  SIMILAR_MIN_SCORE, resolved first on a tie, with what was done (the sent answer, an agent's edit or the AI draft)
  and their citations. Demo tickets are left out on both sides: their texts and answers are canned.
- app/gaps.py: GET /dashboard/gaps takes the dashboard's filters (last 30 days by default) and groups the real
  "not in docs" tickets (partial=1 adds "partial") by the same vectors, greedy by closeness to a group's average.
  One Gemini call names every new group (Hebrew topic, title for the missing article, 3-5 questions it must answer);
  it gets no manual text and is told not to write steps or values. Names are cached per group (its ticket ids).
  Without a model the groups are the categories. POST /dashboard/gaps/refresh names them again, once a minute.

## Reply templates (2026-12-17)

`backend/app/reply_templates.py`. Templates are fixed replies the team reuses (acknowledgement, request for details,
hand-over to tier 2, closing, clinical referral, steps). Kept in the `settings` table under the key `reply_templates`
(no migration); 8 Hebrew and English defaults are saved when the key is missing. Never deleted, only deactivated;
at most 30. Viewing is open, adding and editing need the admin code (ניהול > תבניות).

Placeholders: `{requester}`, `{agent}`, `{version}`, `{ticket_id}`, `{steps}` (once at most). Anything else is refused.

"הכנסת תבנית" on the ticket page calls `POST /tickets/{id}/templates/{template_id}/fill`. Nothing is saved: the
text replaces the editor (the previous draft can be brought back) and the agent edits and saves it.
- Model fill: one Gemini call (one retry when the reply keeps a placeholder or is in the wrong language). It gets
  the template, the ticket and the ticket's own retrieved passages (top 6), keeps the template's wording, writes the
  reply in the ticket's language and writes `{steps}` only from the passages with [cN] markers, turned into
  citations as in rag.py. Clinical tickets get no passages. `<` and `>` in the ticket and template are swapped so
  the text cannot close a prompt tag. Markers for passages that were not given are dropped.
- Code fill: demo tickets, no model, a model error or a rejected reply, or more than 10 fills a minute (the app
  has no login, and each fill counts against MAX_MODEL_CALLS_PER_DAY). The four simple placeholders are filled;
  an unknown value and `{steps}` become a note in brackets, in the template's language.

## Attachments, subject and SLA on the ticket (2026-12-17)

`backend/app/attachments.py`. One file per request, the raw bytes as the body (no multipart library):
`POST /tickets/{id}/attachments?name=&by=`, `GET /tickets/{id}/attachments/{file_id}` (`?download=1` forces a
download), `DELETE /tickets/{id}/attachments/{file_id}?by=`. Each adds a history event.
- Allowed: PNG, JPG, GIF, WEBP, PDF, DOCX, XLSX, PPTX, TXT, LOG, CSV, ZIP, MP4. The extension picks the type and the
  first bytes must match it. Office files must be real Office packages and carry no macros or ActiveX; ZIP files
  may not be encrypted, hold more than 1000 entries, programs, scripts, macro files, SVG/HTML or other archives.
  Text must be UTF-8. SVG, HTML and old .doc/.xls are refused.
- Limits: 10MB a file (read with a cap, whatever Content-Length says), 10 a ticket (409), 100MB a schema (507).
- Download headers: `nosniff`, a sandbox CSP, `Content-Disposition` inline only for pictures (the ticket shows
  thumbnails), every other type downloads. The name is cleaned (no path, control or direction characters).
- Files are never sent to Gemini. The screen asks not to attach files with patient details.

Subject: a new ticket has a subject (3-150 characters) apart from its description. An empty subject (API callers,
old tickets) is still made from the text's first line. The model gets the subject only when the agent wrote one.
The language of the reply still comes from the description alone. `PATCH /tickets/{id}` takes `subject`.

SLA: `GET /tickets/{id}` and `GET /tickets` carry `sla` from `app/sla.py ticket_clock`: per part (first response,
resolution) the target, the minutes used (time waiting on the customer left out) and the minutes left while it
runs, plus `next` (the part the team works against now). `null` until the ticket has an urgency.

Screens (ideas taken from Zendesk and Jira, not a copy):
- Ticket page: a details panel on the side with the SLA box, status, handler, urgency, category and the read-only
  fields (on a phone it comes first, in two columns); the subject edits in place; files under the ticket text;
  one "פעילות" stream with the work notes and the history, filtered הכל / הערות / היסטוריה.
- New ticket: subject, description and a file picker; the files go up one by one after the ticket is saved.
- Inbox: a table from 1280px wide (8 columns, with the opened date since Dec 19), cards
  below; an SLA badge on open tickets; sort by last update and by closest to an SLA breach.

## Patient details hidden before the model (2026-12-18)
`app/phi.py` finds patient details in ticket text by rules and replaces them with numbered tags before the text
reaches Gemini: name, Israeli ID (a cue word, or 9 digits that pass the check digit), record or accession number,
date of birth (only after a birth cue; procedure dates stay), phone, email and DICOM study UIDs (standard UIDs that
start with 1.2.840.10008. stay). Hebrew tickets get Hebrew tags (`[שם 1]`, `[ת״ז 1]`), English tickets English
tags (`[NAME 1]`). The same value gets the same tag, so the model can still tell "the same patient" from "another".

Where it applies, every place ticket text goes to the model: analysis (`main.model_text`, also the held-out run),
gap names (`gaps.py`), the similar-ticket vector when a ticket has no search query yet (`similar.py`), the template
fill (`reply_templates.py`; the requester's name goes as `@@REQUESTER@@` and code puts the name back after the
fill) and hybrid search (`/kb/search`, the query is masked before it is embedded). Attachments never go to the
model. The ticket keeps the original text; nothing new is stored. `GET /tickets/{id}` adds `privacy`:
`found` (kind, count, Hebrew label, never the values) and `model_text` (what the model got, empty when nothing
was found). The ticket page shows a closed "פרטי מטופל הוסתרו" line under the text that opens the model's copy.

Limits: rules, not a trained model, so a name without a cue ("דוד כהן התקשר") or a detail written in an unusual
way can pass. Analyses saved before this change were made from the full text. `tests/test_phi.py` has a guard that
records every call to a fake model across all five paths and fails if a patient detail from the ticket is in it.

## Possible regulatory complaints (2026-12-18)
A medical device maker has to treat a customer report of a fault in the device as a complaint, record a decision
on it and decide whether it must be reported (FDA QMSR, 21 CFR 820.35(a), which brings in ISO 13485:2016 8.2.2;
reporting under 21 CFR 803). Support sees these first. The app flags them; a person decides (decision 18).

- `app/complaints.py`: the levels (`possible_complaint`, `potentially_reportable`), the decisions, a warning-word
  net in Hebrew and English (hurt, injury, repeat acquisition, wrong patient...) and `level_of()`, which turns the
  model's facts into a level. Same rule as urgency: the model extracts facts, code decides.
- The classify call asks four more facts: `alleges_deficiency`, `clinical_data_affected` (images, measurements,
  a report or the patient's identity lost, changed or degraded, or ArteriQ stopping mid-case), `patient_impact`
  (none, delay, possible_harm, reported_harm) and `complaint_evidence` (a short quote). The model sees the masked
  text (app/phi.py).
- `level_of`: alleged fault + possible or reported harm (or measurements that may be wrong) = possibly reportable;
  alleged fault that touched clinical data or a patient (a delay counts), a warning word, or reported harm alone =
  possible complaint. A fault that touched neither (slowness, install, sign-in, licence, print layout, a PACS error
  with nothing lost) is not flagged (decision 19). The warning words only raise the level.
- Warning words are harm and repeat-imaging signals only (hurt, injury, dissection, repeat acquisition, extra
  injection, wrong or another patient), not general fault words. A negation up to four words before a warning word
  in the same sentence cancels it ("לא נפגע", "אף מטופל לא נפגע", "no injury", "didn't need to re-acquire");
  "could not avoid", "no choice but", "לא הייתה ברירה" do not.
- Labeled set `data/tickets/complaint_tickets.json` (26 fictional tickets, Hebrew and English, with the expected
  facts and level). `tests/test_complaint_set.py` checks the code's half: correct facts + the net give the expected
  level, no reportable ticket missed, no warning word on a ticket expected "none". `scripts/eval_complaints.py`
  scores the model's half with GEMINI_API_KEY (misses on reportable tickets must be 0).
- On create the warning-word net runs before the model, so a ticket is flagged even when the model is off or
  fails; a successful analysis replaces that with the model's facts plus the same net.
- `POST /tickets/{id}/complaint-decision`: decision, rationale (20 to 2000 characters), by. Only an active Tier 2
  agent (403 otherwise); demo tickets refused; up to 20 decisions a ticket, never edited or deleted; the last one
  counts. A person can record a complaint on a ticket the flag missed.
- `PATCH /tickets/{id}` refuses to close a flagged ticket with no decision (400).
- `GET /tickets?complaint=flagged|awaiting|reportable|decided`; each row carries `complaint` (state). The dashboard
  ignores this filter and shows a card instead (`complaints`: flagged, awaiting, reportable, how often Tier 2
  agreed with the flag, and complaints people recorded that the flag missed).
- Screen: a box at the top of the ticket (level, patient impact, the quote, warning words, decision history and
  the decision form), "תלונה לבדיקה" / "לדיווח" badges in the inbox, the filter under "more filters", and a
  dashboard card whose numbers open the inbox.
- Limits: Tier 2 is self-declared (the app has no sign-in), so this records who said they decided, not who did.
  The negation check reads only the four words before a warning word: "injured? No." stays flagged, and an
  unusual negation can still be read as harm or miss one. A ticket can tell the model it is not a
  complaint; the warning words still run. The app is not a complaint-handling system and does not file reports.
