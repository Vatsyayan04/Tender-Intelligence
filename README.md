# ANS Sentinel — Tender Intelligence Agent

An AI-assisted tender intelligence platform for **ANS**, an aerospace & defence consultancy. ANS Sentinel continuously reads the **Government e-Marketplace (GeM)** for aerospace, defence and space bids, reads the bid documents, checks each opportunity against client capability profiles, and prepares opportunity briefs and client outreach for human approval.

```
Discover → Filter → Extract → Analyse → Match → Brief → Draft → Approve → Track
```

> **Data policy.** Every tender in the system is a real public GeM bid, retrieved live from `bidplus.gem.gov.in` or imported manually by a user from a genuine GeM document. Each record keeps its bid number, original GeM link, retrieval timestamp and last-verified date, and is badged **GeM live** or **Manual import**. **Only the four client companies are fictional** — they are seeded demonstration profiles, labelled *Fictional demo profile* everywhere in the UI.

---

## 1. Quick start (Windows)

Prerequisites: Python 3.11+, Node 18+, Microsoft Edge (preinstalled on Windows) or Playwright Chromium. Optional: [Ollama](https://ollama.com) for free local AI.

```powershell
.\setup.ps1                      # venv, Python deps, Chromium fallback, npm install + build, creates .env
ollama pull qwen3-vl:4b-instruct # optional: free local LLM (default provider)
.\start.ps1                      # http://127.0.0.1:8000  (dashboard + API, single process)
```

Development mode (hot reload): `.\start.ps1 -Dev` → API on :8000, dashboard on http://127.0.0.1:5173.

Manual start:

```powershell
cd backend;  ..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
cd frontend; npm run dev
```

Then click **Run Tender Intelligence Agent** (top right). The first run syncs GeM (~1.5 min), classifies, reads bid PDFs, scores clients and drafts briefs/outreach; progress streams live on **Agent Activity**.

### AI provider

Set in `.env` (never exposed to the browser):

| `LLM_PROVIDER` | Notes |
|---|---|
| `gemini` (**recommended**) | `GEMINI_API_KEY` from https://aistudio.google.com/apikey. Default model `gemini-3.5-flash-lite`: measured at 2–6 s per structured call, with Gemini's strict JSON-schema output. Use a billing-enabled (paid tier) key for full runs, because free-tier daily quotas are small and free-tier prompts may be used by Google to improve its products. |
| `ollama` | Free and fully local. Default `qwen3-vl:4b-instruct` (fits a 6 GB GPU with `OLLAMA_NUM_CTX=4096`). |
| `openai` | `OPENAI_API_KEY`; `OPENAI_BASE_URL` also works for any OpenAI-compatible server (Groq, LM Studio, vLLM). |
| `anthropic` | `ANTHROPIC_API_KEY`. |
| `none` | Deterministic rules only. Every output is labelled "Rules"/"Template". |

Optional: `LLM_MODEL_FILTER` / `_MATCH` / `_DOCS` / `_WRITE` pick a different model per step (e.g. `LLM_MODEL_WRITE=gemini-3.5-flash` for richer briefs). When you switch models, results produced by the previous model are re-checked with the new one on later runs (new work first, within each step's budget). Approved, rejected or edited drafts are never regenerated.

If the provider fails or rate-limits, a circuit breaker opens and the pipeline continues with clearly labelled rule-based output. When a step's AI budget is spent, identical prompts are still answered from the cache at no cost.

---

## 2. What it does

| Page | Purpose |
|---|---|
| **Overview** | KPI cards with 24-hour deltas and a 14-day discovery trend, today's tasks (new bids to review, closing today / within 3 days, approvals waiting, documents to analyse, deadline changes), opportunity pipeline by fit band, eligibility mix, recently discovered bids, top qualified opportunities, subsector distribution, live agent activity and GeM sync status. A global search and a needs-attention bell sit in the top bar. |
| **Tender Explorer** | Search and filter by organisation, sector/subsector, deadline window, AI relevance, status and data origin. Detail drawer: overview, two-stage relevance explanation, document intelligence, matching clients, change log and corrigenda. On-demand "Analyse bid document". **Document workspace**: the bid PDF beside its extracted terms and AI findings; every page chip jumps the viewer to the cited page, and each finding shows its verbatim quote and verification status. **Ask about this document**: questions are answered only from the PDF's own text; every cited quote is checked against the page it claims (≥ 70 % token overlap) and marked *verified* or *requires verification*, and an absent fact returns "Not specified in this document." With no LLM available the endpoint returns 503 rather than a guessed answer. |
| **Opportunity Matches** | Ranked tender × client pairs with fit-score bars, eligibility status, a six-component weighted breakdown, mandatory eligibility checks with evidence, capabilities, gaps, risks, recommended action and the **opportunity brief** (view, copy, export .md, print/PDF). |
| **Client Intelligence** | Add / edit / delete client profiles (products, capabilities, certifications, turnover, MSME/startup status, local content, coverage, contract size, past projects). Saving re-scores the client against all open relevant tenders. |
| **Outreach Center** | Client email, WhatsApp message and follow-up email per qualified match. **Approve · Reject · Edit · Regenerate · Copy · Export**, with pending/approved/rejected/withdrawn states. Approval is re-checked against the match at the moment of approval: a draft for a closed bid or a confirmed-ineligible match cannot be approved, and the agent withdraws such pending drafts with the reason shown (human decisions are never changed). Approval records the decision only — nothing is sent. |
| **Deadline Tracker** | Critical/high/medium/low/expired urgency, recently expired bids, and the client opportunities attached to each deadline. |
| **Morning Digest** | New relevant tenders, best matches, urgent deadlines, pending approvals and recommended actions. Generated daily at 08:00 IST (configurable) or on demand; exportable. |
| **Agent Activity** | Real execution of each run: step status and timings, counts, and a filterable log of decisions, warnings and errors; run history. |
| **GeM Integration** | Connection status, last successful sync, totals (retrieved / relevant / analysed / new / updated / expired / corrigenda), sync history and errors, a **live tool console** for the six connector tools, and the **manual import** fallback (GeM PDF / CSV). |
| **Settings** | Matching weights (with re-score), digest schedule, GeM search scope, AI provider health (primary status, and whether the fallback model is standing by or answering). |

---

## 3. GeM integration

### How access works (verified against the live portal)

* Plain HTTP clients receive an **F5 JavaScript challenge** page (`/TSPD/…`) instead of the listing and instead of bid PDFs, so `requests`/BeautifulSoup alone cannot read GeM.
* The connector therefore opens the public `https://bidplus.gem.gov.in/all-bids` page in a **plainly identified Playwright browser** (Microsoft Edge, or bundled Chromium). No login, no CAPTCHA, no stealth flags. If a CAPTCHA or login wall ever appears, the connector raises `GeMBlocked`, marks the source down, and the run continues on stored data.
* Bids are loaded the way the page loads them: `POST /all-bids-data` with the CSRF token the page embeds (`#cname`/`#chash`), issued from inside the page. Results are GeM's own Solr JSON (bid number, internal id, category, quantity, ministry, department, start/end dates, status).
* Bid PDFs: `/showbidDocument/<id>` (RA: `/showradocumentPdf/<id>`), fetched with the browser session and cached on disk.
* Corrigenda: `POST /public-bid-other-details/<id>` → `/bidding/bid/viewCorrigendum/<id>` (the calls behind the "View Corrigendum" link).
* `robots.txt` disallows `/resources/` and three `/bg_emd/` endpoints; the connector refuses those paths. Buyer ATC attachments under `/resources/` are recorded as links but never fetched.
* Requests are throttled (`GEM_REQUEST_DELAY`, default 2 s), retried with back-off on 429/503, and re-establish the session on token expiry.

### Connector tools (`backend/app/connectors/gem.py`)

| Tool | Verified behaviour |
|---|---|
| `search_tenders(keyword, max_pages)` | Full-text search of ongoing bids, 10 per page, newest first. e.g. `drone` → 205 ongoing bids, `radar` → 39. |
| `get_active_tenders()` | Latest ongoing bids across all categories (≈49,000 ongoing at test time). |
| `get_tender_details(bid_no)` | Current listing record for one bid number (ongoing, else Bid/RA status listing). |
| `download_bid_document(url)` | Public bid/RA PDF via the browser session; PDF magic-byte check; disk cache; robots guard. |
| `get_corrigendum(b_id)` | Corrigendum/representation flags and corrigendum text. |
| `get_award_details(bid_no)` | Evaluation status from the public Bid/RA status listing (Not Evaluated / Technical / Financial Evaluation / Bid Award). The endpoint returns HTTP 404 for zero hits, treated as "not in listing". |

### Change detection

Records are deduplicated by `(source, bid_no)` and by canonical URL. A content hash detects modifications; field-level changes (deadline, quantity, status…) go to each tender's change log. Bids past their deadline are marked expired. The listing deadline is authoritative: the PDF carries the *original* end date, and a mismatch is logged as an auto-extension/corrigendum. Unchanged tenders are not re-classified, unchanged documents are not re-read, and unchanged tender/client pairs are not re-scored.

### Reference repositories evaluated

| Repo | Approach | Outcome |
|---|---|---|
| `kshitizjangra/gem-mcp` | `requests` POST to `/all-bids-data` with the `csrf_gem_cookie` | Endpoint/field names were useful. Plain `requests` now receives the F5 challenge, so this does not work as-is. MongoDB dependency. No licence file — code not copied. |
| `kansalakshat/Tender-os` | Playwright on `/all-bids`, card scraping, robots compliance | Confirms browser-driven access and the absence of a CAPTCHA. We call the JSON endpoint from inside the page instead of scraping cards (richer, more stable fields). No licence file — code not copied. |
| `saumya-qure/gem-bids` | Local proxy fed with cookies/CSRF copied from a user's browser via a bookmarklet | Manual token transplant; not suitable for an unattended agent. |

Only facts about the public interface (paths and field names) were reused; all code here is original.

### Manual import fallback

GeM Integration → Manual import:

* **PDF:** upload a GeM bid document. Bid number, dates, buyer and items are read *from the document*; the record is labelled **Manual import**, analysed and matched. If the bid already exists from the live sync, the document is attached to that record instead of creating a duplicate.
* **CSV:** required columns `bid_no,title,source_url` (template downloadable). Rows without an original http(s) link are rejected.

---

## 4. Intelligence pipeline

* **Relevance (two-stage).** Stage 1 is a weighted domain vocabulary (≈120 A&D/space terms, buyer organisations, negative terms such as housekeeping and stationery) with word-boundary matching. Stage 2 is an LLM classification with a structured output: sector, canonical subsector, relevance score, reasoning, technologies, products/services. Keywords alone never decide; the LLM can reject a keyword hit (e.g. "Repair of Radar Station building" → civil works).
* **Document intelligence.** PyMuPDF extracts text page by page (Tesseract OCR is used for image-only pages if installed). A deterministic parser reads GeM's standard bilingual fields — turnover, years of experience, MSE/Startup relaxation, documents required, estimated value, EMD/ePBG, MII and MSE purchase preference, consignee location, delivery days, dates — **each with document name and page**. The LLM then extracts procurement requirements, specs, certifications, eligibility, submission instructions, disqualification and delivery conditions as claims that must carry a page number and a verbatim quote. Each quote is **verified against the page text**, and failing claims are flagged "Requires verification". Anything absent is "Not specified". RA documents that defer to a parent bid trigger an automatic fetch of the parent bid document.
* **Prompt-injection hygiene.** Tender text is passed inside `<untrusted_document>` delimiters (closing tags inside documents are neutralised), with instructions to treat it as data. All outputs are schema-validated.
* **Matching.** A weighted score (capability 35, eligibility 25, experience 15, financial 10, geographic 10, strategic 5; editable) plus a separate **mandatory eligibility gate**. The gate checks turnover, experience (with MSE/startup relaxation), required certificates, and licences or certifications stated in *verified* document findings (Defence Industrial Licence, Drone Rules Type Certificate, ISO 9001, AS9100, CEMILAC, BIS). A requirement the OEM may meet, or one needed only before the supply order, counts as unknown, not a failure. A confirmed failure ⇒ *Ineligible based on a confirmed requirement* ⇒ never qualified; unknown ⇒ *Potentially eligible — verification required*. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
* **Briefs & outreach.** Built from a fact sheet of stored, validated data only. The LLM writes prose; eligibility and requirement sections are always taken from the facts; a guard rejects any draft claiming eligibility the evidence does not support, falling back to a labelled template. Every draft includes the original GeM link.

---

## 5. Tests

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
```

The 72 automated tests run offline against **genuine GeM fixtures** (a real bid PDF, a real RA PDF and a real listing page captured from the portal). They cover listing normalisation and source links, robots guard, IST dates, change hashing, deterministic PDF extraction with page refs, "Not specified" handling, claim verification, injection delimiter escaping, two-stage relevance, eligibility logic (confirmed failure blocks qualification, unknown ≠ eligible, MSE relaxation, certifications, expiry), configurable weights, the outreach eligibility guard, and the end-to-end API workflow (PDF import → match → brief → drafts → edit/approve/reject persistence → deadlines → digest → CSV validation). They also confirm the run survives a GeM outage with the LLM disabled. Live-portal verification results are in [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

---

## 6. Project structure

```
backend/
  app/
    connectors/gem.py        GeM connector + 6 tools
    connectors/importer.py   manual PDF/CSV import
    agent/orchestrator.py    stateful pipeline, events, budgets, recovery
    services/relevance.py    two-stage filtering
    services/documents.py    PDF extraction, GeM field parser, LLM claims + verification
    services/matching.py     hybrid scoring + eligibility gate
    services/briefs.py       briefs, outreach drafts, eligibility guard
    services/digest.py       morning digest
    llm.py                   provider gateway (Ollama/OpenAI/Gemini/Anthropic), cache, circuit breaker
    main.py                  FastAPI routes (+ serves built dashboard)
    scheduler.py             APScheduler 08:00 IST digest
    seed.py                  four FICTIONAL demo clients
  tests/                     pytest suite + genuine GeM fixtures
frontend/                    React + Vite + Tailwind + Recharts dashboard
docs/                        architecture, demo script, test results
data/                        SQLite DB + cached bid PDFs (created at runtime)
```

## 7. Known limitations

* **GeM only, by design.** CPPP, Defence eProcurement, DRDO, HAL, ISRO and iDEX are not integrated (the brief prioritised GeM). Their records can be loaded through the CSV import, keeping their original links.
* GeM's listing does not publish estimated value or consignee location. These come from the bid PDF, so they are known only for analysed tenders (the agent analyses the most relevant first, `GEM_MAX_DOCS_PER_RUN` per run).
* Buyer ATC attachments live under `/resources/`, which robots.txt disallows, so they are not read. Briefs flag that ATC terms must be reviewed manually.
* The default local model (4B parameters) is fast and free but less nuanced than hosted models, and occasionally over-includes borderline items (e.g. generic IT kit bought by a drone unit). Switching `LLM_PROVIDER` to Gemini/OpenAI/Anthropic improves classification and prose with no code change.
* Consignee addresses are masked by GeM (`*****Udhampur`); only the visible town is used for geographic fit.
* OCR requires a separate Tesseract install; without it, scanned PDFs are flagged rather than read.
* Award details reflect the public Bid/RA status listing; award documents themselves are not parsed.
* Gemini's free tier allows roughly 500 Flash-Lite requests a day; one full run uses about 350–500. On a free key, set `LLM_FALLBACK_PROVIDER=ollama` so a local model takes over while Gemini is rate-limited (one Gemini attempt, then the fallback; a daily-quota 429 pauses Gemini for 30 minutes at a time). Without a fallback, later steps use labelled templates or rules. Either way, the output is labelled with the model that produced it and redone by Gemini on the first run after the quota resets. Use a paid-tier key for daily operation.
* Single-user prototype: no authentication or roles; SQLite; one agent run at a time.
* Outreach is never sent. Approval only changes workflow state, as specified.
