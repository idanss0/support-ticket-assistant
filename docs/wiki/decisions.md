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
   Vector store: a numpy array in memory, not ChromaDB. The corpus is 113 chunks, so exact search takes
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
