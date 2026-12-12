"""ANS Tender Intelligence — FastAPI application."""
from __future__ import annotations

import logging
from collections import Counter
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import config, llm
from . import serializers as S
from .agent import orchestrator
from .connectors import importer
from .db import SessionLocal, get_db, init_db
from .models import (AgentEvent, AgentRun, Brief, Client, Digest, DocumentAnalysis, Match, OutreachDraft, Setting,
                     Source, Tender, TenderDocument, utcnow)
from .scheduler import reschedule, scheduler_status, start_scheduler, stop_scheduler
from .seed import seed
from .services import briefs as brief_svc
from .services import digest as digest_svc
from .services import documents as doc_svc
from .services import matching as match_svc
from .services import relevance as rel_svc
from .timeutil import now_ist

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ans")

def _startup() -> None:
    init_db()
    with SessionLocal() as db:
        seed(db)
        # a run interrupted by a server restart must not look like it is still running
        for r in db.scalars(select(AgentRun).where(AgentRun.status == "running")):
            r.status, r.error, r.finished_at = "failed", "Interrupted by server restart", utcnow()
        # ...and neither must its steps (also repairs runs interrupted before this check existed)
        for r in db.scalars(select(AgentRun).where(AgentRun.status != "running")):
            steps = r.steps or {}
            if any(v.get("status") in ("running", "pending") for v in steps.values()):
                r.steps = {k: ({**v, "status": "interrupted", "summary": v.get("summary") or "Interrupted by server restart."}
                               if v.get("status") in ("running", "pending") else v) for k, v in steps.items()}
        # older single-block AI emails awaiting review get paragraphs (whitespace only; edited drafts untouched)
        for d in db.scalars(select(OutreachDraft).where(OutreachDraft.status == "pending", OutreachDraft.edited.is_(False),
                                                        OutreachDraft.channel.in_(["email", "followup"]))):
            tidy = brief_svc.tidy_email(d.body)
            if tidy != d.body:
                d.body = tidy
        # keep the subsector taxonomy canonical (older classifications may use free text)
        for t in db.scalars(select(Tender).where(Tender.subsector != "", Tender.subsector.not_in(rel_svc.SUBSECTORS))):
            t.subsector = rel_svc.canonical_subsector(t.subsector)
        db.commit()
    if config.SCHEDULER_ENABLED:
        start_scheduler()


@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield
    stop_scheduler()


app = FastAPI(title="ANS Tender Intelligence API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


# ── health / settings ───────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"ok": True, "time_ist": now_ist().isoformat(), "llm": llm.provider_status()}


@app.get("/api/settings")
def get_settings(db: Session = Depends(get_db)):
    def val(k):
        s = db.get(Setting, k)
        return s.value if s else {}
    return {"match_weights": val("match_weights") or match_svc.DEFAULT_WEIGHTS, "schedule": val("schedule"),
            "search_keywords": val("search_keywords"),
            "llm": {**llm.provider_status(), "ping": llm.ping()},  # provider/model only — never keys
            "scheduler": scheduler_status(), "qualify_threshold": match_svc.QUALIFY_THRESHOLD}


class SettingsIn(BaseModel):
    match_weights: dict[str, float] | None = None
    schedule: dict | None = None
    search_keywords: dict | None = None


@app.put("/api/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db)):
    if body.match_weights is not None:
        w = {k: float(body.match_weights.get(k, 0)) for k in match_svc.DEFAULT_WEIGHTS}
        if any(v < 0 for v in w.values()) or sum(w.values()) <= 0:
            raise HTTPException(400, "Weights must be non-negative and sum to more than zero")
        db.merge(Setting(key="match_weights", value=w))
    if body.schedule is not None:
        h, m = int(body.schedule.get("digest_hour", 8)), int(body.schedule.get("digest_minute", 0))
        if not (0 <= h < 24 and 0 <= m < 60):
            raise HTTPException(400, "Invalid digest time")
        db.merge(Setting(key="schedule", value={"digest_hour": h, "digest_minute": m, "timezone": "Asia/Kolkata",
                                                "auto_run_agent": bool(body.schedule.get("auto_run_agent", False))}))
    if body.search_keywords is not None:
        kws = [k.strip() for k in body.search_keywords.get("keywords", []) if str(k).strip()][:60]
        if not kws:
            raise HTTPException(400, "At least one search keyword is required")
        db.merge(Setting(key="search_keywords", value={"keywords": kws, "pages_per_keyword": max(1, min(10, int(
            body.search_keywords.get("pages_per_keyword", 2))))}))
    db.commit()
    reschedule()
    return get_settings(db)


# ── overview ────────────────────────────────────────────────────────────────

@app.get("/api/overview")
def overview(db: Session = Depends(get_db)):
    now = now_ist()
    total = db.scalar(select(func.count()).select_from(Tender))
    open_ = db.scalar(select(func.count()).select_from(Tender).where(Tender.status == "open"))
    relevant = db.scalar(select(func.count()).select_from(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open"))
    high_fit = db.scalar(select(func.count()).select_from(Match).join(Tender).where(Match.qualified.is_(True), Tender.status == "open"))
    upcoming = db.scalar(select(func.count()).select_from(Tender).where(
        Tender.is_relevant.is_(True), Tender.status == "open", Tender.deadline <= now + timedelta(days=7)))
    pending = db.scalar(select(func.count()).select_from(OutreachDraft).where(OutreachDraft.status == "pending"))
    analysed = db.scalar(select(func.count(func.distinct(DocumentAnalysis.tender_id))))
    live = db.scalar(select(func.count()).select_from(Tender).where(Tender.data_origin == "live_scrape"))
    sectors = Counter(t.subsector or t.sector or "Other" for t in db.scalars(
        select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open")))
    recent = db.scalars(select(Match).join(Tender).where(Match.qualified.is_(True), Tender.status == "open")
                        .order_by(Match.fit_score.desc())).all()[:8]
    events = db.scalars(select(AgentEvent).order_by(AgentEvent.id.desc()).limit(14)).all()
    last_run = db.scalar(select(AgentRun).order_by(AgentRun.id.desc()))
    gem = db.scalar(select(Source).where(Source.key == "gem"))
    open_matches = db.scalars(select(Match).join(Tender).where(Tender.status == "open", Tender.is_relevant.is_(True))).all()
    elig = Counter(m.eligibility_status for m in open_matches)

    # ── "today" figures, all derived from stored records ──
    day_ago = utcnow() - timedelta(hours=24)
    rel_open = db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open")).all()
    new_24h = sum(1 for t in rel_open if t.discovered_at and t.discovered_at >= day_ago)
    docs_24h = db.scalar(select(func.count(func.distinct(DocumentAnalysis.tender_id))).where(DocumentAnalysis.created_at >= day_ago))
    deadline_changes = sum(1 for t in rel_open for c in (t.change_log or [])
                           if c.get("field") == "deadline" and c.get("at", "") >= day_ago.isoformat())
    tasks = {
        "review_new": new_24h,
        "closing_today": sum(1 for t in rel_open if t.deadline and t.deadline.date() == now.date()),
        "closing_3d": sum(1 for t in rel_open if t.deadline and t.deadline <= now + timedelta(days=3)),
        "pending_approvals": pending,
        "awaiting_analysis": sum(1 for t in rel_open if not t.analyses and t.document_urls),
        "deadline_changes": deadline_changes,
        "corrigenda": sum(1 for t in rel_open if t.corrigenda),
    }
    # relevant tenders discovered per IST day, last 14 days
    ist = timedelta(hours=5, minutes=30)
    days = [(now - timedelta(days=i)).date() for i in range(13, -1, -1)]
    per_day = Counter((t.discovered_at + ist).date() for t in db.scalars(select(Tender).where(
        Tender.is_relevant.is_(True), Tender.discovered_at >= utcnow() - timedelta(days=14))))
    trend = [{"day": d.isoformat(), "value": per_day.get(d, 0)} for d in days]
    bands = Counter("strong" if m.fit_score >= 75 else "moderate" if m.fit_score >= match_svc.QUALIFY_THRESHOLD else "weak"
                    for m in open_matches)
    latest = sorted(rel_open, key=lambda t: t.discovered_at or utcnow(), reverse=True)[:6]
    recent_docs = []
    for a in db.scalars(select(DocumentAnalysis).order_by(DocumentAnalysis.created_at.desc()).limit(6)):
        doc = db.get(TenderDocument, a.document_id) if a.document_id else None
        v = a.validation or {}
        recent_docs.append({"tender_id": a.tender_id, "bid_no": a.tender.bid_no, "title": a.tender.title,
                            "filename": doc.filename if doc else "", "pages": v.get("pages"),
                            "claims": (v.get("llm_claims") or {}).get("claims", 0),
                            "verified": (v.get("llm_claims") or {}).get("verified", 0),
                            "analysed_at": S.utc_iso(a.created_at)})
    return {
        "today": tasks,
        "deltas": {"relevant_24h": new_24h, "documents_24h": docs_24h},
        "trend": trend,
        "fit_bands": [{"key": k, "value": bands.get(k, 0)} for k in ("strong", "moderate", "weak")],
        "recent_tenders": [S.tender_summary(t) for t in latest],
        "recent_documents": recent_docs,
        "kpis": {"total_tenders": total, "open_tenders": open_, "relevant_tenders": relevant, "high_fit": high_fit,
                 "upcoming_deadlines": upcoming, "pending_approvals": pending, "documents_analysed": analysed,
                 "live_records": live, "manual_records": total - live},
        "sector_distribution": [{"name": k, "value": v} for k, v in sectors.most_common(10)],
        "eligibility_distribution": [{"name": match_svc.STATUS_LABEL[k], "key": k, "value": v} for k, v in elig.items()],
        "recent_opportunities": [S.match_summary(m) for m in recent],
        "recent_activity": [S.event(e) for e in events],
        "last_run": S.run(last_run) if last_run else None,
        "gem": S.source(gem) if gem else None,
        "agent_running": orchestrator.current_run_id(),
    }


# ── tenders ─────────────────────────────────────────────────────────────────

@app.get("/api/tenders")
def list_tenders(q: str = "", organization: str = "", sector: str = "", relevance: str = "relevant",
                 status: str = "open", deadline_days: int | None = None, origin: str = "", analysed: str = "",
                 sort: str = "relevance", page: int = 1, page_size: int = Query(25, le=200), db: Session = Depends(get_db)):
    stmt = select(Tender)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Tender.title.ilike(like), Tender.bid_no.ilike(like), Tender.items.ilike(like),
                              Tender.organization.ilike(like), Tender.ministry.ilike(like)))
    if organization:
        stmt = stmt.where(or_(Tender.organization == organization, Tender.ministry == organization))
    if sector:
        stmt = stmt.where(or_(Tender.sector == sector, Tender.subsector == sector))
    if relevance == "relevant":
        stmt = stmt.where(Tender.is_relevant.is_(True))
    elif relevance == "not_relevant":
        stmt = stmt.where(or_(Tender.is_relevant.is_(False), Tender.is_relevant.is_(None)))
    if status and status != "all":
        stmt = stmt.where(Tender.status == status)
    if deadline_days is not None:
        stmt = stmt.where(Tender.deadline <= now_ist() + timedelta(days=deadline_days))
    if origin:
        stmt = stmt.where(Tender.data_origin == origin)
    if analysed == "yes":
        stmt = stmt.where(Tender.analyses.any())
    order = {"relevance": [Tender.relevance_score.desc().nullslast(), Tender.deadline.asc()],
             "deadline": [Tender.deadline.asc().nullslast()], "newest": [Tender.published_at.desc().nullslast()],
             "value": [Tender.estimated_value.desc().nullslast()]}.get(sort, [Tender.id.desc()])
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [S.tender_summary(t) for t in rows]}


@app.get("/api/tenders/filters")
def tender_filters(db: Session = Depends(get_db)):
    orgs = Counter(t.organization or t.ministry for t in db.scalars(select(Tender).where(Tender.is_relevant.is_(True))))
    sectors = sorted({s for (s,) in db.execute(select(Tender.sector).where(Tender.sector != "")) if s})
    subs = sorted({s for (s,) in db.execute(select(Tender.subsector).where(Tender.subsector != "")) if s})
    return {"organizations": [o for o, _ in orgs.most_common(40) if o], "sectors": sectors, "subsectors": subs}


def _tender(db, tid: int) -> Tender:
    t = db.get(Tender, tid)
    if not t:
        raise HTTPException(404, "Tender not found")
    return t


@app.get("/api/tenders/{tid}")
def get_tender(tid: int, db: Session = Depends(get_db)):
    t = _tender(db, tid)
    return S.tender_detail(t, orchestrator.latest_analysis(t))


@app.post("/api/tenders/{tid}/reclassify")
def reclassify(tid: int, db: Session = Depends(get_db)):
    t = _tender(db, tid)
    t.relevance_input_hash = ""
    res = rel_svc.classify(t, use_llm=True)
    db.commit()
    return {"result": res, "tender": S.tender_summary(t)}


@app.post("/api/tenders/{tid}/analyze")
def analyze_tender(tid: int, db: Session = Depends(get_db)):
    """On-demand document analysis for one tender (opens a GeM browser session)."""
    t = _tender(db, tid)
    if t.source != "gem" or not t.document_urls:
        raise HTTPException(400, "Only GeM tenders with a public document URL can be fetched; upload the PDF instead.")
    if orchestrator.current_run_id():
        raise HTTPException(409, "Agent run in progress; try again when it completes")
    from .connectors.gem import GeMConnector
    for a in list(t.analyses):
        db.delete(a)
    db.commit()
    with SessionLocal() as db2:
        run = AgentRun(trigger=f"analyze_tender:{tid}", status="running", options={"tender_id": tid}, steps={})
        db2.add(run)
        db2.commit()
        r = orchestrator.Run(run.id)
        try:
            with GeMConnector() as g:
                r.gem = g
                r._analyse_tender_doc(r.db.get(Tender, tid), t.document_urls[0])
            r.run.status = "completed"
        except Exception as e:  # noqa: BLE001
            r.run.status, r.run.error = "failed", str(e)[:500]
            r.event("documents", f"On-demand analysis failed: {e}", "error")
        finally:
            r.gem = None
            r.run.finished_at = utcnow()
            r.db.commit()
            status, err = r.run.status, r.run.error
            r.db.close()
    db.expire_all()
    if status != "completed":
        raise HTTPException(502, f"Document analysis failed: {err}")
    t = _tender(db, tid)
    return S.tender_detail(t, orchestrator.latest_analysis(t))


@app.get("/api/documents/{doc_id}/file")
def document_file(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(TenderDocument, doc_id)
    if not d or not d.local_path or not Path(d.local_path).exists():
        raise HTTPException(404, "Document not cached")
    p = Path(d.local_path).resolve()
    if config.DOCS_DIR.resolve() not in p.parents:
        raise HTTPException(403, "Invalid document path")
    # inline so the document workspace can display it; the filename still applies to downloads
    return FileResponse(p, media_type="application/pdf", filename=d.filename, content_disposition_type="inline")


class AskIn(BaseModel):
    question: str


@app.post("/api/documents/{doc_id}/ask")
def ask_document(doc_id: int, body: AskIn, db: Session = Depends(get_db)):
    """Answer a question from one cached bid document, with page citations verified against its text."""
    q = (body.question or "").strip()
    if not q or len(q) > 500:
        raise HTTPException(400, "Ask a question of 1–500 characters.")
    d = db.get(TenderDocument, doc_id)
    if not d or not d.local_path or not Path(d.local_path).exists():
        raise HTTPException(404, "Document not cached")
    p = Path(d.local_path).resolve()
    if config.DOCS_DIR.resolve() not in p.parents:
        raise HTTPException(403, "Invalid document path")
    pages = doc_svc.extract_pdf(p)["pages"]
    try:
        return doc_svc.answer_question(pages, d.filename, q)
    except llm.LLMUnavailable as e:
        raise HTTPException(503, f"AI model unavailable ({str(e)[:120]}). Answers are never produced without it.")


# ── clients ─────────────────────────────────────────────────────────────────

class ClientIn(BaseModel):
    name: str
    is_fictional: bool = True
    sector: str = ""
    description: str = ""
    products_services: list[str] = []
    manufacturing_capabilities: list[str] = []
    certifications: list[str] = []
    turnover_min_cr: float | None = None
    turnover_max_cr: float | None = None
    years_in_operation: int | None = None
    previous_projects: list[str] = []
    msme_status: str = ""
    startup_recognised: bool = False
    make_in_india_local_content_pct: float | None = None
    geographic_coverage: list[str] = []
    headquarters: str = ""
    preferred_contract_min_lakh: float | None = None
    preferred_contract_max_lakh: float | None = None
    technical_specializations: list[str] = []
    keywords: list[str] = []
    contact_name: str = ""
    contact_email: str = ""
    contact_phone: str = ""


@app.get("/api/clients")
def list_clients(db: Session = Depends(get_db)):
    return [S.client(c) for c in db.scalars(select(Client).order_by(Client.id))]


@app.get("/api/clients/{cid}")
def get_client(cid: int, db: Session = Depends(get_db)):
    c = db.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    out = S.client(c)
    out["matches"] = [S.match_summary(m) for m in sorted(c.matches, key=lambda m: -m.fit_score)]
    return out


@app.post("/api/clients", status_code=201)
def create_client(body: ClientIn, db: Session = Depends(get_db)):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    c = Client(**body.model_dump())
    db.add(c)
    db.commit()
    _rematch_client(db, c)
    return S.client(c)


@app.put("/api/clients/{cid}")
def update_client(cid: int, body: ClientIn, db: Session = Depends(get_db)):
    c = db.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    c.updated_at = utcnow()
    db.commit()
    _rematch_client(db, c)
    return S.client(c)


@app.delete("/api/clients/{cid}")
def delete_client(cid: int, db: Session = Depends(get_db)):
    c = db.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    db.delete(c)
    db.commit()
    return {"deleted": cid}


def _rematch_client(db: Session, c: Client, use_llm: bool = False) -> int:
    """Re-score a client against all open relevant tenders (rules + cached LLM judgements)."""
    weights = (db.get(Setting, "match_weights") or Setting(value={})).value or match_svc.DEFAULT_WEIGHTS
    n = 0
    for t in db.scalars(select(Tender).where(Tender.is_relevant.is_(True), Tender.status == "open")):
        analysis = orchestrator.latest_analysis(t)
        res = match_svc.evaluate(t, c, analysis, weights, use_llm=use_llm)
        m = db.scalar(select(Match).where(Match.tender_id == t.id, Match.client_id == c.id))
        if m is None:
            m = Match(tender_id=t.id, client_id=c.id)
            db.add(m)
        for k, v in res.items():
            setattr(m, k, v)
        m.input_hash = match_svc.input_hash(t, c, analysis, weights)
        n += 1
    db.commit()
    return n


@app.post("/api/clients/{cid}/rematch")
def rematch_client(cid: int, use_llm: bool = True, db: Session = Depends(get_db)):
    c = db.get(Client, cid)
    if not c:
        raise HTTPException(404, "Client not found")
    return {"evaluated": _rematch_client(db, c, use_llm=use_llm)}


@app.post("/api/matches/rescore")
def rescore_all(db: Session = Depends(get_db)):
    """Apply new weights to every client (deterministic; uses cached LLM capability judgements)."""
    total = sum(_rematch_client(db, c, use_llm=True) for c in db.scalars(select(Client)).all())
    return {"evaluated": total}


# ── matches / briefs ────────────────────────────────────────────────────────

@app.get("/api/matches")
def list_matches(client_id: int | None = None, tender_id: int | None = None, qualified: str = "",
                 eligibility: str = "", min_score: float = 0, include_closed: bool = False,
                 limit: int = Query(200, le=1000), db: Session = Depends(get_db)):
    stmt = select(Match).join(Tender)
    if not include_closed:
        stmt = stmt.where(Tender.status == "open")
    if client_id:
        stmt = stmt.where(Match.client_id == client_id)
    if tender_id:
        stmt = stmt.where(Match.tender_id == tender_id)
    if qualified == "yes":
        stmt = stmt.where(Match.qualified.is_(True))
    if eligibility:
        stmt = stmt.where(Match.eligibility_status == eligibility)
    if min_score:
        stmt = stmt.where(Match.fit_score >= min_score)
    rows = db.scalars(stmt.order_by(Match.fit_score.desc()).limit(limit)).all()
    return [S.match_summary(m) for m in rows]


def _match(db, mid: int) -> Match:
    m = db.get(Match, mid)
    if not m:
        raise HTTPException(404, "Match not found")
    return m


@app.get("/api/matches/{mid}")
def get_match(mid: int, db: Session = Depends(get_db)):
    return S.match_detail(_match(db, mid))


@app.post("/api/matches/{mid}/brief")
def regenerate_brief(mid: int, db: Session = Depends(get_db)):
    m = _match(db, mid)
    if m.eligibility_status == "ineligible":
        raise HTTPException(400, "Briefs are not generated for matches with a confirmed eligibility failure")
    sections, md, method = brief_svc.generate_brief(m.tender, m.client, m, orchestrator.latest_analysis(m.tender))
    if m.brief:
        m.brief.sections, m.brief.markdown, m.brief.method, m.brief.created_at = sections, md, method, utcnow()
        m.brief.input_hash = m.input_hash
    else:
        db.add(Brief(match_id=m.id, sections=sections, markdown=md, method=method, input_hash=m.input_hash))
    db.commit()
    db.refresh(m)
    return S.match_detail(m)


@app.get("/api/matches/{mid}/brief/export")
def export_brief(mid: int, db: Session = Depends(get_db)):
    m = _match(db, mid)
    if not m.brief:
        raise HTTPException(404, "No brief generated yet")
    fname = f"ANS-brief-{m.tender.bid_no.replace('/', '-')}-{m.client.name.split()[0]}.md"
    return PlainTextResponse(m.brief.markdown, media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.post("/api/matches/{mid}/drafts")
def create_drafts(mid: int, db: Session = Depends(get_db)):
    m = _match(db, mid)
    block = orchestrator.outreach_block(m)
    if block:
        raise HTTPException(400, f"Outreach is blocked: {block}")
    have = {d.channel for d in m.drafts}
    for ch in ("email", "whatsapp", "followup"):
        if ch not in have:
            d, method = brief_svc.generate_draft(ch, m.tender, m.client, m, orchestrator.latest_analysis(m.tender))
            db.add(OutreachDraft(match_id=m.id, channel=ch, subject=d.subject, body=d.body, method=method))
    db.commit()
    db.refresh(m)
    return S.match_detail(m)


# ── outreach drafts ─────────────────────────────────────────────────────────

@app.get("/api/drafts")
def list_drafts(status: str = "", channel: str = "", db: Session = Depends(get_db)):
    stmt = select(OutreachDraft)
    if status:
        stmt = stmt.where(OutreachDraft.status == status)
    if channel:
        stmt = stmt.where(OutreachDraft.channel == channel)
    rows = db.scalars(stmt.order_by(OutreachDraft.id.desc())).all()
    counts = Counter(d.status for d in db.scalars(select(OutreachDraft)))
    return {"counts": {s: counts.get(s, 0) for s in ("pending", "approved", "rejected", "withdrawn")},
            "items": [S.draft(d) for d in rows]}


def _draft(db, did: int) -> OutreachDraft:
    d = db.get(OutreachDraft, did)
    if not d:
        raise HTTPException(404, "Draft not found")
    return d


class DraftEdit(BaseModel):
    subject: str | None = None
    body: str | None = None


@app.put("/api/drafts/{did}")
def edit_draft(did: int, body: DraftEdit, db: Session = Depends(get_db)):
    d = _draft(db, did)
    if d.status == "approved":
        raise HTTPException(409, "Approved drafts are locked; reopen it first")
    if body.subject is not None:
        d.subject = body.subject
    if body.body is not None:
        if not body.body.strip():
            raise HTTPException(400, "Body cannot be empty")
        d.body = body.body
    d.edited, d.version = True, d.version + 1
    db.commit()
    return S.draft(d)


class Decision(BaseModel):
    note: str = ""


@app.post("/api/drafts/{did}/approve")
def approve_draft(did: int, body: Decision | None = None, db: Session = Depends(get_db)):
    d = _draft(db, did)
    block = orchestrator.outreach_block(d.match)       # re-checked at approval: the match may have changed
    if block:
        raise HTTPException(409, f"Cannot approve: {block}. Reject the draft or check the match.")
    d.status, d.decided_at, d.reviewer_note = "approved", utcnow(), (body.note if body else "")
    db.commit()
    return S.draft(d)


@app.post("/api/drafts/{did}/reject")
def reject_draft(did: int, body: Decision | None = None, db: Session = Depends(get_db)):
    d = _draft(db, did)
    d.status, d.decided_at, d.reviewer_note = "rejected", utcnow(), (body.note if body else "")
    db.commit()
    return S.draft(d)


@app.post("/api/drafts/{did}/reopen")
def reopen_draft(did: int, db: Session = Depends(get_db)):
    d = _draft(db, did)
    d.status, d.decided_at = "pending", None
    db.commit()
    return S.draft(d)


@app.post("/api/drafts/{did}/regenerate")
def regenerate_draft(did: int, db: Session = Depends(get_db)):
    d = _draft(db, did)
    m = d.match
    block = orchestrator.outreach_block(m)
    if block:
        raise HTTPException(409, f"Cannot regenerate: {block}.")
    new, method = brief_svc.generate_draft(d.channel, m.tender, m.client, m, orchestrator.latest_analysis(m.tender),
                                           variation=d.version + 1)
    d.subject, d.body, d.method = new.subject, new.body, method
    d.version, d.edited, d.status, d.decided_at = d.version + 1, False, "pending", None
    db.commit()
    return S.draft(d)


@app.get("/api/drafts/{did}/export")
def export_draft(did: int, db: Session = Depends(get_db)):
    d = _draft(db, did)
    text = (f"Subject: {d.subject}\n\n" if d.subject else "") + d.body
    fname = f"ANS-{d.channel}-{d.match.tender.bid_no.replace('/', '-')}.txt"
    return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ── deadlines ───────────────────────────────────────────────────────────────

@app.get("/api/deadlines")
def deadlines(days: int = 30, include_expired: bool = True, relevant_only: bool = True, db: Session = Depends(get_db)):
    now = now_ist()
    stmt = select(Tender).where(Tender.deadline.is_not(None))
    if relevant_only:
        stmt = stmt.where(Tender.is_relevant.is_(True))
    stmt = stmt.where(Tender.deadline <= now + timedelta(days=days))
    if include_expired:
        stmt = stmt.where(Tender.deadline >= now - timedelta(days=14))
    else:
        stmt = stmt.where(Tender.deadline >= now)
    out = []
    for t in db.scalars(stmt.order_by(Tender.deadline)):
        dl = S.days_left(t)
        urgency = "expired" if dl < 0 else "critical" if dl <= 2 else "high" if dl <= 5 else "medium" if dl <= 10 else "low"
        row = S.tender_summary(t)
        row["urgency"] = urgency
        row["clients"] = [{"client": m.client.name, "fit_score": m.fit_score, "qualified": m.qualified,
                           "eligibility_status": m.eligibility_status, "match_id": m.id}
                          for m in sorted(t.matches, key=lambda m: -m.fit_score) if m.fit_score >= 40][:4]
        out.append(row)
    return out


# ── agent ───────────────────────────────────────────────────────────────────

class RunIn(BaseModel):
    use_llm: bool = True
    keywords: list[str] | None = None
    pages_per_keyword: int | None = None
    max_docs: int | None = None
    skip_discovery: bool = False


@app.post("/api/agent/run", status_code=202)
def run_agent(body: RunIn | None = None):
    try:
        rid = orchestrator.start_run("manual", (body or RunIn()).model_dump(exclude_none=True))
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return {"run_id": rid}


@app.get("/api/agent/runs")
def list_runs(limit: int = 20, db: Session = Depends(get_db)):
    return [S.run(r) for r in db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(limit))]


@app.get("/api/agent/runs/{rid}")
def get_run(rid: int, after_event: int = 0, db: Session = Depends(get_db)):
    r = db.get(AgentRun, rid)
    if not r:
        raise HTTPException(404, "Run not found")
    ev = db.scalars(select(AgentEvent).where(AgentEvent.run_id == rid, AgentEvent.id > after_event)
                    .order_by(AgentEvent.id)).all()
    return S.run(r, ev)


@app.get("/api/agent/status")
def agent_status(db: Session = Depends(get_db)):
    rid = orchestrator.current_run_id()
    last = db.scalar(select(AgentRun).order_by(AgentRun.id.desc()))
    return {"running": rid is not None, "run_id": rid, "last_run": S.run(last) if last else None}


# ── sources / GeM integration ───────────────────────────────────────────────

@app.get("/api/sources")
def sources(db: Session = Depends(get_db)):
    return [S.source(s) for s in db.scalars(select(Source))]


@app.get("/api/gem/status")
def gem_status(db: Session = Depends(get_db)):
    s = db.scalar(select(Source).where(Source.key == "gem"))
    total = db.scalar(select(func.count()).select_from(Tender).where(Tender.source == "gem"))
    rel = db.scalar(select(func.count()).select_from(Tender).where(Tender.source == "gem", Tender.is_relevant.is_(True)))
    docs = db.scalar(select(func.count(func.distinct(DocumentAnalysis.tender_id))).join(Tender).where(Tender.source == "gem"))
    since = utcnow() - timedelta(hours=24)
    new24 = db.scalar(select(func.count()).select_from(Tender).where(Tender.source == "gem", Tender.discovered_at >= since))
    upd = [t for t in db.scalars(select(Tender).where(Tender.source == "gem", Tender.updated_at >= since))
           if any(c.get("field") not in ("created",) for c in (t.change_log or []))]
    expired = db.scalar(select(func.count()).select_from(Tender).where(Tender.source == "gem", Tender.status == "expired"))
    corr = db.scalar(select(func.count()).select_from(Tender).where(Tender.source == "gem", Tender.corrigenda != "[]"))
    runs = db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(10)).all()
    sync_errors = [S.event(e) for e in db.scalars(select(AgentEvent).where(
        AgentEvent.step == "discover", AgentEvent.level.in_(["warn", "error"])).order_by(AgentEvent.id.desc()).limit(10))]
    return {
        "source": S.source(s) if s else None, "total_bids": total, "relevant": rel, "documents_analysed": docs,
        "new_24h": new24, "updated_24h": len(upd), "expired": expired, "with_corrigendum": corr,
        "sync_errors": sync_errors,
        "recent_syncs": [{"run_id": r.id, "status": r.status, "started_at": S.utc_iso(r.started_at),
                          "discover": (r.steps or {}).get("discover", {})} for r in runs if r.trigger in ("manual", "scheduled")],
        "tools": ["search_tenders", "get_active_tenders", "get_tender_details", "download_bid_document",
                  "get_corrigendum", "get_award_details"],
        "access_method": "Public /all-bids listing via a real browser session (Playwright); no login, CAPTCHA or "
                         "stealth. robots.txt-disallowed paths (/resources/, /bg_emd/) are never requested.",
    }


class GemToolIn(BaseModel):
    tool: str
    keyword: str = ""
    bid_no: str = ""
    b_id: str = ""
    max_pages: int = 1


@app.post("/api/gem/tool")
def gem_tool(body: GemToolIn):
    """Run one GeM connector tool live (for verification from the dashboard). Read-only; nothing is stored."""
    from .connectors.gem import GeMConnector, GeMError
    if orchestrator.current_run_id():
        raise HTTPException(409, "Agent run in progress; try again when it completes")
    try:
        with GeMConnector() as g:
            if body.tool == "search_tenders":
                res = g.search_tenders(body.keyword, max_pages=max(1, min(3, body.max_pages)))
            elif body.tool == "get_active_tenders":
                res = g.get_active_tenders(1)
            elif body.tool == "get_tender_details":
                res = g.get_tender_details(body.bid_no) or {"found": False}
            elif body.tool == "get_corrigendum":
                res = g.get_corrigendum(body.b_id)
            elif body.tool == "get_award_details":
                res = g.get_award_details(body.bid_no)
            else:
                raise HTTPException(400, "Unknown or non-interactive tool")
    except GeMError as e:
        raise HTTPException(502, str(e)) from e

    def strip(x):
        if isinstance(x, dict):
            return {k: strip(v) for k, v in x.items() if k != "raw"}
        if isinstance(x, list):
            return [strip(i) for i in x]
        return x.isoformat() if hasattr(x, "isoformat") else x
    return strip(res)


# ── imports ─────────────────────────────────────────────────────────────────

@app.post("/api/import/pdf")
async def import_pdf(file: UploadFile = File(...), source_url: str = Form(""), db: Session = Depends(get_db)):
    content = await file.read()
    if len(content) > 30 * 1024 * 1024:
        raise HTTPException(413, "File too large (max 30 MB)")
    try:
        return importer.import_pdf(db, file.filename or "upload.pdf", content, source_url)
    except importer.ImportErrorDetail as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/import/csv")
async def import_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    try:
        return importer.import_csv(db, await file.read())
    except importer.ImportErrorDetail as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/import/csv-template")
def csv_template():
    return PlainTextResponse(importer.csv_template(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="ans-tender-import-template.csv"'})


# ── digest ──────────────────────────────────────────────────────────────────

@app.get("/api/digest/latest")
def latest_digest(db: Session = Depends(get_db)):
    d = db.scalar(select(Digest).order_by(Digest.id.desc()))
    if not d:
        d = digest_svc.build_digest(db, "on_demand")
    return {"id": d.id, "created_at": S.utc_iso(d.created_at), "trigger": d.trigger, "content": d.content,
            "markdown": d.markdown}


@app.post("/api/digest")
def new_digest(db: Session = Depends(get_db)):
    d = digest_svc.build_digest(db, "manual")
    return {"id": d.id, "created_at": S.utc_iso(d.created_at), "trigger": d.trigger, "content": d.content,
            "markdown": d.markdown}


@app.get("/api/digest/{did}/export")
def export_digest(did: int, db: Session = Depends(get_db)):
    d = db.get(Digest, did)
    if not d:
        raise HTTPException(404, "Digest not found")
    return PlainTextResponse(d.markdown, media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="ANS-digest-{d.created_at:%Y%m%d-%H%M}.md"'})


@app.exception_handler(Exception)
async def _unhandled(_, exc: Exception):  # pragma: no cover
    log.exception("Unhandled error")
    return JSONResponse({"detail": f"Internal error: {type(exc).__name__}"}, status_code=500)


# ── built frontend (single-process demo) ────────────────────────────────────
_DIST = config.ROOT_DIR / "frontend" / "dist"
if _DIST.exists():
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        f = _DIST / full_path
        if full_path and f.is_file() and _DIST.resolve() in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(_DIST / "index.html")
