# Decisions

Confirmed by Idan on 2026-12-16.

1. Domain: technical support for cath lab imaging analysis software (QCA, LV analysis) used in hospitals.
   Knowledge base: a FICTIONAL product, "ArteriQ Workstation 4.2" by the fictional "Northwind Cardio Imaging": a 17-page User and Service Guide and 5-page Release Notes (data/manuals/).
   Why fictional: no public manual of real cath lab software with troubleshooting exists (only FDA 510(k) summaries, brochures, DICOM conformance statements).
   Rule: no information from Idan's workplace, ever (no real error codes, ticket text, customer names).
2. Language: ticket in Hebrew or English, answer in the ticket's language, documents in English. The classification call also returns an English search query for retrieval.
3. LLM + embeddings: Google Gemini (key from the course rerank exercise). Generation: the flash-lite model used in the course. Embeddings: gemini-embedding-001 (check for a newer one at build time). Free tier has rate limits, so the index is built once with retry/backoff. OpenAI as fallback.
4. Categories (8): dicom_images, licensing, installation_update, performance_crash, access, analysis_reports, clinical_question, other.
   Urgency follows the guide's severity table (section 12.2, page 16): critical = live procedure affected or measurements may be wrong; high = system unusable, no procedure; medium = function fails, workaround exists; low = question or request.
   clinical_question is never answered, only routed to the physician.

5. Interface (2026-12-16, Idan asked for a friendlier UI with the options usual in support tools).
   Screens: inbox (filters, counters), ticket view (manual classification, reply editor, helpful/not helpful,
   escalate to Tier 2 with a reason, history, related knowledge base passages with "insert into reply"),
   new ticket (with live knowledge base suggestions), knowledge base (search, page view, PDF, table of contents).
   Built before the RAG flow, against Yonatan's advice of one end-to-end flow first. To limit the cost, the UI
   only uses real endpoints, and every field the model will fill (category, urgency, answer, sources) already exists.
   Knowledge base search is keyword search (BM25) for now, with a small Hebrew-to-English glossary.
   It is a stopgap and the RAG stage replaces it with embeddings, behind the same /kb/search endpoint.
   Tickets are kept in memory (no database, PRD section 5) and reset when the server restarts.
   scripts/build_kb.py copies what the services need from data/ into backend/app/kb and frontend/manuals,
   because each Railway service builds only from its own folder.

6. RAG flow (2026-12-16).
   Flow per ticket: classify (1 model call: category, urgency, English search query) -> hybrid retrieval
   -> answer (1 model call that sees only the top 6 chunks) -> sources. Clinical questions skip the answer call.
   Retrieval is hybrid: Gemini embeddings (cosine) + the existing BM25, merged with reciprocal rank fusion.
   Why hybrid: error codes (AQ-203) and screen messages are exact strings, which keywords find best;
   paraphrases ("the software is stuck" vs "freezes") are what embeddings find best.
   Vector store: a numpy array in memory, not ChromaDB. The corpus was 113 chunks then (156 English chunks now), so exact search takes
   microseconds and a vector database adds a dependency and nothing else. Swapping in ChromaDB is a small
   change in rag.py (VectorIndex) if the course expects it.
   Models (checked 2026-12-16 on ai.google.dev): generation gemini-3.5-flash-lite (stable), embeddings
   gemini-embedding-001 at 768 dimensions with RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY task types.
   gemini-embedding-2 exists; not used yet because it has no task types. Both models are env vars.
   Gemini is called over REST with httpx, not the SDK: two endpoints, no extra package.
   Citations: the model marks [c1], [c2] in the text; the server turns them into "(User and Service Guide, p. 14)"
   from chunk metadata. Page numbers never come from the model's own text.
   Routing: answer_status answered | partial | not_in_docs | needs_more_info | clinical.
   not_in_docs and clinical suggest escalation (reason prefilled); the agent decides.
   Analysis runs on POST /tickets, and on first open for the sample tickets. A model error is stored on the
   ticket (analysis_error, retry button), the request never fails. An answer the agent wrote is never overwritten.
   Without GEMINI_API_KEY the app runs as before: keyword search, manual classification.

7. Database for tickets (2026-12-16).
   Tickets, analyses, feedback and Tier 2 escalations are saved in Supabase Postgres (free plan, Frankfurt).
   Why: on Railway's free plan the server sleeps, and everything in memory was lost, so a ticket opened in the
   morning was gone by the presentation. The manual index (embeddings) is not stored: it is rebuilt from the
   manuals on start.
   Why Supabase and not Railway Postgres: the table editor shows the saved tickets in the presentation, and
   Railway's free credit stays for the two servers.
   Design: memory stays the read path (fast, the same code as before); every change is written through to the
   database, and the store loads from it on start. Feedback and escalations are history tables (one row per
   click / handoff); the ticket shows the latest. Ticket history (events), sources and retrieved chunks are jsonb.
   dev and main share one Supabase project but not data: schema "dev" for the dev environment, "public" for main
   (the demo), each written by its own role that can only touch its own three tables. A test on dev can't change
   the demo data. One project, because the free plan allows two active projects per organization.
   Connection: the shared pooler (Supavisor, IPv4, session mode). The direct database host is IPv6 only.
   Driver: psycopg 3, no Supabase SDK (plain SQL, and the Data API is not used at all).
   If the database can't be reached on start (for example the project is paused), the app still starts,
   in memory, and /health shows storage "memory" with the error. A failed write is logged and shown on /health;
   the request still succeeds.

8. Requester contact details and agents (2026-12-16). The agent list part is replaced by 9.
   Idan opened a ticket and found no place for the requester's phone or email, and no record of which support
   agent opened it. Added: requester (name), requester_site (hospital or site), requester_phone,
   requester_email, opened_by, assigned_to.
   Agents: the app has no login, so the agent picks their name from a fixed list of five fictional agents
   (three Tier 1, two Tier 2) in backend/app/tickets.py (AGENTS), served by /meta. The browser remembers the
   last choice. A real system would take the agent from the sign-in; a login was not worth the time for the
   course demo. opened_by is set once; assigned_to can change on the ticket page (history event each time).
   Validation (server and form): phone = digits, spaces and + - ( ) . with 7 to 15 digits; email = one @ and a
   dot in the domain, plain characters only (safe inside a mailto: link); agent ids from the list. The form requires a name, a phone or an email, and the opener.
   Since 2026-12-17 the API also requires opened_by on a new ticket, and sets assigned_to to the opener when
   none is given, as the form does (Idan asked that every ticket have both). Requester details stay optional
   in the API. Existing tickets on main and dev were filled the same day (high and critical to Tier 2).
   Sample tickets: fictional requesters in data/tickets/sample_tickets.json (copied to seed_tickets.json, still
   without the expected answers). Email domains end in .example (reserved, never real); Israeli numbers use
   0-000-xxxx (no subscriber number starts with 0), US numbers 555-01xx (reserved for fiction).
   Rows saved before the change get these values on start, only where opened_by is empty, so later edits stay.

9. Agent management and settings (2026-12-17, Idan accepted the defaults).
   Agents moved from a fixed list in code to the agents table: name, tier 1/2, email, active. An agent is
   deactivated, never deleted, so tickets and the dashboard keep their history. Inactive agents are left out of
   every "pick an agent" list (new ticket, assignment) but stay in the inbox and dashboard filters, marked.
   The server refuses a new ticket or an assignment to an inactive agent, and refuses to deactivate the last
   active one (409). Limit 50 agents.
   Settings: SLA targets per urgency (response and resolution, 5 minutes to 30 days, response <= resolution).
   A change applies to the whole history: the dashboard recalculates every ticket with the new targets. Categories
   are not editable, because the classifier's enum and the evaluation depend on them.
   Protection: no login in this app, so saving in the admin screens needs an admin code (ADMIN_KEY on the
   server, sent in the X-Admin-Key header, compared with hmac.compare_digest). Reading stays open. Unset or
   shorter than 8 characters = saving is off (503). 5 wrong codes from one caller in 10 minutes = 429 for 10
   minutes (caller = last X-Forwarded-For entry, which Railway's proxy sets). The browser keeps the code in
   sessionStorage for that tab only. This protects a public demo from casual edits; it is not user management.

10. Product version on tickets (2026-12-17, Idan accepted the defaults).
   Every ticket carries the ArteriQ version installed at the hospital, picked from a list kept in settings
   (4.1.2, 4.2.0, 4.2.1, 4.2.2, 4.2.3). It is required on a new ticket (API and form) and must be on the list;
   the form fills it in from the site's newest ticket until the agent picks one, with a note to check with the
   caller. A version taken off the list can no longer be picked, and tickets that already have it keep it.
   Tickets saved before the field existed, and the demo history, get the version their site would have run that
   day: fictional release days per version and a fixed lag per site (a hash of the site name, 10 to 189 days),
   so the answer is the same on every start. A ticket whose text says the site is still on 3.x (T12: "upgrade
   from version 3.8") is left without a version and shows as "unknown": guessing a 4.x version would contradict
   the ticket. The inbox filters by version (including "unknown") and the dashboard has a breakdown by version
   with drill-down. The release days are invented; the release notes themselves have no dates.


11. Version-aware answers (2026-12-17, Idan accepted the defaults).
   The ticket's version goes to triage and to the answer step. Whether a release notes passage applies is
   worked out in code, not left to the model: for a fixed issue (release notes 2, "Version: X") and a known issue
   with a range (release notes 3, "Affects: A to B") the passage gets a "Version check" line that says whether
   the installed version already has the fix, is older than the fix, or falls in the affected range. Comparing
   version strings is the kind of thing models get wrong, and a wrong "update to 4.2.2" sends a hospital
   through an upgrade for nothing. The answer rules then say: use a fixed or known issue only when it is the
   same problem as the ticket; name the fix version and recommend updating only when it is newer than the
   installed one; never say a version fixes something unless a passage says so; with an unknown version, name
   the fix version and ask for theirs (Help > About). A first version also passed up to 2 fixed or known issue
   passages from ranks 7 to 12 to the answer step. The dev run showed it was not needed (on all six version
   tickets the release note ranked first) and that it did harm (T23, "not enough memory", was told its problem
   was fixed in 4.2.2, which fixed a different memory problem), so only the top 6 go to the answer. The version is cleaned against the version pattern before it reaches a prompt,
   so a free-text value can't carry instructions. Changing a ticket's version does not re-run the analysis; the
   screen says the draft was written for the old version and offers a re-analysis.

   Follow-up (2026-12-17, runs 15-17, Idan asked to fix V05 before main): two more answer rules. A cause or
   step is left out when the ticket itself rules out its situation (one user or some cases affected while the
   rest work), and vague tickets rule nothing out. After a fix in a newer version, a stopgap is added only if a
   passage gives one for the same problem. Reason: V05 (one user, AQ-604) was given the emergency account
   meant for when nobody can sign in. A broader first wording ("only if it fits the ticket") stripped the
   checks from a vague ticket (T30), so it was narrowed.

12. More documents, and Hebrew guides for customers (2026-12-17, Idan accepted the defaults).
   Added an IT and network deployment guide and short knowledge articles in English, and five one-page Hebrew
   guides that an agent can send to a customer (update, license, sign-in, images not arriving, disk full). The
   Hebrew guides are written for a customer, not translated word for word, and each names the English sections
   it is based on. The AI still answers only from the English documents: they are the source of truth, and a
   second language in the passages would make "answer in the ticket's language" and the citations harder to
   keep right. The Hebrew guides reach the agent another way: when the answer cites a section a guide covers,
   the ticket offers that guide. The knowledge base screen shows a language tag and "אפשר לשלוח ללקוח", and its
   search works in Hebrew. The new documents deliberately leave out the 12 topics that are "not in docs" in the
   test sets, so those tickets still test that path. PDFs are generated from the .md files by
   scripts/build_pdfs.py (reportlab, python-bidi), with fixed build settings so the same source gives the same
   bytes, and a layout file per Hebrew PDF because text extracted from an RTL PDF comes out reversed.

13. Dark mode with a manual switch (2026-12-17, Idan asked for dark mode on every screen; defaults chosen by Claude).
   The app already turned dark when the device was set to dark (a `prefers-color-scheme` block in style.css), but
   there was no way to choose. Now a three-way switch, אוטומטי / בהיר / כהה, sits at the bottom of the side menu on a
   computer and in the header of ניהול on every screen size (the phone hides the side menu's footer). The choice is
   kept in the browser's localStorage only, so it needs no admin code and no server change. `frontend/theme.js` runs
   in `<head>` before the page paints, resolves the choice to `<html data-theme="light|dark">` and follows the device
   live while on אוטומטי; style.css keys every dark color on that attribute. In dark mode, text on the light-blue
   primary color (buttons, the AQ mark, error toasts) is now dark (`--on-primary`), because white on it measured
   2.4:1; every text and badge pair is now at least 4.5:1 in both modes.

14. Resolution and work notes (2026-12-17, Idan reported the ticket flow had no place to write the fix or notes on
   the steps; defaults chosen by Claude and posted to him before the build).
   A ticket can't be closed without a resolution: a text of at least 10 characters (another agent has to be able to
   reuse it, so "בוצע" is not enough), a resolution type from a fixed list of 10 and who solved it (defaults to the
   handler, must be an active agent). The server enforces it (400 with a Hebrew message, nothing else in the request
   is saved), not only the screen. The list adds "referred" (to a physician or the site's IT) because clinical
   questions are routed away by design and still need a close. Work notes are internal, never sent to the customer,
   and are only added, never edited or deleted, so they read as a log; at most 200 per ticket, because the app has no
   sign-in. Moving a ticket to "waiting on customer" asks what we are waiting for, and opening a resolved ticket
   again asks why; both answers become notes with their own label. On reopen or escalation the old resolution goes
   into the history and the fields are cleared, so the next close documents a new one. Similar tickets now show the
   resolution written at close as "what was done" and prefer documented tickets on a tie; tickets closed before the
   field existed keep the old behavior (the reply sent). The dashboard has "נפתרו לפי סוג פתרון" with drill-down.
   Resolved demo tickets get a canned resolution chosen by a seeded random from their category and escalation
   reason (a mix per category, and a field visit only where hardware can be the cause), so the demo looks like real use; real tickets closed before the field are counted as "לא תועד".

15. Attachments, a separate subject and a tidier ticket screen (2026-12-17, Idan asked for file uploads, a subject
   field apart from the description and a look closer to Jira and Zendesk, "ideas, not a copy"; he picked tidy-ups
   1 to 5 from the plan). Files are stored as bytea in Postgres, not in Supabase Storage (needs the service key)
   or a Railway bucket (possible cost); the limits keep the free database far from full. Type checks by content,
   not by name alone, because the app has no sign-in and anyone with the link can upload. Files never go to the
   model. The ticket page moved every field into one side panel, merged work notes and history into one stream,
   shows the SLA clock per ticket and lets the subject be edited; the inbox became a table on wide screens and
   stays as cards on a phone. Not taken: macros, tags, followers, custom fields, ticket merge: more screen than
   the course project needs.

16. Mixed Hebrew and English text (2026-12-17, Idan's screenshots from desktop and phone). The browser's own
   `dir="auto"` looks at the first strong letter, so a Hebrew label that opens with an English word ("DICOM
   ותמונות", "ArteriQ לא נפתח") turned left-to-right, and number-only text (versions) went to the left. The app
   decides the direction itself (`bidiDir` in app.js, Hebrew at a fifth of the letters is enough) and sets `dir`
   explicitly, so all engines (Chrome, Safari/WebKit on iPhone, Chrome on Android) get the same answer. Alignment
   rule: the UI is right to left, so short English items sit on the right edge with everything else; long English
   paragraphs keep the left edge, where English is read. One CSS block at the end of style.css. The page chips
   inside an answer are left out of the count, so an English answer with Hebrew chips stays left to right.

17. Patient details hidden before the model (2026-12-18, Idan approved the plan with its defaults). The app runs
   on Gemini's free tier, whose terms (effective 2026-03-23) say content may be used to improve Google's products,
   human reviewers may read it, and personal or sensitive information should not be sent. A support ticket from a
   cath lab often names the patient. Masking by rules in code was chosen over a second model (that would send the
   text out to find what not to send out) and over blocking the ticket (the agent still needs an answer). The
   ticket keeps what the customer wrote, because the agent needs it to call back or find the study; only the copy
   going to the model is masked, and the screen shows kinds and counts, never the values. Numbered tags rather
   than one "[hidden]" so "the same patient" survives. The requester's name in a template fill is a marker the code
   fills afterwards. Known limit: rules miss a name with no cue word; the screen says so.

18. Possible regulatory complaint flag (2026-12-18, Idan approved the plan with its defaults). Under the FDA QMSR
   (in force 2026-02-02, 21 CFR 820.35(a) with ISO 13485:2016 8.2.2) a customer report of a fault in the device is
   a complaint that needs a recorded decision, and some must be reported (21 CFR 803). Missing one costs far more
   than a needless check, so the flag leans wide and a person always decides. Two levels, "possible complaint" and
   "possibly reportable", from facts the model extracts and a rule in code, plus a warning-word net that works
   without the model. Only Tier 2 records the decision, with a reason of at least 20 characters, enforced on the
   server by the agent's tier (self-declared, the app has no sign-in). A flagged ticket can't be closed before a
   decision. Decisions are append-only. The demo history has flags and decisions so the dashboard card has data.
   Not taken: scanning text attachments (they never go to the model), a separate complaint record or report form
   (that belongs in the company's QMS, not the support tool), and a model call just for this (it rides on the
   classify call, so no extra cost). Cost of leaning wide: many product-fault tickets will wait for Tier 2 before
   they close; worth measuring on real traffic before keeping the block.
19. Narrower complaint flag (2026-12-18, Idan asked to fix the flag). Under decision 18 the demo history flagged
   221 of 400 tickets and the warning words read "לא נפגע" as harm; a flag on over half the tickets stops meaning
   anything, and Tier 2 would learn to click through it. Now an alleged fault is a possible complaint only when it
   touched clinical data (images, measurements, a report, the patient's identity, ArteriQ stopping mid-case) or a
   patient; warning words are harm and repeat-imaging signals, and a negation just before one cancels it. The
   primary metric stays zero misses on reportable tickets (labeled set, tests/test_complaint_set.py). Honest
   limit: the regulation's definition is wider (any allegation of a deficiency is a complaint), so this narrowing
   is a choice in ArteriQ's fictional procedure, not what 820.35 says. A routine fault that is a complaint can still
   be recorded by Tier 2 from the ticket ("not flagged" is not "not a complaint"). Not taken: a separate model call
   to judge negation (cost, and the code net has to work without the model).
20. Team manager screen "ניהול צוות" (2026-12-23, Idan asked for the five manager tools on dev). The dashboard
   answers "how did we do in a date range"; this screen answers "what do I act on now", so it is a screen of its own
   (route #/team, GET /team, app/team.py) and its queues ignore the date range. Parts:
   - SLA at risk: open tickets (new, open, escalated) whose SLA is already over, or whose running part (first
     response, then resolution) has 25% or less of its target left. Pending tickets are left out because their
     clock is paused. A missed first response keeps the ticket "breached" and the row shows the resolution clock,
     the part that can still be saved. Sorted by time left, most overdue first. Reassign in the row uses the same
     PATCH as the ticket page. Not taken: a separate "at risk" status stored on the ticket (it changes every minute,
     so it is computed on read, like the inbox SLA badge).
   - Complaints waiting for a decision: flagged tickets with no Tier 2 decision (the inbox filter "awaiting"),
     the oldest flag first, with level and patient impact. The age counts from the first flag line in the ticket's
     history, because complaint_ai.at is reset on every analysis. No deadline is shown: reporting clocks are the
     company's QMS procedure, and a made-up one would look like a rule.
   - Workload per agent: open tickets now (pending included: still on the agent's desk), average and oldest age,
     over SLA (pending included, so the number matches its inbox list), at risk, complaints waiting. A row for
     unassigned open tickets. The dashboard's agent table stays: it counts the date range, this one the desk today.
   - Trends by site and version: tickets opened per rolling 7-day window, the last 8 windows (rolling, so the
     newest is always a full week). "Rising" = at least 3 in the newest window, at least 1.5 times and 2 more than
     the average of the 4 windows before. Top 10 sites (rising first), all versions newest first. The screen says
     that a rise in a new version may only mean more sites moved to it. Not taken: tickets per site running each
     version (the app knows only the version on each ticket, not the install base).
   - AI reliability (on the dashboard, card "אמינות הטיוטות של ה-AI", because it counts a date range and uses the
     dashboard's filters): the app has no "send" button (agents copy the answer out), so what became of the
     model's draft is judged when the ticket is resolved, comparing the answer on the ticket then with the draft as
     the model wrote it (new field model_answer, kept when the agent edits). as_is = the same text up to spaces;
     edited = difflib similarity 0.5 or more; discarded = below 0.5, or the answer deleted. Clinical questions are
     not judged (their reply is fixed text from code). Stored in reply_outcome {outcome, similarity, at}, recomputed
     on every close. By category and by version, each count opens the inbox (new filter reply=as_is|edited|discarded,
     checked by tests/test_drill.py). Honest limit: a proxy that assumes the answer on the ticket is the one that
     went out. Tickets resolved before Dec 23 are not judged and are shown as a count. Demo tickets get a fixed
     outcome per id (older versions and installation / performance tickets rewritten more). Not taken: a "sent"
     button (one more click for the agent, easy to skip, so the numbers would be thin).
   - Tabs (2026-12-23, Idan: the screen looked crowded; he approved three tabs by what the manager does, not one
     per tool): "דורש טיפול עכשיו" (SLA queue and complaints waiting, the default), "צוות" (workload), "מגמות"
     (trends). Above the tabs three numbers (over SLA, at risk, complaints waiting) that open the first tab; each
     tab shows a count (act-now items, open tickets, rising rows). The tab is kept when the screen reloads after a
     reassign. Same tab look and keyboard as the ticket page. Later the same day Idan found "צוות (49)" unclear:
     a tab count is for what needs action, and the number of open tickets is not, so "צוות" shows no count.
   - Evaluation set out of SLA and workload (2026-12-23, Idan: "1 ו-2 עם תווית"). 35 of the 40 tickets over SLA on
     dev were the evaluation tickets (the 20 samples and the held-out T21-T35 in the inbox), which nobody answers as
     a customer would expect. app/evaluation.py names them (sample, or a held-out id; never a demo ticket; T36,
     opened by hand, is a real ticket). The team screen leaves them out of the SLA queue, its numbers and the
     workload, and says so in the open: a line under the three numbers with their count, how many are over SLA and
     a link that opens them, "בלי N פניות הערכה" on the two cards, and a "הערכה" badge in the inbox and on the
     ticket page. The inbox has a matching filter (evaluation=0/1) so every drill still opens exactly its count.
     The dashboard still counts them. Not taken: changing the T tickets' data (they are the record of the
     model's answers), or leaving them out silently (looks like hiding a number).
   - Demo tickets near their target (same day, same answer). With aged demo history "בסיכון" read 0. On every
     server start TicketStore.place_demo_at_risk moves all times of 3 open demo tickets (lowest ids whose first
     response was in time, never paused) by one delta, so they have used 80%, 87% and 93% of their resolution
     target; gaps between steps stay. The same tickets are chosen on every start. They drift: the first crosses its
     target within hours, so a deploy or restart just before a demo resets them. Demo tickets only.
   - Dashboard on the same rule (same day, Idan: "ליישר את הדשבורד"). Open now, SLA %, breaches, first response
     and the agents' SLA columns leave the evaluation set out, so the two screens agree, and a line under the KPIs
     says so with the count and a link. Volume (opened, resolved, by urgency, category, site, version,
     resolution, escalations), complaints and the AI section still count them: they came in, and they carry the
     model's real answers, while demo answers are written ahead. Setting the evaluation filter on purpose
     (evaluation=0/1) turns the rule off.

21. Fixes from the Jan 1 review (2027-01-01, Idan chose to fix all 27 non-minor findings). Three of them change
    behaviour a reader could ask about:
    - Resolution SLA after a reopen: the time a ticket sat resolved is not counted (it is paused like pending).
      A ticket worked 2 hours, reopened 10 days later and closed again is "met", not "breached": the customer was
      not waiting while it was closed. The "paused" badge still shows for pending only.
    - Demo history: moved forward on every start so its newest activity is today. Generated once at seeding, it
      used to age: by Jan 10 the default 30-day dashboard would have shown 24 empty days and SLA 41% instead of 80%.
    - Anonymous use and the model cap: the demo has no sign-in, so per-minute limits keep one visitor from using up
      the 400-calls-a-day cap (auto KB search falls back to keywords; re-analyze answers 429).
    Two touch the AI path and went in before the fresh run, with no fresh output seen: the second look now matches
    picked sections by document key (IT/KA/RN picks were dropped), and masking covers more forms of the same cues.
    The masked text of the fresh set is unchanged, so its input to the model is the same as before the fix.
