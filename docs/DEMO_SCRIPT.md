# ANS Sentinel — 5-minute demo script

**Setup (before the audience joins):** `.\start.ps1`, open http://127.0.0.1:8000, and make sure Ollama is running (or a hosted provider is set in `.env`). Have at least one completed agent run so data is present. Keep one browser tab on **Agent Activity**.

---

### 0:00 – 0:30 · The problem and the promise

> "ANS's analysts read GeM by hand every morning: thousands of bids, mostly irrelevant, each with a 20-page bilingual PDF. Sentinel does the reading. It finds the A&D bids, reads the documents, checks each client's eligibility against the actual clauses, and hands the analyst a brief and a draft. A human approves everything that leaves the building."

Show **Overview**: KPIs, top qualified opportunities, subsector chart, GeM sync status ("Last successful sync …").

Point out: *"Every tender here is a real GeM bid with its bid number and a link back to GeM. Only the four client companies are fictional — see the badge."*

### 0:30 – 1:30 · Run the agent live

Click **Run Tender Intelligence Agent** → **Agent Activity**.

- Step cards fill as they run: *Discover → Filter → Documents → Match → Brief → Outreach → Track*.
- In the event log, point out real decisions: "344 new/changed tenders… ~237 pass the keyword pre-filter", deadline extensions detected, "unchanged — skipped".
- Make the point: *"This is the real execution log, not an animation. If GeM is unreachable, the step is marked failed, the source goes red, and the rest of the pipeline continues on stored data."*

(A full run takes minutes with a local model, so let it continue in the background.)

### 1:30 – 2:30 · A real tender, read and understood

**Tender Explorer** → filter **Subsector = UAV / drones** (or search "drone") → open a bid with the *Document analysed* marker.

- **Overview:** buyer ministry/department, quantity, deadline countdown, **View on GeM** link (open it to prove it is real).
- **Relevance:** Stage 1 keyword hits → Stage 2 AI verdict with sector, subsector, technologies and reasoning.
- **Document intelligence:** turnover, experience, MSE relaxation, EMD/ePBG, MII, delivery days, location. **Each has a page citation** (e.g. *GeM-Bidding-….pdf · p.2*). Fields the document does not state read **Not specified**. AI-extracted claims show **Verified** (quote found on that page) or **Requires verification**.
- **Change tracking:** deadline extensions and corrigenda detected between syncs.

### 2:30 – 3:30 · Matching and the eligibility gate

**Opportunity Matches** → open the top match.

- Fit-score ring and the six weighted components (capability 35 · eligibility 25 · experience 15 · financial 10 · geography 10 · strategic 5).
- **Eligibility checks**, one line each, with evidence: *"Bid requires 3 years' experience; Aerovyom has 6 — met"*; certifications; MSE relaxation; deadline.
- Then show a high-capability but **Ineligible** pair (filter Eligibility = Ineligible): *"Strong product fit, but the turnover clause fails, so the system will not recommend it, no matter how good the score. Unknowns are never treated as passes; they become 'verification required'."*
- (Optional) **Settings** → move a weight slider → **Re-score**: the ranking updates.

### 3:30 – 4:15 · Brief

On the qualified match → **Brief** tab: executive summary, why it fits, requirements with sources, eligibility, risks, recommended action, GeM link. **Copy** / **Export .md** / **Print**.

### 4:15 – 4:50 · Outreach, with a human in the loop

**Outreach Center** → the same match:

- Email, WhatsApp and follow-up drafts, all grounded in the brief's facts.
- **Edit** a sentence → Save; **Regenerate** the WhatsApp message; **Approve** the email; **Reject** the follow-up.
- The approved/rejected tabs update: *"Approval records a decision. Nothing is sent; the system has no send capability."*

### 4:50 – 5:00 · Every morning, automatically

**Morning Digest**: new relevant bids, best matches, urgent deadlines, pending approvals. *"This is generated at 08:00 IST each day."*

**GeM Integration**: the connector's six tools in the live console (run `search_tenders "radar"` live) and the manual PDF/CSV fallback.

---

**Likely questions**

- *Is this scraping?* It uses GeM's public listing page in a normal browser, at a throttled rate, honours robots.txt, and has no login and no CAPTCHA bypass. If GeM shows a challenge, the connector stops.
- *What if the AI is wrong?* Every document claim must cite a page and a verbatim quote that is checked against the PDF. Eligibility is decided by deterministic rules, not by the model.
- *Other portals?* The connector interface is source-agnostic; CPPP/DPP can be added as connectors, and the CSV import works today.
