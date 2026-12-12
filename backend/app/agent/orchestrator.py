"""Stateful tender-intelligence agent.

Discover → Filter → Extract → Analyze → Match → Brief → Draft → (pause for human approval) → Track

Every step writes AgentEvents (what was decided and why) and persists its results
immediately, so a failure in one tender or one source never loses earlier work and
never stops the run. Critical decisions (eligibility, qualification, what to fetch)
are deterministic; the LLM is used for contextual classification and prose.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import traceback
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select

from .. import config, llm
from ..connectors.gem import GeMBlocked, GeMConnector, GeMError, content_hash
from ..db import SessionLocal
from ..models import (AgentEvent, AgentRun, Brief, Client, DocumentAnalysis, Match, OutreachDraft, Setting, Source,
                      Tender, TenderDocument, utcnow)
from ..services import briefs as brief_svc
from ..services import documents as doc_svc
from ..services import matching as match_svc
from ..services import relevance as rel_svc
from ..timeutil import now_ist, parse_dmy

log = logging.getLogger(__name__)

STEPS = ["discover", "filter", "documents", "match", "brief", "outreach", "track"]
STEP_LABELS = {
    "discover": "Discovering tenders", "filter": "Filtering relevant opportunities", "documents": "Reading documents",
    "match": "Evaluating clients", "brief": "Generating briefs", "outreach": "Preparing outreach",
    "track": "Tracking deadlines & awaiting approval",
}
_run_lock = threading.Lock()
_current_run_id: int | None = None


def current_run_id() -> int | None:
    return _current_run_id


class Run:
    def __init__(self, run_id: int):
        self.run_id = run_id
        self.db = SessionLocal()
        self.run = self.db.get(AgentRun, run_id)
        self.stats: dict = {}
        self.opts = self.run.options or {}
        self.use_llm = self.opts.get("use_llm", True)
        self.gem_down: str | None = None     # set when GeM failed earlier in this run
        self.gem: GeMConnector | None = None
        self.errors = 0

    # ── bookkeeping ──────────────────────────────────────────────────────────
    def event(self, step: str, message: str, level: str = "info", **data) -> None:
        self.db.add(AgentEvent(run_id=self.run_id, step=step, level=level, message=message[:2000], data=data))
        self.db.commit()
        if level == "error":
            self.errors += 1

    def step_start(self, step: str) -> None:
        steps = dict(self.run.steps or {})
        steps[step] = {"status": "running", "label": STEP_LABELS[step], "started_at": utcnow().isoformat()}
        self.run.steps, self.run.current_step = steps, step
        self.db.commit()
        self.event(step, f"{STEP_LABELS[step]}…")

    def step_end(self, step: str, summary: str, status: str = "completed", **counts) -> None:
        steps = dict(self.run.steps or {})
        steps[step] = {**steps.get(step, {}), "status": status, "finished_at": utcnow().isoformat(),
                       "summary": summary, "counts": counts}
        self.run.steps = steps
        self.stats[step] = counts
        self.run.stats = dict(self.stats)
        self.db.commit()
        self.event(step, summary, "info" if status == "completed" else "warn", **counts)

    # ── step 1: discover ─────────────────────────────────────────────────────
    def discover(self) -> None:
        self.step_start("discover")
        src = self.db.scalar(select(Source).where(Source.key == "gem"))
        kw_setting = (self.db.get(Setting, "search_keywords") or Setting(value={})).value or {}
        keywords = self.opts.get("keywords") or kw_setting.get("keywords") or config.GEM_SEARCH_KEYWORDS
        pages = int(self.opts.get("pages_per_keyword") or kw_setting.get("pages_per_keyword") or config.GEM_PAGES_PER_KEYWORD)
        new = updated = unchanged = seen = 0
        failed_kw: list[str] = []
        src.last_attempt_at = utcnow()
        self.db.commit()
        if self.opts.get("skip_discovery"):
            self.step_end("discover", "Discovery skipped by run options; using stored tenders.", new=0, updated=0)
            return
        try:
            self.gem = GeMConnector()
            self.gem.open()
            self.event("discover", "GeM session established (public /all-bids listing, browser session).")
        except GeMBlocked as e:
            self.gem, self.gem_down = None, f"blocked ({str(e)[:80]})"   # a block is respected: no retries this run
            self._source_down(src, f"Blocked: {e}")
            self.step_end("discover", f"GeM blocked automated access ({e}). Continuing with stored data and manual imports.",
                          status="failed", new=0, updated=0)
            return
        except Exception as e:  # noqa: BLE001
            self._source_down(src, str(e))
            self.step_end("discover", f"GeM unavailable ({str(e)[:160]}). Continuing with previously retrieved real data.",
                          status="failed", new=0, updated=0)
            self.gem, self.gem_down = None, str(e)[:120]
            return
        for kw in keywords:
            try:
                res = self.gem.search_tenders(kw, max_pages=pages)
            except (GeMError, Exception) as e:  # noqa: BLE001 - one keyword must not stop the run
                failed_kw.append(kw)
                self.event("discover", f"Search '{kw}' failed: {str(e)[:200]}", "warn")
                continue
            n_new = n_upd = 0
            for rec in res["records"]:
                seen += 1
                outcome = self._upsert(rec, kw)
                new += outcome == "new"
                updated += outcome == "updated"
                unchanged += outcome == "unchanged"
                n_new += outcome == "new"
                n_upd += outcome == "updated"
            self.db.commit()
            self.event("discover", f"'{kw}': {res['total']} ongoing bids on GeM; fetched {len(res['records'])} "
                                   f"({n_new} new, {n_upd} updated).", keyword=kw, total=res["total"])
        # expire stale open tenders
        expired = 0
        for t in self.db.scalars(select(Tender).where(Tender.status == "open", Tender.deadline < now_ist())):
            t.status = "expired"
            t.change_log = (t.change_log or []) + [{"at": utcnow().isoformat(), "field": "status", "old": "open", "new": "expired"}]
            expired += 1
        self.db.commit()
        ok = len(failed_kw) < len(keywords)
        src.status = "ok" if not failed_kw else ("degraded" if ok else "down")
        if ok:
            src.last_success_at = utcnow()
        src.last_error = f"{len(failed_kw)} keyword searches failed: {failed_kw[:5]}" if failed_kw else None
        src.last_sync_stats = {"bids_seen": seen, "new": new, "updated": updated, "unchanged": unchanged,
                               "expired": expired, "requests": self.gem.stats.requests, "keywords": len(keywords),
                               "failed_keywords": failed_kw, "at": utcnow().isoformat()}
        self.db.commit()
        self.step_end("discover", f"GeM sync: {seen} bids read across {len(keywords)} searches — {new} new, "
                                  f"{updated} updated, {unchanged} unchanged, {expired} newly expired.",
                      new=new, updated=updated, unchanged=unchanged, expired=expired, seen=seen)

    def _source_down(self, src: Source, err: str) -> None:
        src.status = "down"
        src.last_error = err[:500]
        self.db.commit()
        self.event("discover", f"Source '{src.name}' failed: {err[:300]}", "error")

    def _upsert(self, rec: dict, kw: str) -> str:
        t = self.db.scalar(select(Tender).where(Tender.source == "gem", Tender.bid_no == rec["bid_no"]))
        if t is None:
            t = self.db.scalar(select(Tender).where(Tender.source_url == rec["source_url"]))
        h = content_hash(rec)
        now = utcnow()
        if t is None:
            t = Tender(source="gem", data_origin="live_scrape", bid_no=rec["bid_no"], external_id=rec["external_id"],
                       title=rec["title"], items=rec["items"], organization=rec["organization"], ministry=rec["ministry"],
                       department=rec["department"], category=rec["category"], bid_type=rec["bid_type"],
                       quantity=rec["quantity"], published_at=rec["published_at"], deadline=rec["deadline"],
                       status=rec["status"], source_url=rec["source_url"], document_urls=rec["document_urls"],
                       search_keywords=[kw], raw=rec["raw"], content_hash=h, discovered_at=now, last_verified_at=now,
                       change_log=[{"at": now.isoformat(), "field": "created", "old": None, "new": "discovered on GeM"}])
            self.db.add(t)
            return "new"
        t.last_verified_at = now
        if kw not in (t.search_keywords or []):
            t.search_keywords = (t.search_keywords or []) + [kw]
        if t.content_hash == h:
            return "unchanged"
        changes = []
        for field in ("title", "items", "quantity", "deadline", "status", "bid_type"):
            old, newv = getattr(t, field), rec[field]
            if str(old) != str(newv):
                changes.append({"at": now.isoformat(), "field": field, "old": str(old), "new": str(newv)})
                setattr(t, field, newv)
        t.raw, t.content_hash = rec["raw"], h
        t.change_log = (t.change_log or []) + changes
        if any(c["field"] == "deadline" for c in changes):
            self.event("discover", f"Deadline changed for {t.bid_no}: {changes[-1]['old']} → {t.deadline}", "decision",
                       tender_id=t.id)
        return "updated" if changes else "unchanged"

    # ── step 2: filter ───────────────────────────────────────────────────────
    def filter(self) -> None:
        self.step_start("filter")
        tenders = self.db.scalars(select(Tender).where(Tender.status == "open")).all()
        llm_on = self.use_llm and llm.is_available()        # primary or fallback, for new work
        upgrade_on = self.use_llm and llm.is_enabled()      # only the primary re-checks other models' verdicts
        todo, refresh = [], set()
        for t in tenders:
            if (t.relevance_input_hash != rel_svc.input_hash(t) or not t.relevance_method
                    or (llm_on and t.relevance_method.startswith("rules") and t.stage1_pass)):
                todo.append(t)
            elif upgrade_on and t.stage1_pass and not llm.is_current(t.relevance_method, "relevance"):
                todo.append(t)          # verdict came from a different model: re-check with the current one
                refresh.add(t.id)
        # Stage 1 first for all, then Stage 2: new/changed tenders before model refreshes, strongest first
        scored = []
        for t in todo:
            s1 = rel_svc.stage1(t.title, t.items, t.organization, t.ministry, t.department, t.category)
            scored.append((s1["score"], t))
        scored.sort(key=lambda x: (x[1].id in refresh, -x[0]))
        s1_pass = relevant = llm_used = deferred = 0
        n_llm_candidates = sum(1 for sc, _ in scored if sc >= rel_svc.STAGE1_THRESHOLD)
        new_n = len(todo) - len(refresh)
        self.event("filter", f"{new_n} new/changed tenders to classify; ~{n_llm_candidates} pass the keyword "
                             f"pre-filter and go to LLM Stage 2 (strongest first)."
                             + (f" Includes {len(refresh)} tenders classified by an earlier model, re-checked with "
                                f"{config.LLM_PROVIDER}/{config.llm_model('relevance')} after new work." if refresh else ""),
                   "decision")
        for i, (_, t) in enumerate(scored, 1):
            if i % 20 == 0:
                self.event("filter", f"Progress: {i}/{len(scored)} classified — {relevant} relevant so far "
                                     f"({llm_used} by LLM).")
            if t.id in refresh and (llm_used >= config.FILTER_LLM_MAX_PER_RUN or not llm.is_enabled()):
                deferred += 1           # keep the earlier model's verdict rather than downgrade it to rules
                continue
            try:
                # per-step LLM cap keeps budget for documents, matching and briefs
                res = rel_svc.classify(t, use_llm=self.use_llm and llm_used < config.FILTER_LLM_MAX_PER_RUN)
                s1_pass += res["stage1"]
                relevant += res["relevant"]
                llm_used += res["method"].startswith("llm")
                self.db.commit()
            except Exception as e:  # noqa: BLE001
                self.db.rollback()
                self.event("filter", f"Classification failed for {t.bid_no}: {e}", "error")
        total_rel = self.db.scalar(select(func.count()).select_from(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open"))
        classified = len(todo) - deferred
        self.step_end("filter", f"Classified {classified} tenders ({len(refresh) - deferred} of them re-checks with the current "
                                f"model): {s1_pass} passed keyword Stage 1, {relevant} confirmed relevant ({llm_used} by LLM "
                                f"Stage 2). {len(tenders) - len(todo)} unchanged tenders skipped"
                                + (f"; {deferred} model re-checks deferred to the next run ("
                                   + ("per-run LLM budget reached" if llm.is_enabled() else
                                      f"{config.LLM_PROVIDER} paused: {(llm.provider_status()['last_error'] or '')[:50]}")
                                   + ")" if deferred else "")
                                + f". {total_rel} open relevant tenders in total.",
                      classified=classified, stage1_pass=s1_pass, relevant=relevant, llm_classified=llm_used,
                      refreshed=len(refresh) - deferred, deferred=deferred,
                      skipped_unchanged=len(tenders) - len(todo), total_relevant=total_rel)

    # ── step 3: documents ────────────────────────────────────────────────────
    def documents(self) -> None:
        self.step_start("documents")
        max_docs = int(self.opts.get("max_docs") or config.GEM_MAX_DOCS_PER_RUN)
        cands = self.db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open")
                                .order_by(Tender.relevance_score.desc(), Tender.deadline.asc())).all()
        need, upgrade = [], []
        for t in cands:
            if t.analyses:
                # unchanged documents are not re-read, unless the model was unavailable (or a different
                # model read them) and it is available now — new documents always come first
                if self.use_llm and any(_doc_upgradable(a) for a in t.analyses):
                    upgrade.append(t)
                continue
            if not t.document_urls:
                self.event("documents", f"{t.bid_no}: no public document URL — analysis skipped.", "decision")
                continue
            need.append(t)
        self.event("documents", f"{len(need)} relevant tenders lack document analysis; processing up to {max_docs} "
                                f"(highest relevance first).", "decision")
        analysed = failed = 0
        if need and self.gem is None and self.gem_down:
            self.event("documents", f"GeM was unavailable earlier in this run ({self.gem_down}); {min(len(need), max_docs)} "
                                    f"new document downloads deferred to the next run.", "warn")
            need = []
        for t in need[:max_docs]:
            if t.source != "gem":
                continue
            if self.gem is None:
                try:
                    self.gem = GeMConnector()
                    self.gem.open()
                except Exception as e:  # noqa: BLE001
                    self.gem, self.gem_down = None, str(e)[:120]     # later steps must not reuse a broken session
                    self.event("documents", f"Cannot open GeM session for downloads: {e}", "error")
                    break
            try:
                self._analyse_tender_doc(t, t.document_urls[0])
                analysed += 1
            except Exception as e:  # noqa: BLE001
                failed += 1
                self.db.rollback()
                self.event("documents", f"{t.bid_no}: document analysis failed — {str(e)[:200]}", "error", tender_id=t.id)
        reanalysed = 0
        room = max(0, max_docs - analysed - failed)
        if upgrade and room:
            self.event("documents", f"{len(upgrade)} analysed tenders were read without the current model; "
                                    f"re-reading up to {room} with it.", "decision")
        for t in upgrade[:room]:
            if not llm.is_available():
                self.event("documents", "LLM unavailable again; remaining re-reads deferred to a later run.", "warn")
                break
            try:
                reanalysed += self._reanalyse(t)
            except Exception as e:  # noqa: BLE001
                failed += 1
                self.db.rollback()
                self.event("documents", f"{t.bid_no}: re-analysis failed — {str(e)[:200]}", "error", tender_id=t.id)
        total = self.db.scalar(select(func.count()).select_from(DocumentAnalysis))
        self.step_end("documents", f"Analysed {analysed} bid documents, re-read {reanalysed} with the current model "
                                   f"({failed} failed). {total} analyses on record.",
                      analysed=analysed, reanalysed=reanalysed, failed=failed,
                      pending=max(0, len(need) - max_docs), upgrade_pending=max(0, len(upgrade) - room),
                      total_analyses=total)

    def _reanalyse(self, t: Tender) -> int:
        """Re-read stored PDFs whose analysis lacked the model. The row is updated in place, so the
        merge order (primary bid first, then RA parent) is unchanged. Returns documents re-read."""
        n = 0
        for a in sorted(t.analyses, key=lambda a: a.created_at):
            if not _doc_upgradable(a):
                continue
            doc = self.db.get(TenderDocument, a.document_id) if a.document_id else None
            if doc is None or not doc.local_path or not Path(doc.local_path).exists():
                continue
            result = doc_svc.analyse_document(doc.local_path, doc.filename, t.title, use_llm=True)
            if "LLM unavailable" in result["method"]:
                self.event("documents", f"{t.bid_no}: {doc.filename} kept as is ({result['method']}).", "warn", tender_id=t.id)
                continue
            old = a.method
            a.method, a.data, a.validation = result["method"], result["data"], result["validation"]
            self.db.commit()
            v = result["validation"]
            self.event("documents", f"{t.bid_no}: re-read {doc.filename} ({old} → {result['method']}); "
                                    f"{v['llm_claims'].get('verified', 0)}/{v['llm_claims'].get('claims', 0)} LLM claims verified.",
                       tender_id=t.id)
            n += 1
        return n

    def _analyse_tender_doc(self, t: Tender, url: str, depth: int = 0) -> None:
        dl = self.gem.download_bid_document(url)
        doc = self.db.scalar(select(TenderDocument).where(TenderDocument.tender_id == t.id, TenderDocument.url == url))
        if doc is None:
            doc = TenderDocument(tender_id=t.id, url=url)
            self.db.add(doc)
        doc.filename, doc.local_path, doc.sha256 = dl["filename"], dl["path"], dl["sha256"]
        doc.status, doc.downloaded_at = "downloaded", utcnow()
        self.db.commit()
        result = doc_svc.analyse_document(dl["path"], dl["filename"], t.title, use_llm=self.use_llm)
        v = result["validation"]
        doc.pages, doc.text_chars, doc.extraction_method, doc.status = v["pages"], v["chars"], v["extraction_method"], "extracted"
        self.db.add(DocumentAnalysis(tender_id=t.id, document_id=doc.id, doc_sha256=dl["sha256"], method=result["method"],
                                     data=result["data"], validation=v))
        data = result["data"]
        # enrich tender from verified document fields
        ev = data.get("estimated_value_inr", {})
        if ev.get("status") == "extracted" and isinstance(ev.get("value"), (int, float)) and ev["value"] > 0:
            t.estimated_value = float(ev["value"])
            t.estimated_value_source = f"{dl['filename']} p.{ev['source']['page']}"
        locs = data.get("delivery_locations", {})
        if locs.get("status") == "extracted":
            t.location = ", ".join(locs["value"])[:300]
        org = data.get("organisation", {})
        if org.get("value") and org["value"] not in (t.organization or ""):
            t.organization = org["value"]
        # deadline cross-check: listing is authoritative (auto-extensions), document shows the original
        doc_end = ((data.get("important_dates") or {}).get("value") or {})
        doc_end_v = doc_end.get("Bid end (as per document)", {}).get("value") if isinstance(doc_end, dict) else None
        if doc_end_v and t.deadline:
            d = parse_dmy(doc_end_v)
            if d and abs((d - t.deadline).total_seconds()) > 60:
                note = f"Bid end in document {d:%d-%m-%Y %H:%M} differs from current GeM listing {t.deadline:%d-%m-%Y %H:%M} (extension or corrigendum)."
                t.change_log = (t.change_log or []) + [{"at": utcnow().isoformat(), "field": "deadline_extension", "old": str(d), "new": str(t.deadline)}]
                self.event("documents", f"{t.bid_no}: {note}", "decision", tender_id=t.id)
        self.db.commit()
        self.event("documents", f"{t.bid_no}: analysed {dl['filename']} ({v['pages']} pages, {result['method']}); "
                                f"{v['llm_claims'].get('verified', 0)}/{v['llm_claims'].get('claims', 0)} LLM claims verified; "
                                f"missing critical fields: {', '.join(v['critical_fields_missing']) or 'none'}.",
                   tender_id=t.id, cached=dl["cached"])
        # RA documents defer specs/terms to the parent bid: fetch it (one level deep)
        parent = (data.get("parent_bid") or {}).get("value")
        if parent and depth == 0:
            parent_url = next((l["uri"] for l in v.get("links", []) if "/showbidDocument/" in l["uri"]), None)
            if parent_url:
                self.event("documents", f"{t.bid_no}: RA document refers to parent bid {parent}; fetching parent document.",
                           "decision", tender_id=t.id)
                if parent_url not in t.document_urls:
                    t.document_urls = t.document_urls + [parent_url]
                self.db.commit()
                self._analyse_tender_doc(t, parent_url, depth=1)

    # ── step 4: match ────────────────────────────────────────────────────────
    def match(self) -> None:
        self.step_start("match")
        weights = (self.db.get(Setting, "match_weights") or Setting(value={})).value or match_svc.DEFAULT_WEIGHTS
        clients = self.db.scalars(select(Client)).all()
        tenders = self.db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open")).all()
        evaluated = skipped = qualified = ineligible = llm_pairs = 0
        for t in tenders:
            analysis = latest_analysis(t)
            for c in clients:
                try:
                    m = self.db.scalar(select(Match).where(Match.tender_id == t.id, Match.client_id == c.id))
                    h = match_svc.input_hash(t, c, analysis, weights)
                    under_cap = llm_pairs < config.MATCH_LLM_MAX_PER_RUN
                    stale_model = m is not None and self.use_llm and llm.can_upgrade(m.method, "capability")
                    if m and m.input_hash == h and not (stale_model and under_cap):
                        skipped += 1
                        continue
                    # cheap pre-check: skip the LLM for obviously unrelated pairs
                    cap_rule, _ = match_svc.capability_rules(t, c, analysis)
                    want_llm = self.use_llm and cap_rule > 0
                    # over budget: still reuse cached judgements for identical prompts, but make no new calls
                    with llm.cache_only(not under_cap):
                        res = match_svc.evaluate(t, c, analysis, weights, use_llm=want_llm)
                    llm_pairs += "llm" in res["method"] and "cached" not in res["method"]
                    if m is None:
                        m = Match(tender_id=t.id, client_id=c.id)
                        self.db.add(m)
                    for k, v in res.items():
                        setattr(m, k, v)
                    m.input_hash = h
                    self.db.commit()
                    evaluated += 1
                    qualified += res["qualified"]
                    ineligible += res["eligibility_status"] == "ineligible"
                    if res["eligibility_status"] == "ineligible" and res["fit_score"] >= match_svc.QUALIFY_THRESHOLD:
                        self.event("match", f"{c.name} × {t.bid_no}: fit {res['fit_score']} but excluded — "
                                            f"{res['recommended_action']}", "decision", tender_id=t.id, client_id=c.id)
                except Exception as e:  # noqa: BLE001
                    self.db.rollback()
                    self.event("match", f"Matching {c.name} × {t.bid_no} failed: {e}", "error")
        self.step_end("match", f"Evaluated {evaluated} tender–client pairs ({skipped} unchanged pairs skipped): "
                               f"{qualified} qualified opportunities, {ineligible} blocked by a confirmed eligibility failure.",
                      evaluated=evaluated, skipped=skipped, qualified=qualified, ineligible=ineligible)

    # ── step 5: briefs ───────────────────────────────────────────────────────
    def brief(self) -> None:
        self.step_start("brief")
        limit = int(self.opts.get("max_briefs", 15))
        ms = [m for m in self.db.scalars(select(Match).where(Match.qualified.is_(True)).order_by(Match.fit_score.desc()))
              if outreach_block(m) is None]        # closed bids and confirmed-ineligible matches get no new brief
        made = 0
        for m in ms:
            if made >= limit:
                break
            if (m.brief and m.brief.input_hash == m.input_hash
                    and not (self.use_llm and llm.can_upgrade(m.brief.method, "brief"))):
                continue
            try:
                analysis = latest_analysis(m.tender)
                sections, md, method = brief_svc.generate_brief(m.tender, m.client, m, analysis, use_llm=self.use_llm)
                if m.brief:
                    m.brief.sections, m.brief.markdown, m.brief.method, m.brief.input_hash = sections, md, method, m.input_hash
                    m.brief.created_at = utcnow()
                else:
                    self.db.add(Brief(match_id=m.id, sections=sections, markdown=md, method=method, input_hash=m.input_hash))
                self.db.commit()
                made += 1
            except Exception as e:  # noqa: BLE001
                self.db.rollback()
                self.event("brief", f"Brief for match {m.id} failed: {e}", "error")
        self.step_end("brief", f"Generated {made} opportunity briefs for qualified matches.", generated=made)

    # ── step 6: outreach ─────────────────────────────────────────────────────
    def outreach(self) -> None:
        self.step_start("outreach")
        withdrawn = withdraw_stale_drafts(self.db)
        if withdrawn:
            self.event("outreach", f"Withdrew {withdrawn} pending drafts whose bid has closed or whose match is no longer "
                                   f"qualified/eligible (reason noted on each; a reviewer can reopen them).", "decision")
        ms = [m for m in self.db.scalars(select(Match).where(Match.qualified.is_(True)).order_by(Match.fit_score.desc()))
              if outreach_block(m) is None]
        made = 0
        for m in ms:
            if not m.brief:
                continue
            have = {d.channel: d for d in m.drafts}
            for ch in ("email", "whatsapp", "followup"):
                old = have.get(ch)
                # Human decisions are final: approved/rejected/edited drafts are never regenerated.
                # A pending, unedited draft written by an earlier model is refreshed with the current one.
                if old is not None and not (old.status == "pending" and not old.edited and self.use_llm
                                            and llm.can_upgrade(old.method, f"draft_{ch}")):
                    continue
                try:
                    d, method = brief_svc.generate_draft(ch, m.tender, m.client, m, latest_analysis(m.tender), use_llm=self.use_llm)
                    if old is not None:
                        old.subject, old.body, old.method, old.version = d.subject, d.body, method, (old.version or 1) + 1
                    else:
                        self.db.add(OutreachDraft(match_id=m.id, channel=ch, subject=d.subject, body=d.body, method=method,
                                                  status="pending"))
                    self.db.commit()
                    made += 1
                except Exception as e:  # noqa: BLE001
                    self.db.rollback()
                    self.event("outreach", f"Draft {ch} for match {m.id} failed: {e}", "error")
        pending = self.db.scalar(select(func.count()).select_from(OutreachDraft).where(OutreachDraft.status == "pending"))
        self.step_end("outreach", f"Prepared {made} outreach drafts. {pending} drafts awaiting human approval — "
                                  f"nothing is sent externally.", drafted=made, pending_approval=pending)

    # ── step 7: track ────────────────────────────────────────────────────────
    def track(self) -> None:
        self.step_start("track")
        soon = now_ist() + timedelta(days=3)
        urgent = self.db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open",
                                                      Tender.deadline <= soon)).all()
        corr_checked = corr_found = 0
        if self.gem is not None and not self.opts.get("skip_corrigenda"):
            top = self.db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open",
                                                       Tender.source == "gem").order_by(Tender.relevance_score.desc())).all()[:10]
            for t in top:
                try:
                    c = self.gem.get_corrigendum(t.external_id)
                    corr_checked += 1
                    if c["has_corrigendum"]:
                        corr_found += 1
                        texts = [x["text"] for x in c["corrigenda"]]
                        if texts and texts != [x.get("text") for x in (t.corrigenda or [])]:
                            t.corrigenda = c["corrigenda"]
                            t.change_log = (t.change_log or []) + [{"at": utcnow().isoformat(), "field": "corrigendum",
                                                                    "old": None, "new": "corrigendum published"}]
                            self.event("track", f"{t.bid_no}: corrigendum published on GeM.", "decision", tender_id=t.id)
                    self.db.commit()
                except Exception as e:  # noqa: BLE001
                    self.event("track", f"Corrigendum check failed for {t.bid_no}: {str(e)[:150]}", "warn")
        pending = self.db.scalar(select(func.count()).select_from(OutreachDraft).where(OutreachDraft.status == "pending"))
        self.step_end("track", f"{len(urgent)} relevant bids close within 3 days. Checked {corr_checked} bids for corrigenda "
                               f"({corr_found} with corrigenda). Paused: {pending} drafts await human approval.",
                      urgent=len(urgent), corrigenda_checked=corr_checked, corrigenda_found=corr_found, pending_approval=pending)

    # ── main ─────────────────────────────────────────────────────────────────
    def execute(self) -> None:
        _keep_awake(True)
        try:
            self._execute()
        finally:
            _keep_awake(False)

    def _execute(self) -> None:
        llm.reset_run_budget()
        self.event("discover", f"Agent run #{self.run_id} started ({self.run.trigger}). LLM: "
                               f"{config.LLM_PROVIDER}/{config.llm_model() or '-'} "
                               f"({'enabled' if self.use_llm and llm.is_enabled() else 'unavailable' if self.use_llm else 'disabled — rules only'})"
                               + (f"; fallback {fb[0]}/{fb[1]} used only while it is unavailable" if (fb := config.fallback()) else "")
                               + ".")
        try:
            for step in STEPS:
                try:
                    getattr(self, step)()
                except Exception as e:  # noqa: BLE001 - a failed step is recorded; later steps still run on stored data
                    self.db.rollback()
                    log.exception("step %s failed", step)
                    self.step_end(step, f"Step failed: {str(e)[:300]}", status="failed")
                    self.event(step, traceback.format_exc()[-1500:], "error")
            self.run.status = "completed" if not self.errors else "completed_with_errors"
        except Exception as e:  # noqa: BLE001
            self.run.status, self.run.error = "failed", str(e)[:1000]
        finally:
            if self.gem:
                self.gem.close()
            self.run.finished_at = utcnow()
            self.run.current_step = "done"
            self.run.stats = {**self.stats, "llm": llm.provider_status()}
            self.db.commit()
            self.event("track", f"Run finished: {self.run.status}.")
            self.db.close()


def _keep_awake(on: bool) -> None:
    """Ask Windows not to idle-sleep while a run is in progress (a sleeping laptop freezes the run
    mid-step). Per-thread and released when the run ends; a closed lid still sleeps. No-op elsewhere."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception:  # noqa: BLE001
        pass


def outreach_block(m: Match) -> str | None:
    """Why outreach for this match must not go ahead now, or None if it may."""
    t = m.tender
    if t.status != "open" or (t.deadline is not None and t.deadline < now_ist()):
        return "the bid has closed"
    if m.eligibility_status == "ineligible":
        return "a confirmed eligibility failure"
    return None


def withdraw_stale_drafts(db) -> int:
    """Pending drafts leave the approval queue when their bid closes or their match stops being a
    qualified, eligible recommendation. Human decisions (approved/rejected) are never changed."""
    n = 0
    for d in db.scalars(select(OutreachDraft).where(OutreachDraft.status == "pending")):
        reason = outreach_block(d.match) or (None if d.match.qualified else "the match is no longer qualified")
        if reason:
            d.status, d.decided_at = "withdrawn", utcnow()
            d.reviewer_note = f"Withdrawn by the agent: {reason}."
            n += 1
    db.commit()
    return n


def _doc_upgradable(a: DocumentAnalysis) -> bool:
    """Plain "rules" (LLM switched off, or a scanned PDF) is final; only analyses made while the
    model was unavailable, or by a different model, are re-read."""
    lab = a.method or ""
    if "LLM unavailable" in lab:
        return llm.is_available()
    return lab.startswith("rules+") and llm.can_upgrade(lab.split("+", 1)[1], "doc_analysis")


def latest_analysis(t: Tender) -> dict:
    """Merge analyses (primary bid doc wins for structured fields; claims are combined)."""
    if not t.analyses:
        return {}
    merged: dict = {}
    for a in sorted(t.analyses, key=lambda a: a.created_at):
        for k, v in (a.data or {}).items():
            cur = merged.get(k)
            if cur is None or (cur.get("status") != "extracted" and v.get("status") == "extracted"):
                merged[k] = v
            elif isinstance(cur.get("value"), list) and isinstance(v.get("value"), list) and k.endswith(("requirements", "specifications", "certifications", "conditions", "instructions")):
                merged[k] = {**cur, "value": cur["value"] + [x for x in v["value"] if x not in cur["value"]]}
    return merged


def start_run(trigger: str = "manual", options: dict | None = None, background: bool = True) -> int:
    global _current_run_id
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError(f"Agent run #{_current_run_id} is already in progress")
    db = SessionLocal()
    run = AgentRun(trigger=trigger, status="running", options=options or {},
                   steps={s: {"status": "pending", "label": STEP_LABELS[s]} for s in STEPS})
    db.add(run)
    db.commit()
    run_id = run.id
    db.close()
    _current_run_id = run_id

    def _go():
        global _current_run_id
        try:
            Run(run_id).execute()
        finally:
            _current_run_id = None
            _run_lock.release()

    if background:
        threading.Thread(target=_go, name=f"agent-run-{run_id}", daemon=True).start()
    else:
        _go()
    return run_id


def options_hash(o: dict) -> str:
    return hashlib.sha256(repr(sorted(o.items())).encode()).hexdigest()[:12]
