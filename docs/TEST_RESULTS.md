# Test results

All results below were produced on 11 Dec 2026 on a Windows 11 laptop (RTX 4050 6 GB, 16 GB RAM) against the **live GeM portal**. Nothing in this file is simulated.

## 1. Automated tests

```
cd backend
..\.venv\Scripts\python.exe -m pytest -q
72 passed, 1 warning in 5.4s
```

| File | Covers |
|---|---|
| `test_gem_connector.py` | Listing normalisation from a real GeM listing page, generic-title fallback, IST dates, status mapping, source links, robots.txt guard, content-hash change detection |
| `test_documents.py` | Real GeM bid PDF (GEM/2026/B/8291557) and RA PDF: field extraction with page references, bilingual label handling, "Not specified" for absent fields, RA → parent-bid link, claim-quote verification, injection-delimiter escaping, document Q&A (verified page citation, invented quote flagged as requiring verification, absent fact → "Not specified") |
| `test_relevance_matching.py` | Two-stage relevance (negative terms, word boundaries, canonical subsectors), eligibility logic (confirmed failure blocks qualification, unknown ≠ eligible, MSE/startup relaxation, certifications, expired bids), licence requirements from verified findings (missing licence blocks; OEM-satisfiable or post-award requirements stay unknown; unverified findings never decide), configurable weights |
| `test_api_workflow.py` | End-to-end API: PDF import → classify → match → brief → drafts → edit/approve/reject persistence → deadlines → digest; CSV validation; settings; run survives a GeM outage with the LLM disabled; document Q&A rejects empty questions and returns 503 without a model |
| `test_llm_gemini.py` | Gemini request shape (JSON schema, thinking level, key sent in header only), 400 → plain-JSON fallback, empty/blocked response rejected, per-step model routing, stale-model detection, cache-only mode makes no provider calls, cached answers still served while the circuit is open, template/unavailable output upgraded when a model returns |

Tests run offline with the LLM disabled (`LLM_PROVIDER=none`) and HTTP mocked where needed, so they are deterministic.

## 2. GeM connector — live verification

| Tool | Result |
|---|---|
| `search_tenders("radar", 2)` | 39 ongoing bids reported, 20 retrieved (2 pages) |
| `get_active_tenders()` | ≈49,350 ongoing bids on GeM at test time |
| `get_tender_details(bid_no)` | Record found for a live bid |
| `download_bid_document(url)` | Real bid PDF (129,878 bytes), `%PDF` check passed, cached |
| `get_corrigendum(b_id)` | Flags returned; no bid with a corrigendum found in the checked set (0 of 10) |
| `get_award_details(bid_no)` | Open bid → "not in status listing"; GEM/2025/B/6000000 → "Financial Evaluation" |
| robots.txt guard | `/resources/...` URL refused |

## 3. Agent runs

### Run 1–2 (discovery and dedup)
* Run 1: 22 keyword searches → **359 bids read, 344 new**, all from bidplus.gem.gov.in.
* Run 2 (same day): **0 new, 359 unchanged**. Deduplication and change detection work.

### Run 3 — local model (Ollama `qwen3-vl:4b-instruct`), 42 min, 0 errors

| Step | Result |
|---|---|
| Filter | 344 classified; 237 passed keyword Stage 1; 150 judged by the LLM; **122 confirmed relevant** |
| Documents | **12 bid PDFs analysed, 0 failed**, including one RA that pointed to its parent bid, which was fetched automatically. **153 of 154 LLM claims verified** against the cited page text |
| Match | 488 tender–client pairs; **119 qualified**; 0 blocked by a confirmed eligibility failure |
| Brief | 15 opportunity briefs |
| Outreach | 45 drafts (email, WhatsApp, follow-up), all pending human approval; none sent |
| Track | 25 relevant bids closing within 3 days; 10 checked for corrigenda |

Observations:
* All 488 pairs were *potentially eligible*. The analysed GeM bids did not state a turnover requirement, and buyer ATC attachments cannot be read (robots.txt). Unknown requirements are never treated as passes, so no pair is marked *eligible*. No analysed bid had a requirement any client clearly fails, so none was *ineligible*.
* Spot check: a bid titled "DISPLAY MONITOR 32 INCH, COMPUTER CPU…" scored 80.6 for the UAV client. Its item list contains FPV drones, a drone simulator and remote controllers (a drone training lab), and the client has built one before. This is a correct match.

### Gemini evaluation (before switching)

| Model | One structured call | Schema-valid |
|---|---|---|
| gemini-3.8-flash | 80 s, then a timeout | — |
| gemini-3.5-flash | 25–36 s | yes |
| **gemini-3.5-flash-lite** | **4–6 s** | **yes** |
| gemini-3.1-flash-lite | ~2 s | yes |

On the real pipeline with `gemini-3.5-flash-lite`:
* Bid PDF GeM-Bidding-10181719: 9.2 s, **9 of 9 claims verified**.
* 14 borderline tenders: 9 verdicts agreed with the 4B model and 5 differed. Gemini correctly rejected a military-history **book order** the 4B model had accepted. The 4 tenders it newly accepted each cite specific defence items from the item list (e.g. "Case Collector for INSAS Rifle"; "Zinc Chrome Ammunition" primer paint, which is the real GeM item name).

### Run 5 — Gemini 3.5 Flash-Lite, ~40 min, 0 errors

(Run 4 was interrupted by a session restart during discovery and is recorded as failed.)

| Step | Result |
|---|---|
| Discover | 360 bids read across 22 searches: **99 new, 3 updated, 258 unchanged, 23 newly expired** |
| Filter | 194 classified, 150 by Gemini (~3.6 s each), **82 newly relevant**, 173 open relevant in total; 124 earlier-model verdicts kept and queued for re-check |
| Documents | **25 bid PDFs analysed in 3 min 17 s, 0 failed**; 5 RA documents led to their parent bids being fetched; **271 of 271 Gemini claims verified** on the cited page; 43 analyses on record |
| Match | 437 pairs evaluated (255 unchanged skipped), **158 qualified** |
| Brief / Outreach | 15 briefs; 84 drafts pending human approval |
| Track | 38 relevant bids closing within 3 days |

Defect found and fixed: all 10 corrigendum checks in run 5 failed with `Failed to fetch`, because the GeM browser session had gone stale after ~35 minutes. Page-side requests now reload the listing once and retry, and a failed check is no longer counted as checked. Verified live: a request from a page that had lost its GeM context recovered on the retry.

### Runs 6–7: eligibility gate, rate-limit handling

* The matcher now also applies licence and certification requirements stated in **verified** document findings: Defence Industrial Licence, Drone Rules Type Certificate, ISO 9001, AS9100, CEMILAC and BIS. Result: **25 tender–client pairs are ineligible because of a confirmed requirement** and are excluded from the qualified list (176 qualified; 523 need verification).
* Run 6 hit Gemini's **free-tier daily quota** (`HTTP 429` after about 470–500 calls that day). The circuit breaker opened and the run completed:
  * earlier verdicts were kept for 61 tenders;
  * 3 tenders fell back to labelled rules;
  * new briefs and drafts were labelled templates.
* Defect found and fixed: while the circuit was open, cached LLM answers were ignored as well. Cached answers are now always served first because they cost nothing. Run 7 restored **125 Gemini capability judgements from the cache with zero API calls**.
* Template and fallback output (`template`, `rules (LLM unavailable …)`) and results from earlier models are upgraded automatically on the next run where the LLM is available. Approved, rejected and edited drafts are never touched.
* For unattended daily runs, use a billing-enabled Gemini key (paid tier) or the local Ollama provider.

## Document Q&A — live check (12 Dec 2026)

Run against a real GeM bid PDF (GeM-Bidding-10279107.pdf) with the local Ollama model, because the Gemini free-tier daily quota was exhausted at the time.

| Question | Result | Time |
|---|---|---|
| Past experience required? | "3 years … relaxed to 1 year for MSEs", 2 citations, both **verified** on p.2 | 39.9 s (includes cold model load) |
| Radar warranty period? | "Not specified in this document." (the bid does not mention it) | 4.1 s |

## System check (12–13 Dec 2026)

A full check of the running system against the live database (444 real GeM bids), followed by fixes. Every fix below has a test, and the suite is now **72 passed**.

**Passed as-is**

| Check | Result |
|---|---|
| Data integrity | 444/444 tenders are live GeM records with an https link on bidplus.gem.gov.in; 0 estimated values without a cited source; all 4 client profiles flagged fictional |
| AI claim honesty | All 427 stored AI document claims re-verified against the PDF text: 427 consistent with their stored "verified" flag, 0 mismatches |
| Eligibility gate | 0 qualified matches with a confirmed eligibility failure |
| Secrets | Gemini key found in 0 commits, 0 tracked files, 0 frontend build files; settings API returns no keys |
| External sending | No code path sends email, WhatsApp or any message |
| API | 14 read endpoints: all HTTP 200, slowest 0.6 s |
| UI | All 10 pages loaded in Edge with 0 console errors |
| GeM outage (real) | BidPlus returned HTTP 502 for the whole evening; run 9 logged it and completed all later steps on stored data |
| LLM fallback (real) | Gemini daily quota exhausted during run 9; Ollama answered 240 requests; 14 documents analysed while the model was unavailable were re-read (e.g. 13/13, 14/14 claims verified) |

**Found and fixed**

| Problem | Fix |
|---|---|
| A draft could be approved after its match became ineligible or its bid closed (approval did not re-check) | Approval and regeneration re-check the match (HTTP 409); stale pending drafts are withdrawn with the reason. On the live data: 9 withdrawn (6 closed bids, 3 confirmed-ineligible) |
| Briefs and drafts were written for bids that had already closed | Only open, not-ineligible matches get new briefs/drafts |
| After a failed GeM connection, every later GeM session in the run failed ("Playwright Sync API inside the asyncio loop") | A failed open now stops Playwright; once GeM is down or blocked, later steps skip it instead of retrying |
| A portal 502 was reported as "timeout" after a 45 s wait | 5xx responses are reported as such, immediately |
| Windows Modern Standby froze a run for 50 minutes | Runs ask Windows not to idle-sleep while working (a closed lid still sleeps) |
| An interrupted run still showed a "running" step | Startup closes such steps as "interrupted" |
| 42 of 54 AI emails were a single block of text | Email layout added to the prompt; existing pending drafts re-spaced (whitespace only, no word changed) |
| Document Q&A on a small model answered "Not specified" for a value that was in the bid (turnover, p.1) | Question-focused excerpts; a miss in a partial read is reported as "requires verification" |
| Settings said "falling back to rules"; deadlines said "closed 1d ago" for 11 hours; "1 days left" | Fallback status shown; accurate hours/days wording |
| Frontend bundle over 500 kB | Pages load on demand; vendor and chart libraries in separate cached chunks |

**Known limitations (not fixed)**

* Gemini free tier: about 500 requests/day; a full run can use most of it. The fallback keeps runs working, at lower speed and accuracy; a paid-tier key removes the limit.
* The local model reads at most about 5,000 characters of a long bid, so its findings on long documents are less complete; they are labelled and redone by Gemini later.
* The API has no login. It listens only on 127.0.0.1, which is fine on one laptop but not for shared or hosted use.
* Scheduled runs need the laptop awake; a closed lid still sleeps.
