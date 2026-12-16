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
