"""Manual import fallback for genuine tender data the user obtained themselves.

* PDF: a GeM bid document downloaded from the portal. Metadata is read from the
  document itself (bid number, dates, buyer, item category); nothing is invented.
* CSV: rows exported from a portal. Required columns: bid_no, title, source_url.

Every imported record is stored with data_origin="manual_import" and keeps the
original source information supplied with it.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from pathlib import Path

from sqlalchemy import select

from .. import config
from ..models import DocumentAnalysis, Tender, TenderDocument, utcnow
from ..services import documents as doc_svc
from ..services import relevance as rel_svc
from ..timeutil import parse_dmy

CSV_COLUMNS = ["bid_no", "title", "organization", "ministry", "department", "category", "quantity", "published_at",
               "deadline", "estimated_value", "location", "source_url", "document_url", "source_portal"]
REQUIRED = ["bid_no", "title", "source_url"]


class ImportErrorDetail(ValueError):
    pass


def import_pdf(db, filename: str, content: bytes, source_url: str = "", use_llm: bool = True) -> dict:
    if content[:4] != b"%PDF":
        raise ImportErrorDetail("File is not a PDF")
    sha = hashlib.sha256(content).hexdigest()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[:120] or "upload.pdf"
    dest = config.DOCS_DIR / f"manual-{sha[:12]}-{safe}"
    dest.write_bytes(content)
    try:
        ext = doc_svc.extract_pdf(dest)
    except Exception as e:  # noqa: BLE001 - corrupt/encrypted PDF
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise ImportErrorDetail(f"Could not read this PDF: {str(e)[:120]}") from e
    raw = doc_svc.parse_gem_fields(ext["pages"], safe)
    bid_no = (raw.get("bid_number") or {}).get("value")
    if not bid_no:
        raise ImportErrorDetail("Could not find a GeM Bid/RA number in this PDF. Only genuine GeM bid documents can be imported "
                                "as PDFs; use CSV import for other portals.")
    if source_url and not re.match(r"^https?://", source_url):
        raise ImportErrorDetail("source_url must be an http(s) URL")
    existing = db.scalar(select(Tender).where(Tender.bid_no == bid_no))
    if existing and existing.source == "gem":
        t = existing  # already discovered live: attach the document instead of duplicating
        created = False
    else:
        created = existing is None
        t = existing or Tender(source="manual_pdf", data_origin="manual_import", bid_no=bid_no)
        g = lambda k: (raw.get(k) or {}).get("value") or ""  # noqa: E731
        t.title = g("item_category")[:500] or bid_no
        t.items = g("item_category")
        t.ministry, t.department = g("ministry"), g("department")
        t.organization = g("organisation") or g("department") or g("ministry")
        t.quantity = g("total_quantity")
        t.published_at = parse_dmy(g("dated"))
        t.deadline = parse_dmy(g("bid_end") or g("ra_end"))
        t.opening_at = parse_dmy(g("bid_opening"))
        t.bid_type = "Reverse Auction" if "/R/" in bid_no else "Bid"
        t.source_url = source_url or ""
        t.document_urls = [source_url] if source_url else []
        t.raw = {"imported_file": safe, "imported_at": utcnow().isoformat(), "sha256": sha,
                 "note": "Manually imported genuine GeM bid document"}
        from ..timeutil import now_ist
        t.status = "expired" if t.deadline and t.deadline < now_ist() else "open"
        t.change_log = [{"at": utcnow().isoformat(), "field": "created", "old": None, "new": f"manual PDF import: {safe}"}]
        if created:
            db.add(t)
        db.flush()
    doc = TenderDocument(tender_id=t.id, url=source_url or f"upload://{safe}", filename=safe, local_path=str(dest),
                         sha256=sha, status="downloaded", downloaded_at=utcnow())
    db.add(doc)
    db.flush()
    result = doc_svc.analyse_document(dest, safe, t.title, use_llm=use_llm)
    v = result["validation"]
    doc.pages, doc.text_chars, doc.extraction_method, doc.status = v["pages"], v["chars"], v["extraction_method"], "extracted"
    db.add(DocumentAnalysis(tender_id=t.id, document_id=doc.id, doc_sha256=sha, method=result["method"],
                            data=result["data"], validation=v))
    ev = result["data"].get("estimated_value_inr", {})
    if ev.get("status") == "extracted" and isinstance(ev.get("value"), (int, float)) and ev["value"] > 0:
        t.estimated_value, t.estimated_value_source = float(ev["value"]), f"{safe} p.{ev['source']['page']}"
    locs = result["data"].get("delivery_locations", {})
    if locs.get("status") == "extracted":
        t.location = ", ".join(locs["value"])[:300]
    rel_svc.classify(t, use_llm=use_llm)
    db.commit()
    return {"tender_id": t.id, "bid_no": bid_no, "created": created, "attached_to_live_record": t.source == "gem",
            "analysis_method": result["method"], "pages": v["pages"]}


def import_csv(db, content: bytes, use_llm: bool = False) -> dict:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    cols = [c.strip().lower() for c in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in cols]
    if missing:
        raise ImportErrorDetail(f"CSV missing required columns: {missing}. Expected columns: {CSV_COLUMNS}")
    created = updated = 0
    errors: list[str] = []
    for i, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if not row.get("bid_no") or not row.get("title"):
            errors.append(f"line {i}: bid_no and title are required")
            continue
        if not re.match(r"^https?://", row.get("source_url", "")):
            errors.append(f"line {i}: source_url must be the original http(s) link")
            continue
        t = db.scalar(select(Tender).where(Tender.bid_no == row["bid_no"]))
        if t and t.source == "gem":
            errors.append(f"line {i}: {row['bid_no']} already discovered live from GeM — skipped")
            continue
        is_new = t is None
        t = t or Tender(source="manual_csv", data_origin="manual_import", bid_no=row["bid_no"])
        t.title = row["title"]
        t.items = row.get("title", "")
        for k in ("organization", "ministry", "department", "category", "quantity", "location"):
            setattr(t, k, row.get(k, ""))
        t.published_at = parse_dmy(row.get("published_at"))
        t.deadline = parse_dmy(row.get("deadline"))
        try:
            t.estimated_value = float(row["estimated_value"].replace(",", "")) if row.get("estimated_value") else None
            t.estimated_value_source = "CSV import" if t.estimated_value else ""
        except ValueError:
            t.estimated_value = None
        t.source_url = row["source_url"]
        t.document_urls = [row["document_url"]] if row.get("document_url") else []
        t.raw = {"csv_row": row, "imported_at": utcnow().isoformat(), "source_portal": row.get("source_portal", ""),
                 "note": "Manually imported from CSV"}
        from ..timeutil import now_ist
        t.status = "expired" if t.deadline and t.deadline < now_ist() else "open"
        if is_new:
            t.change_log = [{"at": utcnow().isoformat(), "field": "created", "old": None, "new": "manual CSV import"}]
            db.add(t)
            created += 1
        else:
            updated += 1
        db.flush()
        rel_svc.classify(t, use_llm=use_llm)
    db.commit()
    return {"created": created, "updated": updated, "errors": errors}


def csv_template() -> str:
    return ",".join(CSV_COLUMNS) + "\n"


def documents_dir() -> Path:
    return config.DOCS_DIR
