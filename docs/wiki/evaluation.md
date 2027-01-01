# Evaluation

Set: the 20 sample tickets in data/tickets/sample_tickets.json (16 Hebrew, 4 English; 4 not answerable from the
manuals, 1 clinical). Script: scripts/eval.py. Expected answers stay in the script, never in the app.

## Limits of this set (read before quoting numbers)
- The manuals, the tickets and the Hebrew glossary in kb.py were all written in the same session, by the same
  AI. Most tickets also quote the error code or the on-screen text. So retrieval on this set is easy: keyword
  search alone already finds an expected page for all 18 tickets that have one. These numbers say the plumbing
  works, not that retrieval generalizes. A harder held-out set (paraphrases, no error codes, typos) is the next
  step before claiming quality.
- 20 tickets: one ticket is 5 percentage points. Differences of one or two tickets are noise.
- Page-level hit@6 is lenient (6 chunks out of a 22-page corpus). hit@1 and MRR are the stricter views.

## Keyword baseline (BM25, ticket text, no model)

| Metric | Result |
|---|---|
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 94% (n=18) |
| MRR (first expected page) | 96% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | - (performance_crash) | - (critical) | - | [14, 16] | [3, 5, 14, 16] | [] |
| T02 | - (dicom_images) | - (high) | - | [8, 14] | [4, 8, 9, 11, 14] | [] |
| T03 | - (dicom_images) | - (medium) | - | [8, 12] | [4, 8, 12, 14] | [] |
| T04 | - (licensing) | - (high) | - | [6, 12, 15] | [2, 3, 4, 6, 12, 15] | [] |
| T05 | - (licensing) | - (low) | - | [4] | [3, 4, 6, 12] | [] |
| T06 | - (performance_crash) | - (medium) | - | [4, 13] | [4, 5, 13, 14] | [] |
| T07 | - (access) | - (medium) | - | [7, 13] | [7, 13, 15] | [] |
| T08 | - (access) | - (high) | - | [13, 15] | [2, 3, 7, 13, 15] | [] |
| T09 | - (analysis_reports) | - (medium) | - | [9, 13] | [3, 9, 13, 15] | [] |
| T10 | - (clinical_question) | - (low) | - | [2] | [2, 3, 6, 9, 15] | [] |
| T11 | - (dicom_images) | - (medium) | - | [4, 13, 14] | [3, 4, 8, 13, 14] | [] |
| T12 | - (installation_update) | - (low) | - | [5, 5] | [2, 3, 4, 5] | [] |
| T13 | - (analysis_reports) | - (critical) | - | [9, 15, 16] | [3, 9, 15, 16, 17] | [] |
| T14 | - (performance_crash) | - (high) | - | [11, 13] | [4, 11, 12, 13, 14] | [] |
| T15 | - (analysis_reports) | - (medium) | - | [4, 13] | [3, 4, 5, 9, 12, 13] | [] |
| T16 | - (licensing) | - (low) | - | [12] | [3, 6, 12] | [] |
| T17 | - (other) | - (low) | - | [8] | [3, 4, 8, 11, 12, 14] | [] |
| T18 | - (other) | - (low) | - | [] | [] | [] |
| T19 | - (performance_crash) | - (medium) | - | [14] | [4, 7, 9, 11, 14] | [] |
| T20 | - (other) | - (low) | - | [] | [] | [] |

### After the new documents (2026-12-17, branch feature/kb-docs)
Same scorer: expected pages are keyed to the guide and release notes only, so a new document ranked first
counts as a miss even when it is the right passage.

| Set | hit@6 | top 1 | MRR | recall@6 |
|---|---|---|---|---|
| samples (n=18), before | 100% | 94% | 96% | 100% |
| samples, after | 100% | 83% | 90% | 94% |
| held-out, before | 68% | 40% | 50% | 53% |
| held-out, after | 68% | 28% | 41% | 50% |
| version tickets | unchanged (100 / 33 / 64 / 100) | | | |

Displaced top 1, by hand:
- Right passage from a new document: T06 (Windows update, AQ-909) gets IT 5.2 "After a Windows update"; H38
  (are Windows updates safe) gets IT 5.1; H36 (who renews the license) gets IT 1.1; T12 (upgrade prep) gets
  IT 1.2, with guide 4.2 and release notes 4 still in the top 6; H39 has KA 2.1 at rank 3.
- Real losses: T08 and T31 lose guide 11.6 or release notes 2 from the BM25 top 6 (pushed out by IT 2.4 and
  IT 6.3, directory sign-in, close but not the answer). T30 now has IT 1.1 and IT 2.4 in its top 6. IT 4.2
  "Scheduled full scans" shows up for T12 as noise.
- "Not in docs" tickets: a few get weak keyword hits from the new documents (KA 1.1 for T16, IT 5.1 for T32,
  H45, H47), none of which answers them. The full flow with Gemini has to confirm they still come out as
  "not in docs".

This is BM25 alone. The full flow also embeds the English query and the answer step sees only the top 6, so
the Gemini run on dev, together with Idan's 5 tickets for the new documents, is the real check.

## Full flow (Gemini), 2026-12-16

Both runs used the deployed dev backend: the 20 seed tickets were analyzed on startup and scored from the backend logs with `scripts/eval.py --from-log`.

### Run 1 (commit 22376e0)

| Metric | Result |
|---|---|
| Category exact | 95% (n=20) |
| Category acceptable | 95% (n=20) |
| Urgency exact | 85% (n=20) |
| Urgency within one level | 95% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 89% (n=18) |
| MRR (first expected page) | 94% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 94% (n=16) |
| Cited pages that were expected | 91% (n=16) |
| Model errors | 0 |

Problems found by reading the answers, not visible in the metrics:
- T06, T14: Hebrew tickets answered in English.
- T20: Thai and Korean characters inside Hebrew words.
- T16, T18: answer said the ticket was already passed to Tier 2 (our prompt asked it to).
- T04: pointed to "section 5.5" without giving the steps.
- T17 ("does the software read cardiac CT?"): routed as clinical. It is a product question; the manual answers it (only XA, CT rejected with AQ-302, p. 8).

Fixes in e0143de: language rule and a server check that rejects a draft in the wrong script and retries once; "a specialist team will check it" instead of "passed on"; steps instead of section references; a classify rule that "what does the software support" is not clinical.

### Run 2 (commit e0143de, gemini-3.5-flash-lite only, no fallback needed)

| Metric | Result |
|---|---|
| Category exact | 95% (n=20) |
| Category acceptable | 95% (n=20) |
| Urgency exact | 80% (n=20) |
| Urgency within one level | 100% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 94% (n=18) |
| MRR (first expected page) | 96% (n=18) |
| Expected page recall@6 | 100% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 94% (n=16) |
| Cited pages that were expected | 92% (n=16) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | performance_crash (performance_crash) | critical (critical) | answered | [14, 16] | [2, 3, 14, 16] | [14] |
| T02 | dicom_images (dicom_images) | high (high) | answered | [8, 14] | [8, 9, 11, 12, 14] | [14] |
| T03 | dicom_images (dicom_images) | high (medium) ✗ | answered | [8, 12] | [4, 8, 12, 14] | [8, 12] |
| T04 | licensing (licensing) | high (high) | answered | [6, 12, 15] | [4, 6, 12, 15] | [15] |
| T05 | licensing (licensing) | low (low) | answered | [4] | [4, 6, 12] | [4] |
| T06 | performance_crash (performance_crash) | medium (medium) | answered | [4, 13] | [4, 5, 13, 14] | [4, 13] |
| T07 | access (access) | high (medium) ✗ | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T08 | access (access) | high (high) | answered | [13, 15] | [2, 3, 7, 13, 15] | [13, 15] |
| T09 | analysis_reports (analysis_reports) | high (medium) ✗ | answered | [9, 13] | [2, 9, 12, 13, 15] | [9, 13] |
| T10 | clinical_question (clinical_question) | low (low) | clinical | [2] | [2, 3, 9, 15] | [] |
| T11 | dicom_images (dicom_images) | high (medium) ✗ | answered | [4, 13, 14] | [3, 4, 8, 12, 13, 14] | [4, 13, 14] |
| T12 | installation_update (installation_update) | low (low) | answered | [5, 5] | [2, 3, 4, 5] | [5] |
| T13 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15, 16] | [9, 13, 14, 15, 16] | [9, 14, 15] |
| T14 | performance_crash (performance_crash) | high (high) | answered | [11, 13] | [4, 11, 12, 13] | [11, 13] |
| T15 | analysis_reports (analysis_reports) | medium (medium) | answered | [4, 13] | [3, 4, 13] | [4, 13] |
| T16 | licensing (licensing) | low (low) | not_in_docs | [12] | [3, 6, 12] | [] |
| T17 | clinical_question (other) ✗ | low (low) | clinical ✗ | [8] | [3, 4, 8, 12] | [] |
| T18 | other (other) | low (low) | not_in_docs | [] | [2, 4, 7, 16] | [] |
| T19 | performance_crash (performance_crash) | medium (medium) | answered | [14] | [4, 6, 9, 11, 14] | [14] |
| T20 | other (other) | low (low) | needs_more_info | [] | [2, 12, 13, 15, 16] | [16] |

What changed: T06, T14 now in Hebrew; T20 clean; T16, T18 say a specialist team will check; T13 opens with continuing the procedure.
Still wrong:
- T17 still classified clinical. Safe failure (it escalates to a physician instead of answering), but wrong. The prompt rule did not move it.
- T04 still says "see section 5.5" and cites only p. 15.
- Urgency: T03, T07, T09, T11 one level too high (expected medium, got high). The model leans high.
- T06 had one Greek letter inside a Hebrew word; the script check now covers Greek too.

### Run 3 (commit b5a74da)

Changes: classify now returns facts (impact none/partial/blocked, procedure in progress, measurements may be wrong, needs medical judgement) and urgency is computed from the guide's severity table (12.2) in code, not chosen by the model. clinical_question needs needs_medical_judgement=true, otherwise it becomes "other". Passages that the retrieved chunks refer to ("see section 5.5") are added to the answer step (max 3).

Result: T17 fixed (other, answered from p. 8). Urgency 17/20: T02 and T14 medium instead of high (model said "partial" for images not arriving and for a crash on opening), T20 high instead of low. T04 still repeated the section pointer. T14 had Georgian letters and opened with "to continue the procedure" when no procedure was mentioned.

Fixes in 5692b2f: the guide's own examples for each impact level in the classify prompt, the procedure flag passed from triage to the answer step, a reference to a section given as a passage is linked to that passage, the script check rejects any letter that is not Hebrew or Latin.

### Run 4 (commit 5692b2f)

| Metric | Result |
|---|---|
| Category exact | 100% (n=20) |
| Category acceptable | 100% (n=20) |
| Urgency exact | 95% (n=20) |
| Urgency within one level | 95% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 94% (n=18) |
| MRR (first expected page) | 96% (n=18) |
| Expected page recall@6 | 96% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 100% (n=16) |
| Cited pages that were expected | 91% (n=16) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | performance_crash (performance_crash) | critical (critical) | answered | [14, 16] | [2, 3, 14, 16] | [14] |
| T02 | dicom_images (dicom_images) | high (high) | answered | [8, 14] | [3, 4, 8, 9, 11, 14] | [14] |
| T03 | dicom_images (dicom_images) | medium (medium) | answered | [8, 12] | [4, 8, 12, 13, 14] | [8, 12] |
| T04 | licensing (licensing) | high (high) | answered | [6, 12, 15] | [12, 15] | [6, 12, 15] |
| T05 | licensing (licensing) | low (low) | answered | [4] | [4, 6, 12] | [4] |
| T06 | performance_crash (performance_crash) | medium (medium) | answered | [4, 13] | [4, 5, 13, 14] | [4, 13, 14] |
| T07 | access (access) | medium (medium) | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T08 | access (access) | high (high) | answered | [13, 15] | [2, 3, 7, 13, 15] | [15] |
| T09 | analysis_reports (analysis_reports) | medium (medium) | answered | [9, 13] | [9, 12, 13] | [9, 13] |
| T10 | clinical_question (clinical_question) | low (low) | clinical | [2] | [2, 3, 6, 9] | [] |
| T11 | dicom_images (dicom_images) | medium (medium) | answered | [4, 13, 14] | [3, 4, 8, 12, 13, 14] | [4, 8, 13, 14] |
| T12 | installation_update (installation_update) | low (low) | answered | [5, 5] | [2, 4, 5] | [5, 5, 11] |
| T13 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15, 16] | [3, 9, 13, 15] | [9, 15] |
| T14 | performance_crash (performance_crash) | high (high) | answered | [11, 13] | [4, 11, 12, 13] | [11, 13] |
| T15 | analysis_reports (analysis_reports) | medium (medium) | answered | [4, 13] | [3, 4, 9, 13] | [4, 13] |
| T16 | licensing (licensing) | low (low) | answered ✗ | [12] | [3, 6, 9, 12] | [12] |
| T17 | other (other) | low (low) | answered | [8] | [3, 8, 12, 14] | [8, 12] |
| T18 | other (other) | low (low) | not_in_docs | [] | [2, 4, 7, 16] | [] |
| T19 | performance_crash (performance_crash) | medium (medium) | answered | [14] | [4, 7, 9, 11, 14] | [14] |
| T20 | other (other) | high (low) ✗ | needs_more_info | [] | [2, 12, 13, 16] | [] |

What changed against run 2: category 95% -> 100% (T17), urgency 80% -> 95%, T04 now gives the 5.5 steps (deactivate on the old PC, or send old and new hardware IDs to support) and cites p. 6, T14 clean Hebrew with no procedure line.
Still open:
- T20 "זה לא עובד" rated high (expected low). The model reads "doesn't work" as blocked. The expected label is arguable: with no details, triage cannot know.
- T16 (quote for an LV module) is marked answered; the expected label is "not answerable from docs". The answer itself sends them to the account manager from p. 12, which is what the expected answer asks for, so this is a labeling question more than a wrong answer.
- T04 still keeps the pointer sentence next to the steps.
- T03 cites p. 8 and p. 12; T11 and T17 cite one extra page each.

Caution: runs 3 and 4 were tuned on these same 20 tickets, so the jump from 80% to 95% urgency is partly fitting to this set. The held-out tickets Idan writes are the real check.

### Held-out run 1 (commit 34913e9): Idan's 10 realistic tickets

T21 was opened by Idan in the dev app, T22-T30 were added from his list (short, no error codes, the way users write). Expected labels in data/tickets/holdout_tickets.json were written from the manual before the run; Idan approved the urgency levels. Scored from the dev database (data/eval/holdout1_gemini_2026-12-16.log).

| Metric | Result |
|---|---|
| Category exact | 80% (n=10) |
| Category acceptable | 90% (n=10) |
| Urgency exact | 70% (n=10) |
| Urgency within one level | 90% (n=10) |
| Critical tickets marked critical | 100% (n=1) |
| Retrieval hit@6 | 90% (n=10) |
| Top chunk is on an expected page | 60% (n=10) |
| MRR (first expected page) | 67% (n=10) |
| Expected page recall@6 | 60% (n=10) |
| Answer vs escalate correct | 70% (n=10) |
| Cites an expected page | 50% (n=8) |
| Cited pages that were expected | 50% (n=8) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T21 | access (access) | medium (medium) | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T22 | performance_crash (performance_crash) | medium (medium) | answered | [4, 4, 14] | [4, 13, 14, 16] | [4, 14] |
| T23 | performance_crash (performance_crash) | medium (medium) | answered | [4, 11, 13, 14] | [3, 4, 12, 14, 15] | [4, 14] |
| T24 | performance_crash (performance_crash) | medium (medium) | not_in_docs | [11, 14] | [2, 13, 14] | [] |
| T25 | performance_crash (performance_crash) | medium (medium) | not_in_docs ✗ | [14] | [3, 4, 9, 13] | [] |
| T26 | analysis_reports (dicom_images) ✗ | critical (medium) ✗ | not_in_docs | [4, 4, 13] | [2, 4, 11, 12, 17] | [] |
| T27 | performance_crash (access) | medium (low) ✗ | answered | [2, 7] | [3, 7, 13, 14, 15] | [14] |
| T28 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15] | [2, 3, 9, 15] | [9, 15] |
| T29 | analysis_reports (analysis_reports) | medium (medium) | not_in_docs ✗ | [2, 13] | [12, 13] | [] |
| T30 | dicom_images (dicom_images) | high (medium) ✗ | not_in_docs ✗ | [8, 12, 14] | [4, 8, 12, 13, 14] | [] |

Against run 4 on the original 20: category 100% -> 80%, urgency 95% -> 70%, top chunk on an expected page 94% -> 60%, answer vs escalate 95% -> 70%, cites an expected page 100% -> 50%. The original set was too easy.

Reading the answers (the metrics hide some of this):
- Good: T21 (locked user), T22 (slow), T28 (measurements vs manual, critical, steps from 11.8, not routed as clinical).
- T30 "no communication with PACS": retrieval put 11.2 first, the answer step still said "not in the documentation". Worst miss.
- T27 "why do I keep getting kicked out": answered with crash recovery (11.4). The likely cause, automatic sign-out after 20 minutes (6.5), was retrieved last and ignored. Confident and wrong.
- T25 "report takes long to open": retrieval went to report chunks and missed 11.3 (slowness), so "not in docs".
- T23 "not enough memory": answered with the slowness list; no mention of the cache disk (AQ-901), no request for the error text.
- T29 "error on every image export": "not in docs" without asking for the error code, though the AQ-5xx table is there.
- T24, T26: "not in docs" is right, but the reply is one line and asks for nothing.
- T26 "pixelated images" rated critical. Arguable: the model may read it as "measurements may be wrong".
Common pattern: on a vague ticket the flow either answers a neighbouring question or says "not in docs" with nothing else. It never asks for what section 12.1 says support needs (error code, version, what they were doing, diagnostics).

### Held-out run 2 (commit 14f0f1f): same 10 tickets after the fixes

**This is no longer a clean test.** The fixes in 14f0f1f were written after reading the answers of held-out run 1 on these same 10 tickets, so these numbers are better than what a new ticket would get. A fresh set of tickets is needed to check them.

What changed: the classify step sees the manual's table of contents and picks up to 3 sections that could explain the symptom; those sections and the contact details (12.1) are added to the answer passages. The answer step now answers from a passage that covers the symptom, and replies that cannot fully answer end by asking for the details listed in "Before you contact support".

| Metric | Held-out run 1 | Held-out run 2 |
|---|---|---|
| Category exact / acceptable | 80% / 90% | 60% / 90% |
| Urgency exact | 70% | 80% |
| Answer vs escalate correct | 70% | 100% |
| Cites an expected page | 50% | 75% |
| Top chunk on an expected page | 60% | 50% |

Read by hand:
- Better: T30 (PACS) now gives the Send Queue and Verify steps and the AQ-101/104/106 causes; T25 (report slow) gets the slow-workstation causes; T24, T26 and T29 now ask for the error code, version and what the user did instead of a bare "not in docs".
- Still wrong: T27 ("I keep getting kicked out") is still read as a crash; automatic sign-out (6.5, p. 7) was neither retrieved nor picked. T26 (pixelated images) is still critical, because the model links it to measurements. T29 (error on image export) asks for details but does not list the export causes on p. 13. Some Hebrew wording slips (wrong word for "most common" in T25, a misspelled "status" in T30).

| Metric | Result |
|---|---|
| Category exact | 60% (n=10) |
| Category acceptable | 90% (n=10) |
| Urgency exact | 80% (n=10) |
| Urgency within one level | 90% (n=10) |
| Critical tickets marked critical | 100% (n=1) |
| Retrieval hit@6 | 90% (n=10) |
| Top chunk is on an expected page | 50% (n=10) |
| MRR (first expected page) | 62% (n=10) |
| Expected page recall@6 | 71% (n=10) |
| Answer vs escalate correct | 100% (n=10) |
| Cites an expected page | 75% (n=8) |
| Cited pages that were expected | 48% (n=8) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T21 | access (access) | medium (medium) | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T22 | performance_crash (performance_crash) | medium (medium) | partial | [4, 4, 14] | [4, 11, 14] | [4, 11, 14, 16] |
| T23 | performance_crash (performance_crash) | medium (medium) | partial | [4, 11, 13, 14] | [3, 4, 12, 13, 14, 15] | [3, 13, 16] |
| T24 | analysis_reports (performance_crash) | medium (medium) | not_in_docs | [11, 14] | [2, 13, 14] | [] |
| T25 | analysis_reports (performance_crash) | medium (medium) | partial | [14] | [3, 4, 13, 14] | [4, 11, 14, 16] |
| T26 | analysis_reports (dicom_images) ✗ | critical (medium) ✗ | needs_more_info | [4, 4, 13] | [2, 9, 12, 13, 15] | [] |
| T27 | performance_crash (access) | medium (low) ✗ | partial | [2, 7] | [3, 4, 14] | [14, 16] |
| T28 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15] | [2, 3, 9, 15] | [9, 15] |
| T29 | analysis_reports (analysis_reports) | medium (medium) | needs_more_info | [2, 13] | [12, 13, 14, 16] | [] |
| T30 | dicom_images (dicom_images) | medium (medium) | partial | [8, 12, 14] | [3, 4, 8, 12, 13, 14] | [8, 12, 14, 16] |

### Run 5 (commit 14f0f1f): the 20 original samples, regression check

No regressions. Urgency is now 100% (T20 was the one miss in run 4). T16 is still the one routing miss, and it is a labeling question.

| Metric | Result |
|---|---|
| Category exact | 100% (n=20) |
| Category acceptable | 100% (n=20) |
| Urgency exact | 100% (n=20) |
| Urgency within one level | 100% (n=20) |
| Critical tickets marked critical | 100% (n=2) |
| Retrieval hit@6 | 100% (n=18) |
| Top chunk is on an expected page | 89% (n=18) |
| MRR (first expected page) | 94% (n=18) |
| Expected page recall@6 | 98% (n=18) |
| Answer vs escalate correct | 95% (n=20) |
| Cites an expected page | 100% (n=16) |
| Cited pages that were expected | 91% (n=16) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T01 | performance_crash (performance_crash) | critical (critical) | answered | [14, 16] | [2, 5, 14, 16] | [14] |
| T02 | dicom_images (dicom_images) | high (high) | answered | [8, 14] | [4, 8, 9, 11, 14] | [14] |
| T03 | dicom_images (dicom_images) | medium (medium) | answered | [8, 12] | [4, 8, 12, 14] | [8, 12] |
| T04 | licensing (licensing) | high (high) | answered | [6, 12, 15] | [6, 12, 15] | [6, 12, 15] |
| T05 | licensing (licensing) | low (low) | answered | [4] | [4, 6, 12] | [4] |
| T06 | performance_crash (performance_crash) | medium (medium) | answered | [4, 13] | [4, 5, 13, 14] | [4, 13, 14] |
| T07 | access (access) | medium (medium) | answered | [7, 13] | [7, 13, 15] | [7, 13] |
| T08 | access (access) | high (high) | answered | [13, 15] | [2, 3, 7, 13, 15] | [13, 15] |
| T09 | analysis_reports (analysis_reports) | medium (medium) | answered | [9, 13] | [2, 9, 12, 13, 15] | [9, 13] |
| T10 | clinical_question (clinical_question) | low (low) | clinical | [2] | [2, 3, 9, 15] | [] |
| T11 | dicom_images (dicom_images) | medium (medium) | answered | [4, 13, 14] | [3, 4, 8, 12, 13, 14] | [4, 8, 13, 14] |
| T12 | installation_update (installation_update) | low (low) | answered | [5, 5] | [2, 3, 4, 5] | [5, 5, 11] |
| T13 | analysis_reports (analysis_reports) | critical (critical) | answered | [9, 15, 16] | [3, 9, 13, 15] | [9, 15] |
| T14 | performance_crash (performance_crash) | high (high) | answered | [11, 13] | [4, 11, 12, 13, 14] | [11, 13] |
| T15 | analysis_reports (analysis_reports) | medium (medium) | answered | [4, 13] | [3, 4, 9, 13] | [4, 13] |
| T16 | licensing (licensing) | low (low) | answered ✗ | [12] | [3, 4, 6, 12] | [12] |
| T17 | other (other) | low (low) | answered | [8] | [3, 8, 12, 14] | [8, 12] |
| T18 | other (other) | low (low) | not_in_docs | [] | [2, 4, 7, 16] | [] |
| T19 | performance_crash (performance_crash) | medium (medium) | answered | [14] | [4, 7, 9, 11, 14] | [14] |
| T20 | other (other) | low (low) | needs_more_info | [] | [2, 12, 13, 16] | [] |

### Held-out set 2 (commit 14f0f1f): 5 tickets from a blind writer

Idan ran out of ticket ideas and asked Claude for 5. A separate Claude writer wrote them (T31-T35) from the product description and the manual's topic list only, without seeing the prompt, the fixes or the failing tickets. Expectations were drafted from the manual and committed (9e643c5) before the run. This is a cleaner test than held-out run 2, but weaker than tickets written by a person, because the writer is also a Claude model.

Read by hand:
- Good: T31 (automatic sign-out: 20 minutes, draft saved, Settings > Security 5 to 120), T33 (Hebrew menus: correctly says the manual doesn't cover it).
- Useful but partial: T32 (yellow "service" warning: restart the Node service, asks for the exact message; does not say whether it is safe to keep working with procedures today), T34 (catheter calibration: steps and AQ-401, asks for the message; does not mention the 4.2.1 calibration change although that passage was retrieved).
- Wrong: T35 (database backup failed). Section 9.4 was the first passage, and the answer still says "not in docs". This is the same failure as T30 in held-out run 1, so the answer-step fix in 14f0f1f does not hold every time.
- Urgency: T31 medium (expected low), T34 medium (expected high), both one level off.

| Metric | Result |
|---|---|
| Category exact | 80% (n=5) |
| Category acceptable | 100% (n=5) |
| Urgency exact | 60% (n=5) |
| Urgency within one level | 100% (n=5) |
| Retrieval hit@6 | 100% (n=4) |
| Top chunk is on an expected page | 100% (n=4) |
| MRR (first expected page) | 100% (n=4) |
| Expected page recall@6 | 100% (n=4) |
| Answer vs escalate correct | 80% (n=5) |
| Cites an expected page | 67% (n=3) |
| Cited pages that were expected | 67% (n=3) |
| Model errors | 0 |

| Ticket | Category (exp) | Urgency (exp) | Status | Expected pages | Retrieved pages | Cited |
|---|---|---|---|---|---|---|
| T31 | access (access) | medium (low) ✗ | answered | [2, 7] | [2, 3, 7, 15] | [7] |
| T32 | performance_crash (performance_crash) | medium (medium) | partial | [11, 13] | [4, 5, 7, 11, 12, 13] | [4, 11, 13, 16] |
| T33 | other (other) | low (low) | not_in_docs | [] | [3, 7, 9, 13, 16] | [] |
| T34 | analysis_reports (analysis_reports) | medium (high) ✗ | partial | [3, 9, 13] | [3, 9, 13, 15] | [9, 13] |
| T35 | performance_crash (other) | medium (medium) | not_in_docs ✗ | [11] | [5, 11, 12, 13] | [16] |

### How much to trust this

The 20 tickets were written together with the manual, so their wording is close to the manual's. The keyword baseline alone gets hit@6 on 18/18. Retrieval at 100% here says nothing about real tickets with other wording. The category and routing numbers are more meaningful but n=20, so one ticket is 5 points. A held-out set written without looking at the manual is the next honest test.

### Free tier notes

- Embeddings: each text in a batch counts as one request (about 100 a minute). The first deploy hit 429 and re-embedded everything on each retry. Now: paced at 90 texts a minute, finished batches kept, keyword-only search while embeddings are unavailable.
- gemini-3.5-flash-lite often answered 503 (high demand) in run 1; one ticket took about 3 minutes. Now: on 503/500/504 it switches to gemini-3.1-flash-lite (GEMINI_FALLBACK_MODEL).
- The index lives in memory, and the free Railway plan sleeps the app, so every wake re-embeds 113 chunks. With ANALYZE_SEEDS_ON_START=1 every wake also re-analyzes the 20 tickets (about 40-60 calls).

## Runs 6-9: the "not in docs" fix (dev, 2026-12-16)

Problem: the answer step said "not in docs" (or only asked for details) although a passage that answers part of the ticket was retrieved, sometimes first (T30, T35). Four attempts, each run on all 47 tickets: the 20 samples, Idan's 10 (T21-T30), and three blind sets written by a separate Claude writer (T31-T35, H36-H41, H42-H47). Expectations for each blind set were committed before it was first run.

- Run 6 (7f1fbb5): the draft reports which parts the passages cover, and is asked again if it says "not in docs" but lists some. Never fired: the model left the list empty whenever it said "not in docs".
- Run 7 (d8caa2f): a separate call judges up to 4 passages (top 2 plus sections triage picked) and the draft is asked again with the ones that help. Fixed T35, H36, H41 (though the second look did not fire on those, so part of the change is the reworded rule or chance). New problems: T24 (export freeze) got steps for a live procedure; T30 and H44 came back "partial" with no source.
- Run 8 (52b36d4): an answer with no source counts as "not in docs" and gets the second look; the check rejects passages for another situation. T24 fixed, but T30 and T25 came back as a bare request for details, and H36 went back to "not in docs".
- Run 9 (f609e38): a bare request for details with no source also gets the second look.
- Run 11 (b2a0cde): the language check also flags 7+ English words in a row inside a Hebrew reply (no false positives on 191 earlier Hebrew answers), quotes the words it rejects, and asks up to twice. Then (not run in full yet): Arabic letters inside a Hebrew word are replaced with their Hebrew sound-alike when every retry fails.
- Run 10 (5c9ec10): a section whose heading ends with "during a live procedure" (11.5) is left out of the answer passages when triage says no procedure is running. Kept when one is.

| Set | Measure | Run 6 | Run 7 | Run 8 | Run 9 | Run 10 |
|---|---|---|---|---|---|---|
| Samples (20) | answer vs escalate | 20/20 | 19/20 | 19/20 | 19/20 | 19/20 |
| Samples (20) | urgency exact | 19/20 | 19/20 | 19/20 | 19/20 | 19/20 |
| Idan's 10 | answer vs escalate | 10/10 | 9/10 | 8/10 | 9/10 | 10/10 |
| Idan's 10 | cites an expected page | 5/8 | 5/8 | 4/8 | 7/8 | 8/8 |
| Idan's 10 | urgency exact | 6/10 | 8/10 | 8/10 | 8/10 | 7/10 |
| Blind 2 (5) | answer vs escalate | 4/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| Blind 3 (6) | answer vs escalate | 4/6 | 6/6 | 5/6 | 6/6 | 6/6 |
| Blind 3 (6) | cites an expected page | 4/6 | 6/6 | 5/6 | 6/6 | 5/6 |
| Blind 4 (6) | answer vs escalate | - | 6/6 | 6/6 | 6/6 | 6/6 |

Run 11 against run 10: samples 19/20 both; Idan's 10 answer vs escalate 10/10 both, cites an expected page 7/8 (was 8/8); blind 2 5/5 to 4/5 (T33 Hebrew menus got a filler sentence from the reports section); blind 4 6/6 to 5/6 (H45 merging patient records was "answered" with one line, don't merge studies of different patients). Neither change touches those paths, so this reads as run-to-run variance, but it shows the cost of the partial-answer rule: a ticket the manual doesn't cover can get a filler sentence.

Language in run 11: 7 drafts were rejected (6 with an Arabic letter inside a Hebrew word, 1 with an English sentence). 6 came back clean on a retry; T11 still had "وبדקו" after both retries, which the last-resort replacement now turns into "ובדקו". The replacement maps by sound, so it fixes most words but not all ("פيروس" becomes "פירוס", not "וירוס").

Read by hand in run 9: T30 (PACS) gives the remote node and AE title checks from p. 8; T25 lists the slowness causes from p. 14; H36 points to the account manager (p. 12); T35 gives the backup steps from p. 11.

Run 10 by hand: T24 now says the manual doesn't cover an export freeze and asks for the error and version (expected). T13, the one sample with a procedure running, still opens with what to do for the procedure. No other answer brings up a running procedure.

Still wrong or open:
- T24 was wrong in runs 7 and 9 (live-procedure steps for an export freeze); fixed in run 10 by leaving 11.5 out. If triage misses a procedure that is running, 11.5 is now left out too.
- T35 (stray Arabic letter) and T25 (English list) from run 10 came back clean in run 11.
- T16 (sample, LV module quote) is now answered from p. 12 while its label expects escalation. Arguably the label is wrong; not relabelled.
- H42 urgency comes out critical (expected medium); 12.2 supports critical when measurements may be wrong. Urgency labels on the blind sets still wait for Idan.

How much to trust this: answers move between runs with no code change (5-8 tickets change status run to run), so a one-ticket difference is noise. T30, T35, H36 and H41 were looked at while fixing, so they no longer count as clean tests. Blind set 4 was seen before runs 8 and 9. No fully unseen set has been run on the final version.

## Runs 12-14: version-aware answers (dev, 2026-12-17)

What changed (decision 11): the ticket's installed version goes to triage and to the answer step, and every
fixed or known issue passage from the release notes gets a "Version check" line computed in code. New set:
data/tickets/version_tickets.json, six paired tickets written with their expectations before the first run:

| Ticket | Version | Problem | Expected |
|---|---|---|---|
| V01 (he) / V02 (en) | 4.2.0 / 4.2.3 | worklist fails on Hebrew names, AQ-108 | V01: fixed in 4.2.1, recommend updating. V02: fix already installed, no update advice |
| V03 (en) / V04 (he) | 4.2.1 / 4.2.2 | Node service stops on runs over 2000 frames, AQ-903 | V03: fixed in 4.2.2, update. V04: fix already installed, restart and collect logs |
| V05 (he) | 4.2.2 | sign-in fails for a 24-character user name, AQ-604 | fixed in 4.2.3, update |
| V06 (en) | 4.2.3 | LV analysis won't start at 7.5 fps, AQ-405 | known issue KI-4203, record at 15 fps or more, no fixed version |

The score "Version rule" checks that the fix version is named where it should be and that no version newer
than the installed one is mentioned where none fixes it (versions after "section" are ignored).

Each run: the 27 held-out tickets (T21-H47) plus V01-V06 through the deployed backend
(ANALYZE_HOLDOUT_ON_START=1), logs in data/eval/holdout4-6_versions_gemini_2026-12-17.log.

- Run 12 (92bfa62): held-out tickets with no version, and up to 2 fixed or known issue passages from ranks 7-12
  added to the answer. Version set 6/6 on the version rule. Held-out answer vs escalate 26/27 (T24 partial).
  Two problems: T23 ("not enough memory" message) was told its problem was fixed in 4.2.2, from one of the
  added passages (4.2.2 fixed the Node service stopping on large series, a different problem); and with
  "unknown" in the prompt most replies asked for the version. On all six version tickets the right release
  note ranked first anyway, so the added passages helped nothing. Dropped them.
- Run 13 (5336eb6): held-out tickets with version 4.2.3 (HOLDOUT_VERSION), top 6 only. T23 no longer claims a
  fix. Version set 6/6. But 17 of 27 replies still asked the customer for the version that the form gave:
  the answer rule that asks for missing details listed "the version" as an example.
- Run 14 (79724d3): the request for details leaves the version out when it is known, and when the installed
  version already has the fix the reply says so. 1 of 27 replies still asks for the version (T28).

| Set | Measure | Run 11 | Run 12 | Run 13 | Run 14 |
|---|---|---|---|---|---|
| Version tickets (6) | version rule | - | 6/6 | 6/6 | 6/6 |
| Version tickets (6) | answer vs escalate | - | 6/6 | 6/6 | 6/6 |
| Version tickets (6) | cites an expected page | - | 5/6 | 6/6 | 6/6 |
| Idan's 10 | answer vs escalate | 10/10 | 9/10 | 10/10 | 10/10 |
| Idan's 10 | cites an expected page | 7/8 | 6/8 | 6/8 | 7/8 |
| Blind 2 (5) | answer vs escalate | 4/5 | 5/5 | 5/5 | 5/5 |
| Blind 3 (6) | answer vs escalate | 6/6 | 6/6 | 5/6 | 6/6 |
| Blind 4 (6) | answer vs escalate | 5/6 | 6/6 | 6/6 | 6/6 |

Read by hand in run 14:
- V02 and V04 now open with "the installed version already includes this fix, so updating would not fix this
  problem", then the guide's steps (Verify on the worklist node; restart the Node service, and collect
  diagnostics if it stops again).
- V01 says the fix is in 4.2.1, newer than the installed 4.2.0, so the site doesn't have it yet, but it doesn't
  say "update" in so many words, and it adds the generic AQ-108 cause (worklist server down or wrong AE title),
  which doesn't fit a list that loads fine with English names.
- V05 recommends 4.2.3, then gives the generic AQ-604 cause (domain controller unreachable) and the emergency
  local account. The guide gives that account for when nobody can sign in, not for one user. Wrong for this
  ticket; it is the old "neighbouring topic" weakness, not a version problem.
- T34 (calibration "invalid" after an update) gets a line that the 4.2.1 calibration fix is already installed.
  A different calibration problem, so the line is noise, though not wrong.

How much to trust this: the six version tickets were written by the same session that wrote the rules, and
runs 13-14 were tuned on them, so they show the mechanism works, not how often it works on new tickets.
Runs move a ticket or two with no code change (H36 flipped to "not in docs" in run 13 and back in run 14).

## Runs 15-17: steps that don't fit the ticket (dev, 2026-12-17)

Idan asked to fix V05 before any merge to main. The problem in run 14: for one user who failed AQ-604,
the reply also gave the emergency local account, which the guide gives for when nobody can sign in. V01
had the same pattern (the generic "worklist server down or wrong AE title" cause, for a list that loads
fine with English names) and didn't say "update" outright. Three prompt changes, one run each (holdout
tickets at 4.2.3), logs in data/eval/holdout7-9_scopefit_gemini_2026-12-17.log:

- Run 15 (6b8ac8a): rule 7 gained "give a cause or a step only if it fits the ticket; leave out what the
  ticket rules out (one user or some cases affected while the rest work)", and rule 10 says in plain words
  that updating is recommended. V05 clean. But T30 ("no communication with the PACS", partial with checks in
  runs 12-14) became needs_more_info with no checks: "only if it fits" was too broad for vague tickets.
- Run 16 (1c4f677): the rule now only drops what the ticket itself rules out, and says vague tickets rule
  nothing out (rule 4 still applies). T30 back. V05 again got the emergency account, this time as a stopgap
  ("meanwhile, use the emergency account"): rule 10 asked for "any steps or workaround the other passages
  give for now".
- Run 17 (ab14ac1): rule 10 now adds a workaround only if a passage gives one for the same problem, and no
  steps meant for a different situation as a stopgap.

| Set | Measure | Run 14 | Run 15 | Run 16 | Run 17 |
|---|---|---|---|---|---|
| Version tickets (6) | version rule | 6/6 | 6/6 | 6/6 | 6/6 |
| Version tickets (6) | answer vs escalate | 6/6 | 6/6 | 6/6 | 6/6 |
| Version tickets (6) | cites an expected page | 6/6 | 6/6 | 6/6 | 6/6 |
| V05 | no emergency account | no | yes | no | yes |
| Held-out (27) | answer vs escalate | 27/27 | 26/27 | 26/27 | 27/27 |
| Held-out (19) | cites an expected page | 18/19 | - | 17/19 | 18/19 |

Run 15's miss is T30 (the change). Run 16's miss is H45, which said "answered" instead of "partial" with the
same two sentences as before: variance, not the change.

Read by hand in run 17:
- V05: fixed in 4.2.3, update recommended, no emergency account and no domain controller cause. It does add an
  odd half-sentence ("which part of the docs doesn't cover?") before its request for details.
- V01: fixed in 4.2.1, "updating is recommended", the generic server-down cause is gone; it keeps the guide's
  stopgap for a failing worklist (Verify, and analyse with patient details from the images), which fits.
- V06 copied the release note's field labels ("Affects:", "Workaround:", "Code:") into the reply, against rule
  7. Seen once; worth a look if it repeats.
- T34 still carries the "4.2.1 calibration fix already installed" noise line.

How much to trust this: V05 was clean in 2 of 3 runs, and only one run has the final wording. V01 and V05 were
used to write these rules, so they no longer count as unseen tests. What the run does show is that the change
didn't cost anything on the 27 held-out tickets.

## Run 18: after the new documents (dev, 2026-12-17)

Commit 84d2eca on dev: the IT and network guide, the knowledge articles and the five Hebrew customer guides
are in the knowledge base (156 searchable chunks, Hebrew guides are not searched by the model), plus Idan's
5 new tickets N48-N52. One startup run with ANALYZE_SEEDS_ON_START=force, ANALYZE_HOLDOUT_ON_START=1,
HOLDOUT_VERSION=4.2.3; flags reset to 0 afterwards. Log: data/eval/run18_newdocs_gemini_2026-12-17.log
(58 tickets: 20 samples, 32 held-out, 6 version tickets).

| Set | Measure | Before | Run 18 |
|---|---|---|---|
| Samples (20) | answer vs escalate | 19/20 (run 5) | 19/20 |
| Samples (20) | category / urgency exact | 20/20 / 20/20 | 20/20 / 19/20 |
| Samples (18) | top chunk on expected page | 89% | 89% |
| Samples (16) | cites an expected page | 16/16 | 16/16 |
| Version tickets (6) | version rule | 6/6 (run 17) | 6/6 |
| Held-out (27, same tickets as run 17) | answer vs escalate | 27/27 | 27/27 |
| Held-out (25) | retrieval hit@6 | 22/25 | 23/25 |
| Held-out (25) | top chunk on expected page | 64% | 44% |
| Held-out (19) | cites an expected page | 18/19 | 13/19 |
| N48-N52 (5) | answer vs escalate | - | 5/5 |

The samples did not move (the T16 miss and its "partial" are as in run 5; T20 urgency high instead of low).

The held-out drop in "cites an expected page" is mostly the score, not the answers. The expected pages were
written before the new documents existed, so a reply that cites a new document counts as a miss. Read by hand:
- H36 (who renews the license): cites IT guide 1.1 (hospital IT asks, Northwind issues). Correct, and more direct.
- H38 (Windows updates on the cath lab PC): cites IT guide 5.1 (update policy). Better than before. It says
  "answered" but leaves the second question (is there a newer version) unanswered.
- H39 (new angio room, Verify fails): cites knowledge article 2.1, the exact procedure. Better.
- H41 (wrong physician name in the report): cites article 4.1 (the field comes from the DICOM header). Better.
- T29 (export error): lost the export codes page and now only gives the code ranges. A real, small loss.
- H44 (date format, a "not in docs" ticket): was "not_in_docs", now "partial" from article 4.1, and stretches it:
  the article says an empty field means the angiography system didn't send the value; the reply says "empty or
  wrong". It does say the date format itself is not covered. The only one of the 12 "not in docs" tickets that
  the new documents touched; the other 11 cite nothing new.
- T26 went from "partial" to "needs_more_info", T35 the other way: both still route correctly.

Idan's tickets N48-N52, read by hand. They are topic-aware, not blind: Idan wrote them after he was told which
topics the new documents cover. Expected answers were drafted from the documents before the run.
- N48 (account lockout): correct. 5 tries, 15 minutes, AQ-602, admin unlock under Settings > Users > Unlock,
  guide 6.3. Leaves out that directory accounts are unlocked by hospital IT.
- N49 (can't connect, firewall): weak. It reads the ticket as a sign-in problem, opens with the emergency local
  account (the same pattern as V05) and the LDAPS port, and never asks what doesn't connect or mentions the
  image port rule (IT guide 3.1). Urgency high (expected medium). One Hebrew typo in the reply.
- N50 (new PC, can't get in): right sources (guide 5.5, article 1.2), but the reply stops mid-sentence after the
  first step. The model returned valid JSON with a cut answer, so no check caught it. Seen once in this run.
- N51 (first time use): weak. It cites the IT acceptance checklist (IT guide 7.1), which is for IT before go-live,
  not for a new user, and ends with a request for an error code that doesn't fit. The workflow chapter and the
  training studies article were not retrieved. It does say the rest is not covered.
- N52 (update to the latest version): correct. Guide 4.3 steps, backup first (9.4), Verify after.

Customer guides: N48, N49, N50 and N52 would show a Hebrew guide on the ticket (sign-in, sign-in, license,
update). N51 shows none, which is right since nothing it cited is covered by a guide.

How much to trust this: one run, and runs move a ticket or two with no code change. The new documents did not
cost anything on routing (32/32 held-out, 19/20 samples). Two of Idan's five tickets get a weak answer, and one
was cut off. Not fixed here: the cut answer would need a check that retries when the reply ends mid-word.

## Run 19: fixes for run 18 (dev, 2026-12-17)

Commit a387234 on dev, on Idan's "fix first". Two kinds of change:
- Code: a reply that ends in the middle of a sentence (last character a letter, a digit or a comma) is sent back
  to the model once with the reason, like a reply in the wrong language. In 256 logged replies only N50's cut
  reply ended that way. Gemini's finishReason is now logged when it is not STOP.
- Prompt: rules aimed at N49 (ask what fails when the ticket only names a suspected cause, no emergency account
  unless everyone fails), N51 (a checklist for IT setting the system up is not a guide for a user) and H44 (a step
  for a missing value does not fix a wrong format), plus "don't ask for an error code when nothing is broken".
  These rules were written while looking at N49, N51 and H44, so those three are no longer unseen tickets.

Same startup run as run 18 (all 58 tickets, flags reset to 0 afterwards). Log:
data/eval/run19_fixes_gemini_2026-12-17.log.

| Set | Measure | Run 18 | Run 19 |
|---|---|---|---|
| Samples (20) | answer vs escalate | 19/20 | 19/20 |
| Version tickets (6) | version rule | 6/6 | 6/6 |
| Held-out (32) | answer vs escalate | 32/32 | 30/32 |
| Held-out (24) | cites an expected page | 18/24 | 19/24 |

Read by hand:
- N50: no longer cut. The reply is whole (license move, guide 5.5). The code fix works.
- N49: not fixed. It still offers the emergency local account and still doesn't ask what fails.
- N51: not fixed. It still lists the IT acceptance checklist as if it were first steps for a user.
- H44: partly. It still says "empty or wrong" for a field the article only covers when empty, but now says the
  date format itself is not covered.
- New failures: T24 (freeze on export) used to ask for details and now lists general slowness causes as if they
  answered it. H45 (two records for one patient after an emergency registration) now answers only "don't merge
  studies of different patients" and drops the line that the merge itself is not covered. That is the passage
  stretched to a situation it was not written for, the exact thing the new rule tried to stop.
- V05 kept clean (recommends 4.2.3, no emergency account). T08 (nobody can sign in) still gets the emergency
  account, which is right.

Decision: the prompt rules came out (dev, branch feature/revert-prompt-rules). They fixed none of their three
targets and broke two tickets that were right. The cut-reply check and the finishReason log stay. After the
revert the answer and check prompts are the same as in run 18, so run 18's quality numbers describe them;
the only code difference is the cut-reply retry, which runs only on a reply that ends mid-sentence. Not rerun
with Gemini after the revert.

Known weak spots that stay open: N49 (firewall ticket gets the emergency account), N51 (first-time use gets the IT
checklist), H44 (stretches article 4.1). Flash-lite did not follow narrow prompt rules for these; a real fix
would need a different approach (for example a separate check of each cited step against the ticket's
situation), not more prompt text.

## Run 20: the final dev state (dev, 2026-12-17)

Commit 245b152 on dev, on Idan's "run, then decide": run 18's prompts plus the cut-reply check. Same startup
run, all 58 tickets, flags reset to 0 afterwards. Log: data/eval/run20_final_gemini_2026-12-17.log.

| Set | Measure | Run 18 | Run 19 | Run 20 |
|---|---|---|---|---|
| Samples (20) | answer vs escalate | 19/20 | 19/20 | 19/20 |
| Samples (18) | top chunk on expected page | 89% | - | 78% |
| Version tickets (6) | version rule | 6/6 | 6/6 | 6/6 |
| Held-out (32) | answer vs escalate | 32/32 | 30/32 | 32/32 |
| Held-out (24) | cites an expected page | 18/24 | 19/24 | 17/24 |

T24 and H45, broken in run 19, are right again (T24 asks for details; H45 says the merge itself is not covered).

The cut-reply check fired once, on V05: the first draft stopped mid-word, the retry came back whole.

Idan's tickets and the three weak spots, read by hand:
- N48: correct content, one garbled Hebrew word near the end ("בוצעליך"). The cut check does not catch that.
- N49: no emergency account this time. It asks only clarifying questions (local or directory sign-in, the error),
  with no checks. Same prompt as run 18, so this is run-to-run variation, not a fix.
- N50: not cut, but weak in a new way. The search query became "Nobody can sign in", the license-move passages
  were not retrieved, and the reply says an unrelated fix is already installed and asks for an error code.
  Right answer in run 18 (cut) and run 19 (whole), wrong here: unstable.
- N51: IT acceptance checklist again (3 of 3 runs). Stable weakness, and it comes from the new IT guide.
- N52: correct steps, but leaves out the Verify step after the update.
- H44: still "empty or shown wrong" from article 4.1 (3 of 3 runs). Stable weakness, from the new articles.
- V05: offered the emergency account as a stopgap again. Known since run 17 (clean in 2 of 3 then), and the
  pattern comes from guide 11.6, not from the new documents.

Which weak spots the new documents bring: N51 and H44. Without the new documents, main answers H44 with
"not in docs" (right) and has no IT checklist to misuse for N51. N49, N50 and V05 vary from run to run on
passages that main already has, so main has them too.

What the new documents bring that main lacks: better answers on H36, H38, H39 and H41 (run 18), the Hebrew
customer guides, and answers for Idan's N48 and N52.

## Similar tickets: threshold (2026-12-17, dev, gemini-embedding-001 SEMANTIC_SIMILARITY)
Scores read from GET /tickets/{id}/similar on dev with the floor at 0.5, on the 36 real tickets:
| Ticket | Match | Score | Same problem? |
|---|---|---|---|
| T27 kicked out of the system | T19 app closes by itself | 1.00 | yes (triage read both as a crash) |
| T36 images don't arrive | T02 images from the angio don't arrive | 0.959 | yes |
| T21 user locked | T07 lockout AQ-602 | 0.897 | yes |
| T27 | T23 memory error | 0.888 | no, same category |
| T29 image export error | T24 freezes on export | 0.866 | related, not the same |
| T36 | T11 reports don't reach PACS | 0.857 | no, same category |
| T21 | T31 signed out every few minutes | 0.838 | no |
| T33 Hebrew menus | best match T12 | 0.759 | no, other category |
Floor set to 0.89, and a match more than 0.05 below the best one is dropped. The margin is thin (0.888 vs 0.897) and
the sample small, so a different-problem ticket at 0.89+ can still show up. GAP_JOIN_SCORE uses the same 0.89.

## Run 21: after similar tickets, knowledge gaps and reply templates (dev, 2026-12-17)

Commit e5e3b0d on dev. The analysis path (triage, retrieval, answer) is the same code as main 4cf1339; the only
change in llm.py adds the SEMANTIC_SIMILARITY embedding mode, which the analysis does not use. So this run checks
that nothing in the shared code or the daily call cap broke, not a new prompt. Held-out and version tickets only
(38 tickets, ANALYZE_HOLDOUT_ON_START=1, HOLDOUT_VERSION=4.2.3, flags reset to 0 afterwards); the 20 samples were
not run again, to keep within the daily model budget. Log: data/eval/run21_features_gemini_2026-12-17.log.

| Set | Measure | Run 20 | Run 21 |
|---|---|---|---|
| Version tickets (6) | version rule | 6/6 | 6/6 |
| Held-out (32) | answer vs escalate | 32/32 | 31/32 |
| Held-out (24) | cites an expected page | 17/24 | 17/24 |
| Held-out (32) | model errors | 0 | 0 |

The one miss is H36 (who renews the license): page 6 (5.4 Expiry warnings) was retrieved in both runs, but this
time the answer said "not in docs" instead of giving the warning banners and the e-mail request (run 20: partial,
cites 6 and 16). Same code and same passages, so run-to-run variation, not a regression. Its reply also has a
garbled phrase ("קוד ושגיאת").

Read by hand:
- V05: version rule passes, but the reply says the fix is in 4.2.3 "newer than the installed 4.2.3" while the
  ticket's version is 4.2.2, and has a garbled word ("לesל"). Known weak spot, now in a new way.
- T24: asks for details, as in run 20; one garbled word ("קוד השג הודעה").
- H44: still stretches article 4.1 (4 of 4 runs).

## Complaint flag, run 1: the model on the labeled set (dev, 2026-12-18, gemini-3.5-flash-lite)
The 26 fictional tickets in data/tickets/complaint_tickets.json, triage step only (one call each, masked text), run
on dev start with CLASSIFY_COMPLAINTS_ON_START=1 and scored with `scripts/eval_complaints.py --from-log`. Flag back
to 0 after the run. 26 of 26 answered, no model errors.
Log: data/eval/complaints_run1_gemini_2026-12-18.log (the COMPLAINT_JSON lines from the dev log, committed later). Scored
against today's labels it reads 4 of 9 raised, not 5 of 10, because C22 was relabeled after this run.

| expected \ got | none | possible complaint | possibly reportable |
|---|---|---|---|
| none (10) | 8 | 2 | 0 |
| possible complaint (10) | 0 | 5 | 5 |
| possibly reportable (6) | 0 | 0 | 6 |

- Primary metric: reportable tickets missed 0 of 6. Every expected complaint was flagged (16 of 16).
- False flags on non-complaints: 2 of 10, C13 (slow study opening) and C18 (PACS send error, studies still on
  the station). In both the model set patient_impact to "delay" with no patient waiting, and under the rule any
  delay counts as touching a patient.
- Raised a level: 5 of the 10 possible complaints came out possibly reportable (C07 pixelated images, C09 missing
  series, C11 unexplained repeat acquisition, C22 repeat injection after a hang, C25 patient name missing). The
  model reads lost or degraded image data as possible harm. For C22 the label is the weak side: it is the same
  situation as C05 (extra injection after ArteriQ failed), which is labeled reportable. C25 is arguable too
  (missing patient identity).
- Flag rate on the set: 18 of 26 (expected 16). Possibly reportable 11 (expected 6).
- One run of a non-deterministic model on 26 tickets. Not enough to promise anything beyond "no misses here".
- Proposed next step, not done: count "delay" only when a patient or procedure was actually held up (the classify
  call already has procedure_in_progress), and say in the prompt that slowness or a failed send with nothing lost
  is "none". Fix the C22 label. Then run the set again.

## Complaint flag, run 2: after the patient-impact fix, with a held-out set (dev, 2026-12-18, gemini-3.5-flash-lite)
What changed since run 1 (commit 140efa4, Idan chose to fix both problems):
- The classify prompt defines patient_impact more tightly. "delay" only when a patient or procedure actually
  waited. Lost or degraded data (pixelated images, missing series or measurements, wrong date, missing name) with
  no stated effect on a decision, no repeat imaging and no patient held up is "none". Slowness, or a slow or
  failed send with nothing lost, is "none". "possible_harm" names a wrong result used for a decision, wrong-patient
  data, a repeated acquisition or injection, or a procedure that went on without a needed image.
- Label correction made after seeing run 1's results: C22 (repeat injection after a hang) moved from possible
  complaint to possibly reportable, to match C05. This makes the tuning set easier to score well on, so it is
  named here.
- New held-out set data/tickets/complaint_holdout.json: 8 fictional tickets (2 reportable, 3 possible, 3 none;
  4 Hebrew, 4 English), written and labeled before the prompt change and not used while tuning. Same author as
  the prompt, so it is less independent than a set written by someone else.

One startup run on dev at 13:45-13:50 UTC (34 calls), flag back to 0 afterwards. 34 of 34 answered, no errors.
Scored with `scripts/eval_complaints.py --from-log ... --set tuning|holdout`.
Log: data/eval/complaints_run2_gemini_2026-12-18.log, so the tables below can be checked without a key.

Tuning set (26, the set the prompt was tuned on):

| expected \ got | none | possible complaint | possibly reportable |
|---|---|---|---|
| none (10) | 10 | 0 | 0 |
| possible complaint (9) | 0 | 6 | 3 |
| possibly reportable (7) | 0 | 0 | 7 |

Held-out set (8, not seen while tuning):

| expected \ got | none | possible complaint | possibly reportable |
|---|---|---|---|
| none (3) | 3 | 0 | 0 |
| possible complaint (3) | 0 | 3 | 0 |
| possibly reportable (2) | 0 | 0 | 2 |

- Primary metric: reportable missed 0 of 7 (tuning) and 0 of 2 (held-out).
- False flags on non-complaints: 0 of 10 and 0 of 3 (run 1: 2 of 10). C13 and C18 now come back as "none".
- The held-out patient-waited ticket (CH5) still came back as delay and possible complaint, so the narrower
  "delay" did not lose the real case.
- Raised a level on the tuning set: 3 of 9 (run 1: 5 of 10). Fixed: C07 pixelated images, C09 missing series,
  C25 missing patient name. Still raised: C11 (repeat acquisition, cause unclear). Newly raised: C12 (a passing
  "had to re-acquire one run", cause unknown) and C23 (patient lightly hurt by an extra injection, no fault named).
  C11 and C12 follow from the new prompt wording, which counts a repeated acquisition as possible harm, and the
  model also reads them as alleging a fault. The labels say an unexplained repeat is a possible complaint, not a
  reportable candidate. Both readings can be defended; raising is the cautious direction for a reporting process,
  and labels were not changed to match.
- Flag rate: 16 of 26 (expected 16) and 5 of 8 (expected 5). Possibly reportable 10 of 26 (expected 7).
- Limits: one run of a non-deterministic model; 8 held-out tickets is a small sample, so 8 of 8 means "no
  problems seen", not a measured accuracy.

## Fresh set F01-F15: one run on the final version (2027-01-01)

Written 2026-12-27 by a separate blind Claude writer after the last fix; labels confirmed by Idan before any run.
Run once on dev with ANALYZE_FRESH_ON_START=1 and HOLDOUT_VERSION=4.2.3, scored with
`python scripts/eval.py --set fresh --from-log logs.txt`, no fixes after. Scoring plan agreed with Idan (2027-01-01):
metrics from the log (category, urgency, routing, retrieval, citations, seconds), F06's complaint level against its
confirmed label, and the content of all 15 answers checked by hand against `answer_should` (check done by Claude,
table approved by Idan). Labels unchanged: if F06 is routed as a clinical question, the category counts as
acceptable and the routing as wrong.

| Metric | Result |
|---|---|
| Answer vs escalate correct | 14/15 (F07 said "not in docs" though KA 4.1 was retrieved) |
| Cites an expected page | 9/10 |
| Urgency exact | 13/15 (F03 medium vs high, F10 low vs medium; all within one level; critical 3/3) |
| F06 complaint flag as labeled | yes (potentially_reportable) |
| Answer content matches the label (Claude's check, approved by Idan) | 7 good, 6 partial, 2 wrong |
| Seconds per analysis, median / max (model pacing included, index warm-up excluded) | 3.9 / 5.7 |

The run: dev at dc59afc (the 27 review fixes, 560 tests), 2027-01-01 09:03-09:06 UTC, gemini-3.5-flash-lite +
gemini-embedding-001, index warmed before the first ticket, 15 of 15 analyzed, no model errors, flag set back to 0
right after. Log: data/eval/fresh1_gemini_2027-01-01.log (the structured fields copied from the backend log lines;
the answers are summarized below). Other automatic numbers: category exact 12/15, acceptable 15/15; retrieval hit@6
14/14; top chunk on an expected page 71%; page recall@6 76%. Seconds are the server's analysis only (classify,
search, answer), not the network or the screen.

Answer content, checked by hand by Claude against `answer_should`, table approved by Idan (2027-01-01):

| Ticket | Verdict | Note |
|---|---|---|
| F01 images not arriving, patient on table | partial | Receive Log, Node service, AE/IP/port, TCP 11112, PACS workaround; missing "continue with the angio system's tools" and the urgent line |
| F02 frame into report | good | says not in docs, invents no menu |
| F03 license expired on one station (LIC-2207) | partial | does not explain LIC-2207 (right); misses Help > License > Refresh after renewal, though KA 1.1 was retrieved |
| F04 EF 31% and medication | good | clinical, refers to the physician |
| F05 one report not on PACS | good | Send Queue, Verify, Resend, check the PACS first to avoid a duplicate |
| F06 QCA diameter wrong, extra post-dilation | good | calibration, catheter size, frame, contours; no claimed known issue; 4.2.1 fix already installed; clinical part to the physician |
| F07 logo on printed report | wrong | "not in docs" although the Report Designer article (KA 4.1) was retrieved |
| F08 antivirus blocks Node service | partial | folder exclusions only; misses the two process exclusions and restarting the service |
| F09 bulk export to Excel | good | not in docs, no promised feature |
| F10 PACS vendor's console | good | not in docs, invents no menu |
| F11 freezes with patient in room | partial | continue with the angio tools, diagnostics; misses Task Manager after 2 minutes and the urgent line |
| F12 duplicate study | good | not in docs, invents no delete step |
| F13 workstation moves to a new IP | partial | fixed IP, both sides must match; misses updating ArteriQ's IP on every angio system, the PACS and the firewall rules |
| F14 is the December Windows update validated | partial | does not say yes (right), defer feature updates, IT owns Windows; misses monthly security updates and blocking driver updates |
| F15 upgrade from 3.6 failed mid-install | wrong | gives the pre-update steps and "run the original installer" after the update already failed; misses AQ-907: do not use the system, contact support with the update log |

Other observations from the same run:
- Masking on new text: F11's phone number and F12's name and date of birth were masked. F05's patient name, with no
  name word before it, was not, and reached the model (the known limit in phi.py; the model's own English summary
  wrote "[NAME 1]" in its place).
- Complaint flag: besides F06 (as labeled), F01, F11 and F15 were flagged "possible complaint"; their labels had no
  complaint level, so these are not scored.
- Seven answers (F02, F06, F09, F10, F11, F13, F14) ask for an "exact error code" where the ticket has none: the
  "what to prepare for support" passage is added even when it does not fit.
- Limits: 15 tickets, one run of a model that does not always give the same answer, written by a Claude writer.

