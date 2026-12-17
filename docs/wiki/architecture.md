# Architecture

```
frontend (static SPA)  --HTTP-->  backend (FastAPI)
                                    |- tickets.py   ticket store: memory + write-through to Postgres
                                    |- db.py        Supabase Postgres (tickets, feedback, escalations)
                                    |- kb.py        manual chunks + BM25 keyword search (+ Hebrew glossary)
                                    |- llm.py       Gemini over REST (generate JSON, embed), FakeProvider for tests
                                    |- rag.py       VectorIndex + hybrid retrieval + classify + answer
                                    '- main.py      endpoints
```

## Flow for one ticket
1. **Classify** (`rag.Pipeline.classify`): Gemini returns JSON with a fixed schema: category (8 values),
   urgency (severity table, guide section 12.2), an English search query, and a one-line reason.
2. **Retrieve** (`rag.Pipeline.retrieve`): the English query is embedded and compared with the 113 chunk
   vectors (cosine). BM25 runs on the English query and on the original ticket text. The three rankings are
   merged with reciprocal rank fusion; the top 6 chunks go on.
3. **Answer** (`rag.Pipeline.draft_answer`): Gemini gets only those 6 chunks, numbered [c1]..[c6], and must
   answer in the ticket's language, mark each statement with its chunk id, and return a status.
   The server replaces the markers with document + page from the chunk metadata.
4. **Route**: clinical_question gets a fixed reply (to the physician) and no answer call; not_in_docs suggests
   escalation to Tier 2.

## Index
Built once per server start in a background thread (113 chunks in 3 embedding calls), cached under /tmp.
Chunks come from `scripts/build_kb.py` (one per manual section, one per table row, with PDF page numbers).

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
| DATABASE_URL | - | Postgres connection (Supabase shared pooler). Without it tickets live in memory only. See [database.md](database.md). |

## Evaluation
`scripts/eval.py`, results in [evaluation.md](evaluation.md).
