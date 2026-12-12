from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(300), default="")
    kind: Mapped[str] = mapped_column(String(30), default="live")  # live | manual
    status: Mapped[str] = mapped_column(String(30), default="unknown")  # ok | degraded | down | unknown
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_stats: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")


class Tender(Base):
    __tablename__ = "tenders"
    __table_args__ = (UniqueConstraint("source", "bid_no", name="uq_source_bidno"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(40), index=True)  # gem | manual_csv | manual_pdf
    data_origin: Mapped[str] = mapped_column(String(30), default="live_scrape")  # live_scrape | manual_import
    bid_no: Mapped[str] = mapped_column(String(80), index=True)
    external_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(Text)
    items: Mapped[str] = mapped_column(Text, default="")
    organization: Mapped[str] = mapped_column(String(300), default="")
    ministry: Mapped[str] = mapped_column(String(300), default="")
    department: Mapped[str] = mapped_column(String(300), default="")
    office: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(300), default="")
    bid_type: Mapped[str] = mapped_column(String(40), default="")
    location: Mapped[str] = mapped_column(String(300), default="")
    quantity: Mapped[str] = mapped_column(String(80), default="")
    estimated_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_value_source: Mapped[str] = mapped_column(String(200), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    opening_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="open")  # open | expired | closed | awarded
    source_url: Mapped[str] = mapped_column(String(500), default="")  # canonical listing/detail URL
    document_urls: Mapped[list] = mapped_column(JSON, default=list)
    search_keywords: Mapped[list] = mapped_column(JSON, default=list)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    change_log: Mapped[list] = mapped_column(JSON, default=list)  # [{at, field, old, new}]
    corrigenda: Mapped[list] = mapped_column(JSON, default=list)

    # ── relevance (stage 1 + stage 2) ──
    keyword_score: Mapped[float] = mapped_column(Float, default=0.0)
    keyword_hits: Mapped[list] = mapped_column(JSON, default=list)
    stage1_pass: Mapped[bool] = mapped_column(Boolean, default=False)
    is_relevant: Mapped[bool | None] = mapped_column(Boolean, nullable=True, index=True)
    relevance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sector: Mapped[str] = mapped_column(String(80), default="")
    subsector: Mapped[str] = mapped_column(String(120), default="")
    relevance_reasoning: Mapped[str] = mapped_column(Text, default="")
    technologies: Mapped[list] = mapped_column(JSON, default=list)
    products_services: Mapped[list] = mapped_column(JSON, default=list)
    relevance_method: Mapped[str] = mapped_column(String(40), default="")
    relevance_input_hash: Mapped[str] = mapped_column(String(64), default="")

    documents: Mapped[list["TenderDocument"]] = relationship(back_populates="tender", cascade="all, delete-orphan")
    analyses: Mapped[list["DocumentAnalysis"]] = relationship(back_populates="tender", cascade="all, delete-orphan")
    matches: Mapped[list["Match"]] = relationship(back_populates="tender", cascade="all, delete-orphan")


class TenderDocument(Base):
    __tablename__ = "tender_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    tender_id: Mapped[int] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500), default="")
    filename: Mapped[str] = mapped_column(String(300), default="")
    local_path: Mapped[str] = mapped_column(String(500), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    pages: Mapped[int] = mapped_column(Integer, default=0)
    text_chars: Mapped[int] = mapped_column(Integer, default=0)
    extraction_method: Mapped[str] = mapped_column(String(40), default="")  # pymupdf | ocr | none
    status: Mapped[str] = mapped_column(String(30), default="pending")  # pending | downloaded | extracted | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tender: Mapped[Tender] = relationship(back_populates="documents")


class DocumentAnalysis(Base):
    __tablename__ = "document_analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    tender_id: Mapped[int] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("tender_documents.id", ondelete="SET NULL"), nullable=True)
    doc_sha256: Mapped[str] = mapped_column(String(64), default="")
    method: Mapped[str] = mapped_column(String(60), default="")  # rules | rules+llm:<model>
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    tender: Mapped[Tender] = relationship(back_populates="analyses")


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    is_fictional: Mapped[bool] = mapped_column(Boolean, default=True)
    sector: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    products_services: Mapped[list] = mapped_column(JSON, default=list)
    manufacturing_capabilities: Mapped[list] = mapped_column(JSON, default=list)
    certifications: Mapped[list] = mapped_column(JSON, default=list)
    turnover_min_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    turnover_max_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    years_in_operation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    previous_projects: Mapped[list] = mapped_column(JSON, default=list)
    msme_status: Mapped[str] = mapped_column(String(40), default="")  # Micro | Small | Medium | Not MSME
    startup_recognised: Mapped[bool] = mapped_column(Boolean, default=False)
    make_in_india_local_content_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    geographic_coverage: Mapped[list] = mapped_column(JSON, default=list)
    headquarters: Mapped[str] = mapped_column(String(200), default="")
    preferred_contract_min_lakh: Mapped[float | None] = mapped_column(Float, nullable=True)
    preferred_contract_max_lakh: Mapped[float | None] = mapped_column(Float, nullable=True)
    technical_specializations: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    contact_name: Mapped[str] = mapped_column(String(200), default="")
    contact_email: Mapped[str] = mapped_column(String(200), default="")
    contact_phone: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    matches: Mapped[list["Match"]] = relationship(back_populates="client", cascade="all, delete-orphan")


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("tender_id", "client_id", name="uq_match"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tender_id: Mapped[int] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    fit_score: Mapped[float] = mapped_column(Float, default=0)
    eligibility_status: Mapped[str] = mapped_column(String(40), default="potentially_eligible")
    qualified: Mapped[bool] = mapped_column(Boolean, default=False)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    eligibility_checks: Mapped[list] = mapped_column(JSON, default=list)
    matching_capabilities: Mapped[list] = mapped_column(JSON, default=list)
    missing_requirements: Mapped[list] = mapped_column(JSON, default=list)
    risks: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(60), default="")
    weights: Mapped[dict] = mapped_column(JSON, default=dict)
    input_hash: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    tender: Mapped[Tender] = relationship(back_populates="matches")
    client: Mapped[Client] = relationship(back_populates="matches")
    brief: Mapped["Brief | None"] = relationship(back_populates="match", cascade="all, delete-orphan", uselist=False)
    drafts: Mapped[list["OutreachDraft"]] = relationship(back_populates="match", cascade="all, delete-orphan")


class Brief(Base):
    __tablename__ = "briefs"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), unique=True)
    sections: Mapped[dict] = mapped_column(JSON, default=dict)
    markdown: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(60), default="")
    input_hash: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    match: Mapped[Match] = relationship(back_populates="brief")


class OutreachDraft(Base):
    __tablename__ = "outreach_drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    channel: Mapped[str] = mapped_column(String(30))  # email | whatsapp | followup
    subject: Mapped[str] = mapped_column(String(400), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    version: Mapped[int] = mapped_column(Integer, default=1)
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    method: Mapped[str] = mapped_column(String(60), default="")
    reviewer_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    match: Mapped[Match] = relationship(back_populates="drafts")


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(40), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | completed | completed_with_errors | failed
    current_step: Mapped[str] = mapped_column(String(40), default="")
    steps: Mapped[dict] = mapped_column(JSON, default=dict)  # step -> {status, started_at, finished_at, summary}
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    events: Mapped[list["AgentEvent"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class AgentEvent(Base):
    __tablename__ = "agent_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    step: Mapped[str] = mapped_column(String(40), default="")
    level: Mapped[str] = mapped_column(String(10), default="info")  # info | warn | error | decision
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    run: Mapped[AgentRun] = relationship(back_populates="events")


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class Digest(Base):
    __tablename__ = "digests"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    trigger: Mapped[str] = mapped_column(String(30), default="manual")
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    markdown: Mapped[str] = mapped_column(Text, default="")


class LLMCache(Base):
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    task: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    response: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
