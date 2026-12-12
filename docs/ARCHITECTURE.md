# ANS Sentinel — Architecture

## System diagram

```mermaid
flowchart LR
    subgraph Sources["Tender sources"]
        GEM["GeM BidPlus<br/>bidplus.gem.gov.in<br/>(public listing + bid PDFs)"]
        MAN["Manual import<br/>genuine GeM PDFs / CSV"]
    end

    subgraph Backend["FastAPI backend (Python)"]
        direction TB
        CONN["GeM connector (Playwright)<br/>search_tenders · get_active_tenders<br/>get_tender_details · download_bid_document<br/>get_corrigendum · get_award_details"]
        ORCH["Stateful orchestrator<br/>Discover → Filter → Documents → Match<br/>→ Brief → Outreach → Track"]
        REL["Relevance<br/>Stage 1 keywords · Stage 2 LLM"]
        DOC["Document intelligence<br/>PyMuPDF · GeM field parser<br/>LLM claims + quote verification"]
        MATCH["Hybrid matching<br/>weighted score · eligibility gate"]
        GEN["Briefs & outreach<br/>fact sheet → LLM prose → guard"]
        LLM["LLM gateway<br/>Ollama / OpenAI / Gemini / Anthropic<br/>JSON schema · retries · cache · circuit breaker"]
        SCHED["APScheduler<br/>08:00 IST digest"]
        DB[("SQLite<br/>tenders · documents · analyses<br/>clients · matches · briefs · drafts<br/>runs · events · llm_cache")]
    end

    UI["React dashboard<br/>(Vite · Tailwind · Recharts)"]
    HUMAN(["BD team<br/>approve / reject / edit"])

    GEM --> CONN --> ORCH
    MAN --> ORCH
    ORCH --> REL & DOC & MATCH & GEN
    REL & DOC & MATCH & GEN --> LLM
    ORCH <--> DB
    SCHED --> ORCH
    UI <-->|REST /api| Backend
    HUMAN --> UI
```

## Agent state machine

```mermaid
stateDiagram-v2
    [*] --> Discover
    Discover --> Filter: bids upserted (dedup by bid no. + URL, change log)
    Discover --> Filter: source failed → keep stored data, mark source down
    Filter --> Documents: only new/changed tenders re-classified
    Documents --> Match: relevant + open + no analysis yet (top-N by relevance)
    Documents --> Documents: RA document → fetch parent bid document
    Match --> Brief: only pairs whose inputs changed
    Brief --> Outreach: qualified matches only (never ineligible)
    Outreach --> Track: drafts created as PENDING
    Track --> AwaitApproval: deadlines, corrigenda checked
    AwaitApproval --> [*]: human approves / rejects in Outreach Center
```

## Design decisions

| Concern | Decision |
|---|---|
| GeM access | GeM serves an F5 JavaScript challenge to non-browser clients. The connector drives a plainly identified Playwright browser (Edge or Chromium) on the public `/all-bids` page and lets the page's own CSRF token authorise the same `/all-bids-data` request the page makes. No login, CAPTCHA solving or stealth. If a CAPTCHA appears the connector raises `GeMBlocked` and the run continues on stored data. |
| robots.txt | `/resources/` and `/bg_emd/…` are disallowed; `download_bid_document` refuses those paths (ATC attachments are recorded but never fetched). |
| Timezone | GeM Solr dates end in `Z` but the portal renders them with UTC getters, i.e. the digits are IST. Stored as naive IST; compared with IST "now". |
| Deadline truth | The listing is authoritative (it reflects auto-extensions/corrigenda); a different date inside the PDF is logged as an extension. |
| Critical decisions | Eligibility, qualification, what to fetch, and what to re-process are deterministic code. The LLM classifies, extracts free-text claims and writes prose. |
| Hallucination control | Deterministic extraction for structured fields (with page refs). LLM claims must quote the page; quotes are verified against page text (≥70 % token overlap) — unverifiable claims are flagged "Requires verification". Missing values are "Not specified". |
| Prompt injection | Document text is wrapped in `<untrusted_document>` with a closing-tag escape; the system prompt instructs the model to treat it as data only. Outputs are schema-validated; prose for outreach is checked by an eligibility-claim guard. |
| Cost / speed | LLM cache keyed by prompt hash; per-run and per-step call budgets; unchanged tenders and unchanged match inputs are skipped via content hashes. |
| Failure isolation | Each keyword, tender, document and pair is wrapped individually; a failed step is recorded and later steps still run on stored data. A circuit breaker opens after 3 consecutive LLM failures (5 min) and everything falls back to labelled rule-based output. |
| Human in the loop | Drafts are created `pending`; approval only changes workflow state. No external sending exists in the codebase. |

## Matching model

`fit = Σ wᵢ · componentᵢ` (default weights 35/25/15/10/10/5, configurable in Settings):

* **Capability (35)** — lexical overlap between client capability phrases and tender text/specs, blended 50/50 with an LLM capability judgement when available.
* **Eligibility (25)** — share of eligibility checks passed (unknown = 0.5).
* **Experience (15)** — similar past projects, same buyer type, years in operation.
* **Financial (10)** — estimated value (or EMD-implied value) vs. preferred contract range and turnover.
* **Geographic (10)** — consignee states vs. coverage.
* **Strategic (5)** — strategic A&D buyer, sector alignment, relevance score.

Eligibility gate (separate from the score): turnover, years of experience (with MSE / Startup relaxations read from the document), required certifications, OEM authorisation, Make-in-India preference, and the submission window. Any confirmed mandatory failure ⇒ `ineligible` ⇒ never `qualified`. Any unknown ⇒ `potentially_eligible`. Qualified = not ineligible ∧ fit ≥ 55 ∧ bid open.
