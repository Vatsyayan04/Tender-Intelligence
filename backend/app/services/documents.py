"""Tender document intelligence.

1. Text extraction with PyMuPDF, page by page (OCR via Tesseract only if it is
   installed and a page has no text layer).
2. Deterministic extraction of GeM's standard bid-document fields (dates, turnover,
   experience, EMD, ePBG, MSE/Startup relaxation, MII, estimated value, consignee
   location, documents required). Every value carries {document, page}.
3. LLM extraction of the free-text parts (requirements, specs, certifications,
   submission instructions, disqualification conditions) as claims that must cite a
   page and a verbatim quote. Each claim is validated against the page text; claims
   whose quote cannot be found are kept but flagged "requires_verification".
4. Anything not found is reported as "Not specified" — never guessed.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel, Field

from .. import config, llm

DEVANAGARI = re.compile(r"[ऀ-ॿ‌‍]+")
NOT_SPECIFIED = "Not specified"


# ── extraction ───────────────────────────────────────────────────────────────

def extract_pdf(path: str | Path) -> dict:
    import pymupdf
    with pymupdf.open(str(path)) as doc:
        return _extract(doc)


def _extract(doc) -> dict:
    pages, links, method, ocr_pages = [], [], "pymupdf", 0
    for i, page in enumerate(doc):
        text = page.get_text()
        if len(text.strip()) < 30:
            try:  # optional OCR fallback (needs Tesseract on PATH)
                tp = page.get_textpage_ocr(language="eng", dpi=200, full=True)
                ocr_text = page.get_text(textpage=tp)
                if len(ocr_text.strip()) > len(text.strip()):
                    text, ocr_pages = ocr_text, ocr_pages + 1
            except Exception:  # noqa: BLE001 - tesseract missing
                pass
        pages.append(text)
        for ln in page.get_links():
            if ln.get("uri"):
                links.append({"uri": ln["uri"], "page": i + 1})
    if ocr_pages:
        method = f"pymupdf+ocr({ocr_pages} pages)"
    chars = sum(len(p) for p in pages)
    return {"pages": pages, "page_count": len(pages), "chars": chars, "links": links, "method": method,
            "scanned": chars < 50 * max(1, len(pages))}


def clean_lines(text: str) -> list[str]:
    return [ln for ln, _ in tagged_lines(text)]


class Line(str):
    """A cleaned line that remembers whether the original carried Hindi text.
    In GeM bid documents every field label is bilingual and values are English, so a
    Devanagari line is always a label boundary."""
    is_label: bool = False


def tagged_lines(text: str) -> list[tuple["Line", bool]]:
    out = []
    for raw in text.splitlines():
        has_dev = bool(DEVANAGARI.search(raw))
        ln = DEVANAGARI.sub("", raw)
        ln = re.sub(r"[^\x20-\x7E₹]+", " ", ln)
        ln = re.sub(r"\s+", " ", ln).strip(" /")
        if has_dev:  # keep only the English part of a bilingual label ("... /Bid End Date/Time")
            m = re.search(r"/\s*([A-Za-z(][^/]*(?:/[A-Za-z][^/]*)*)$", ln)
            ln = m.group(1).strip() if m and len(m.group(1)) > 2 else ln
        line = Line(ln)
        line.is_label = has_dev
        out.append((line, has_dev))
    return out


# label regex -> field key. Labels are matched on cleaned English text.
FIELD_LABELS: list[tuple[str, str]] = [
    ("bid_end", r"Bid End Date/Time"),
    ("ra_end", r"RA End Date/Time"),
    ("bid_opening", r"Bid Opening Date/Time"),
    ("ra_start", r"RA Start Date/Time"),
    ("offer_validity", r"Bid Offer Validity \(From End Date\)"),
    ("ministry", r"Ministry/State Name"),
    ("department", r"Department Name"),
    ("organisation", r"Organisation Name"),
    ("office", r"Office Name"),
    ("total_quantity", r"Total Quantity"),
    ("item_category", r"Item Category"),
    ("min_turnover", r"Minimum Average Annual Turnover of the bidder(?: \(For \d+ Years\))?"),
    ("oem_turnover", r"Average Turnover of OEM(?:\(s\))?(?: \(For \d+ Years\))?"),
    ("experience", r"Years of Past Experience Required for same/similar service"),
    ("mse_exemption", r"MSE (?:Exemption|Relaxation) for (?:Years Of Experience and Turnover|Turnover|Years Of Experience)"),
    ("startup_exemption", r"Startup (?:Exemption|Relaxation) for (?:Years Of Experience and Turnover|Turnover|Years Of Experience)"),
    ("documents_required", r"Document required from seller"),
    ("past_performance", r"Past Performance"),
    ("bid_to_ra", r"Bid to RA enabled"),
    ("type_of_bid", r"Type of Bid"),
    ("inspection", r"Inspection Required.*"),
    ("estimated_value", r"Estimated Bid Value"),
    ("evaluation_method", r"Evaluation Method"),
    ("mii", r"MII Purchase Preference"),
    ("mse_pref", r"MSE Purchase Preference"),
]


YES_NO_FIELDS = {"inspection", "bid_to_ra", "mii", "mse_pref"}


def _find_label(lines: list[str], label_re: str, start: int = 0) -> int:
    """Index of the line where the label ends (labels may wrap over two lines)."""
    rx = re.compile(r"^(?:.*\b)?" + label_re + r"\s*:?\s*$", re.I)
    for i in range(start, len(lines)):
        if rx.search(lines[i]):
            return i
        if i + 1 < len(lines) and rx.search((lines[i] + " " + lines[i + 1]).strip()):
            return i + 1
    return -1


def _value_after(lines: list[str], idx: int, max_lines: int = 4) -> str:
    vals = []
    for ln in lines[idx + 1: idx + 1 + 12]:
        if not ln:
            if vals:
                break
            continue
        if ln.startswith("*") or re.match(r"^\d+ / \d+$", ln) or re.match(r"^\d+\.\s+[A-Z]", ln):
            break
        if getattr(ln, "is_label", False):
            break
        if any(re.fullmatch(lab, ln, re.I) for _, lab in FIELD_LABELS):
            break
        if re.match(r"^(EMD Detail|ePBG Detail|Bid Details|RA Details|Required|Advisory Bank|EMD Amount)$", ln, re.I) and vals:
            break
        vals.append(ln)
        if len(vals) >= max_lines:
            break
    return " ".join(vals).strip()


def _ref(doc_name: str, page: int) -> dict:
    return {"document": doc_name, "page": page}


def _lakh(text: str) -> float | None:
    m = re.search(r"([\d,.]+)\s*(Lakh|Crore|Cr)", text, re.I)
    if m:
        n = float(m.group(1).replace(",", ""))
        return n * 100 if m.group(2).lower().startswith("cr") else n
    m = re.search(r"^\s*([\d,]+)\s*$", text)
    if m:
        return float(m.group(1).replace(",", "")) / 1e5
    return None


def parse_gem_fields(pages: list[str], doc_name: str) -> dict:
    """Deterministic GeM bid-document field extraction with page references."""
    found: dict[str, dict] = {}
    all_lines: list[tuple[int, list[str]]] = [(i + 1, [l for l, _ in tagged_lines(p)]) for i, p in enumerate(pages)]
    for key, lab in FIELD_LABELS:
        for pg, lines in all_lines:
            idx = _find_label(lines, lab)
            while idx >= 0 and key not in found:
                val = _value_after(lines, idx, 8 if key in ("item_category", "documents_required") else 3)
                if val and key in YES_NO_FIELDS:
                    m_yn = re.search(r"\b(Yes|No)\b[^A-Za-z]*$", val)
                    val = m_yn.group(1) if m_yn else val
                if val:
                    found[key] = {"value": val, "source": _ref(doc_name, pg), "method": "rules"}
                else:
                    idx = _find_label(lines, lab, idx + 1)
            if key in found:
                break
    # EMD / ePBG blocks: "EMD Detail" ... "Required" <Yes/No> ... "EMD Amount" <n>
    for pg, lines in all_lines:
        for block, prefix in (("EMD Detail", "emd"), ("ePBG Detail", "epbg")):
            bi = next((i for i, ln in enumerate(lines) if ln.lower().endswith(block.lower())), -1)
            if bi < 0 or f"{prefix}_required" in found:
                continue
            seg = lines[bi + 1: bi + 14]
            for j, ln in enumerate(seg):
                if ln.lower().endswith("required") and len(ln) < 14 and j + 1 < len(seg):
                    found[f"{prefix}_required"] = {"value": seg[j + 1], "source": _ref(doc_name, pg), "method": "rules"}
                if prefix == "emd" and ln.lower().endswith("emd amount") and j + 1 < len(seg):
                    found["emd_amount"] = {"value": seg[j + 1], "source": _ref(doc_name, pg), "method": "rules"}
                if prefix == "epbg" and "epbg percentage" in ln.lower() and j + 1 < len(seg):
                    found["epbg_pct"] = {"value": seg[j + 1], "source": _ref(doc_name, pg), "method": "rules"}
                if prefix == "emd" and ln.lower().endswith("advisory bank") and j + 1 < len(seg):
                    found["emd_bank"] = {"value": seg[j + 1], "source": _ref(doc_name, pg), "method": "rules"}
    # bid number / dated
    for pg, lines in all_lines:
        for ln in lines:
            m = re.search(r"(?:Bid|RA) Number:\s*(GEM/\S+)", ln)
            if m and "bid_number" not in found:
                found["bid_number"] = {"value": m.group(1), "source": _ref(doc_name, pg), "method": "rules"}
            m = re.search(r"Dated:\s*(\d{2}-\d{2}-\d{4})", ln)
            if m and "dated" not in found:
                found["dated"] = {"value": m.group(1), "source": _ref(doc_name, pg), "method": "rules"}
            m = re.search(r"refer to Bid document of (GEM/\S+)", ln, re.I)
            if m:
                found["parent_bid"] = {"value": m.group(1).rstrip("."), "source": _ref(doc_name, pg), "method": "rules"}
    # consignee table: rows after "Delivery Days" header
    for pg, lines in all_lines:
        hi = next((i for i, ln in enumerate(lines)
                   if re.search(r"Delivery Days?$", ln) or (ln.endswith("Delivery") and i + 1 < len(lines) and lines[i + 1].startswith("Days"))), -1)
        if hi >= 0 and lines[hi].endswith("Delivery"):
            hi += 1
        if hi < 0:
            continue
        rows, locs, days = lines[hi + 1: hi + 60], [], []
        for k, ln in enumerate(rows):
            if re.search(r"Buyer Added|Terms and Conditions|Disclaimer|^\d+ / \d+$", ln):
                break
            if "*" in ln:
                loc = ln.replace("*", "").strip(" ,")
                if loc:
                    locs.append(loc)
        nums = [ln for ln in rows[:40] if re.fullmatch(r"\d+", ln or "")]
        if len(nums) >= 3:
            days.append(nums[2])
        if locs:
            found["delivery_locations"] = {"value": sorted(set(locs))[:10], "source": _ref(doc_name, pg), "method": "rules"}
        if days:
            found["delivery_days"] = {"value": days[0], "source": _ref(doc_name, pg), "method": "rules"}
        break
    # technical specification table (raw lines), for display and capability matching
    for pg, lines in all_lines:
        si = next((i for i, ln in enumerate(lines) if "Technical Specifications" in ln), -1)
        if si >= 0:
            spec_lines = []
            for p2, l2 in all_lines[pg - 1: pg + 2]:
                start = si + 1 if p2 == pg else 0
                for ln in l2[start:]:
                    if re.search(r"Consignees|Buyer Added|^\d+ / \d+$", ln):
                        break
                    if ln and not getattr(ln, "is_label", False) and not re.search(r"Specification Name|Bid Requirement|Allowed Values|^Speci.?.?cation$|^Name$|As per GeM Category", ln):
                        spec_lines.append(ln)
            merged: list[str] = []
            for ln in spec_lines:
                if merged and (ln[:1].islower() or ln[:1] in "(,-" or merged[-1].endswith((",", "(", "-", " as", " of", " in", " per"))
                               or len(merged[-1]) < 25):
                    merged[-1] = (merged[-1] + " " + ln).strip()
                else:
                    merged.append(ln)
            found["spec_table"] = {"value": [m[:220] for m in merged][:30], "source": _ref(doc_name, pg), "method": "rules"}
            break
    return found


def normalise_fields(raw: dict, doc_name: str) -> dict:
    """Map raw label values to typed analysis fields (value + source + status)."""
    def get(k):
        return raw.get(k) or {}

    def field(value, src, status="extracted", note=""):
        return {"value": value, "source": src, "status": status, **({"note": note} if note else {})}

    def missing(note="Not stated in the analysed bid document"):
        return {"value": NOT_SPECIFIED, "source": None, "status": "not_specified", "note": note}

    out: dict[str, dict] = {}
    t = get("min_turnover")
    if t:
        lk = _lakh(t["value"])
        out["min_turnover_lakh"] = field(lk, t["source"]) if lk is not None else field(t["value"], t["source"], "requires_verification")
    else:
        out["min_turnover_lakh"] = missing("No minimum bidder turnover clause found")
    e = get("experience")
    if e:
        m = re.search(r"(\d+)\s*Year", e["value"], re.I)
        out["experience_years"] = field(float(m.group(1)), e["source"]) if m else field(e["value"], e["source"], "requires_verification")
    else:
        m_exp = re.search(r"Experience - (\d+) year", (get("mse_exemption").get("value") or ""), re.I)
        out["experience_years"] = (field(float(m_exp.group(1)), get("mse_exemption")["source"], "extracted",
                                         "Inferred from the MSE exemption clause")
                                   if m_exp else missing("No years-of-experience clause found"))
    for k, key in (("mse_exemption", "mse_exemption"), ("startup_exemption", "startup_exemption")):
        v = get(k)
        out[key] = field(v["value"], v["source"]) if v else missing()
    d = get("documents_required")
    if d:
        items = [x.strip() for x in re.split(r",|;", d["value"]) if x.strip()]
        out["documents_required"] = field(items, d["source"])
    else:
        out["documents_required"] = missing()
    ev = get("estimated_value")
    if ev:
        m = re.search(r"([\d,]+(?:\.\d+)?)", ev["value"])
        out["estimated_value_inr"] = field(float(m.group(1).replace(",", "")), ev["source"]) if m else field(ev["value"], ev["source"], "requires_verification")
    else:
        out["estimated_value_inr"] = missing("Estimated bid value not published")
    er = get("emd_required")
    out["emd_required"] = field(er["value"], er["source"]) if er else missing()
    ea = get("emd_amount")
    if ea:
        m = re.search(r"([\d,]+)", ea["value"])
        out["emd_amount"] = field(float(m.group(1).replace(",", "")) if m else ea["value"], ea["source"])
    else:
        out["emd_amount"] = (field(0, er["source"], note="EMD not required") if er and er["value"].lower().startswith("no")
                             else missing())
    pr = get("epbg_required")
    out["epbg_required"] = field(pr["value"] + (f" ({get('epbg_pct')['value']}%)" if get("epbg_pct") else ""), pr["source"]) if pr else missing()
    mi = get("mii")
    out["make_in_india"] = field(mi["value"], mi["source"]) if mi else missing()
    mp = get("mse_pref")
    out["mse_purchase_preference"] = field(mp["value"], mp["source"]) if mp else missing()
    out["tender_fee"] = {"value": "Not applicable — GeM prohibits tender/bid participation fees", "source": None,
                         "status": "extracted", "note": "GeM standard terms"} if raw else missing()
    dl = get("delivery_locations")
    out["delivery_locations"] = field(dl["value"], dl["source"]) if dl else missing()
    dd = get("delivery_days")
    out["delivery_days"] = field(dd["value"], dd["source"]) if dd else missing()
    dates = {}
    for k, lbl in (("bid_end", "Bid end (as per document)"), ("bid_opening", "Bid opening"), ("ra_start", "RA start"),
                   ("ra_end", "RA end"), ("dated", "Bid published")):
        if get(k):
            dates[lbl] = {"value": get(k)["value"], "source": get(k)["source"]}
    out["important_dates"] = field(dates, None) if dates else missing()
    for k in ("ministry", "department", "organisation", "office", "item_category", "total_quantity", "bid_to_ra",
              "type_of_bid", "evaluation_method", "inspection", "past_performance", "offer_validity", "bid_number",
              "parent_bid", "emd_bank"):
        if get(k):
            out[k] = field(get(k)["value"], get(k)["source"])
    if get("spec_table"):
        out["spec_table"] = field(get("spec_table")["value"], get("spec_table")["source"])
    return out


# ── LLM free-text analysis ───────────────────────────────────────────────────

CATEGORY_TO_KEY = {
    "procurement_requirement": "procurement_requirements",
    "technical_specification": "technical_specifications",
    "certification": "mandatory_certifications",
    "eligibility": "eligibility_conditions",
    "submission_instruction": "submission_instructions",
    "disqualification": "disqualification_conditions",
    "delivery": "delivery_requirements",
}


class Claim(BaseModel):
    category: Literal["procurement_requirement", "technical_specification", "certification", "eligibility",
                      "submission_instruction", "disqualification", "delivery"]
    text: str = Field(description="One-sentence summary of the requirement")
    page: int = Field(description="Page number from the [Page N] markers")
    quote: str = Field(description="Short exact quote copied from that page")


class DocLLMAnalysis(BaseModel):
    claims: list[Claim]


LLM_SYSTEM = (
    "You are a tender analyst for an Indian aerospace & defence consultancy. Read the GeM bid document and list "
    "the important requirements a bidder must meet. For each, give the category, a one-sentence summary (text), "
    "the page number from the [Page N] markers, and a short exact quote from that page. Aim for 8-15 claims "
    "covering: what is procured, key technical specifications, certifications/approvals demanded, eligibility "
    "(experience, turnover, past performance, OEM, MSE/startup relaxations), documents and submission "
    "instructions, delivery/consignee/warranty, and conditions that lead to rejection. Prefer buyer-specific "
    "requirements over generic GeM boilerplate. Only use facts in the document."
)
LLM_EXAMPLE = ('Output format: {"claims": [{"category": "eligibility", "text": "Bidder needs 3 years of experience '
               'supplying similar products", "page": 1, "quote": "Years of Past Experience Required for same/similar service 3 Year"}]}')


BOILERPLATE = re.compile(r"(General Terms and Conditions|Labour Codes|GeM GTC|Thank You|land border with India)", re.I)


def _llm_context(pages: list[str], budget: int | None = None) -> str:
    budget = budget or config.doc_context_chars()
    chunks, used = [], 0
    per_page = max(900, budget // max(1, len(pages)))
    for i, p in enumerate(pages):
        lines = [ln for ln in clean_lines(p) if ln and not BOILERPLATE.search(ln)]
        txt = "\n".join(lines)[:per_page]
        if used + len(txt) > budget:
            txt = txt[: max(0, budget - used)]
        if txt:
            chunks.append(f"[Page {i + 1}]\n{txt}")
            used += len(txt)
        if used >= budget:
            break
    return "\n\n".join(chunks)


_QA_STOP = set("the a an and or of for to in on at by is are was be been what which who whom how many much "
               "does do did is there any this that these those with from as it its per required requirement "
               "bid bidder document tender please tell me give list".split())


def _qa_context(pages: list[str], question: str, budget: int) -> tuple[str, bool]:
    """Document text for a question, within `budget` characters. If the whole (cleaned) document
    fits, all of it is sent; otherwise the lines that share words with the question are sent, with
    a little surrounding text, best matches first. Returns (context, truncated)."""
    page_lines = [[ln for ln in clean_lines(p) if ln and not BOILERPLATE.search(ln)] for p in pages]
    total = sum(len(ln) + 1 for lines in page_lines for ln in lines)
    if total <= budget:
        return "\n\n".join(f"[Page {i + 1}]\n" + "\n".join(lines) for i, lines in enumerate(page_lines) if lines), False
    terms = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", question.lower()) if w not in _QA_STOP}
    hits = []
    for pi, lines in enumerate(page_lines):
        for li, ln in enumerate(lines):
            low = ln.lower()
            score = sum(1 for t in terms if t in low)
            if score:
                hits.append((score, pi, li))
    if not hits:
        return _llm_context(pages, budget=budget), True
    hits.sort(key=lambda h: (-h[0], h[1], h[2]))
    keep: dict[int, set[int]] = {}
    used = 0
    for _, pi, li in hits:
        window = [k for k in range(max(0, li - 2), min(len(page_lines[pi]), li + 4)) if k not in keep.get(pi, set())]
        cost = sum(len(page_lines[pi][k]) + 1 for k in window)
        if used + cost > budget:
            continue
        keep.setdefault(pi, set()).update(window)
        used += cost
    chunks = []
    for pi in sorted(keep):
        out, prev = [], None
        for k in sorted(keep[pi]):
            if prev is not None and k != prev + 1:
                out.append("…")
            out.append(page_lines[pi][k])
            prev = k
        chunks.append(f"[Page {pi + 1}]\n" + "\n".join(out))
    return "\n\n".join(chunks), True


def _norm_tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", DEVANAGARI.sub(" ", s.lower()))


def verify_claim(claim: Claim, pages: list[str]) -> dict:
    """A claim is 'verified' if ≥70% of its quote's tokens appear in order-insensitive
    form on the cited page (tolerates PDF line wraps)."""
    out = {"text": claim.text.strip(), "quote": claim.quote.strip(), "source": None, "status": "requires_verification"}
    if not (1 <= claim.page <= len(pages)):
        out["note"] = f"cited page {claim.page} does not exist"
        return out
    q = _norm_tokens(claim.quote.replace("...", " ").replace("…", " "))
    page_tokens = set(_norm_tokens(pages[claim.page - 1]))
    if q and sum(1 for t in q if t in page_tokens) / len(q) >= 0.7:
        out["status"] = "verified"
        out["source"] = {"page": claim.page}
    else:
        # try other pages: model may have cited the wrong page
        for i, p in enumerate(pages):
            pt = set(_norm_tokens(p))
            if q and sum(1 for t in q if t in pt) / len(q) >= 0.7:
                out["status"] = "verified"
                out["source"] = {"page": i + 1}
                out["note"] = f"page corrected from {claim.page} to {i + 1}"
                break
        else:
            out["note"] = "quote not found in document text"
    return out


def llm_analysis(pages: list[str], doc_name: str, tender_title: str) -> tuple[dict, str]:
    head = f"Tender: {tender_title}\n{LLM_EXAMPLE}\n\n"
    user = head + llm.wrap_untrusted(_llm_context(pages), doc_name)
    fb = config.fallback()     # a small local fallback model gets less text, as it would as primary
    user_fb = head + llm.wrap_untrusted(_llm_context(pages, config.doc_context_chars(fb[0])), doc_name) if fb else None
    result, label = llm.complete_json("doc_analysis", LLM_SYSTEM, user, DocLLMAnalysis, user_fallback=user_fb)
    out: dict = {k: [] for k in CATEGORY_TO_KEY.values()}
    stats = {"claims": 0, "verified": 0}
    for c in result.claims[:20]:
        key = CATEGORY_TO_KEY[c.category]
        if len(out[key]) >= 6:
            continue
        v = verify_claim(c, pages)
        if v["source"]:
            v["source"]["document"] = doc_name
        out[key].append(v)
        stats["claims"] += 1
        stats["verified"] += v["status"] == "verified"
    out["_stats"] = stats
    return out, label


def analyse_document(path: str | Path, doc_name: str, tender_title: str, use_llm: bool = True) -> dict:
    """Full pipeline for one PDF. Returns {data, validation, method, extraction}."""
    ext = extract_pdf(path)
    raw = parse_gem_fields(ext["pages"], doc_name)
    data = normalise_fields(raw, doc_name)
    method = "rules"
    llm_part: dict = {}
    if use_llm and llm.is_configured() and not ext["scanned"]:
        try:
            llm_part, label = llm_analysis(ext["pages"], doc_name, tender_title)
            method = f"rules+{label}"
        except llm.LLMUnavailable as e:
            method = f"rules (LLM unavailable: {str(e)[:60]})"
    for key in ("procurement_requirements", "technical_specifications", "mandatory_certifications",
                "eligibility_conditions", "submission_instructions", "disqualification_conditions",
                "delivery_requirements"):
        claims = llm_part.get(key) or []
        data[key] = {"value": claims, "status": "extracted" if claims else "not_specified",
                     "source": None, "method": "llm" if claims else ""}
    # deterministic fallback for specs when no LLM claims
    if not data["technical_specifications"]["value"] and data.get("spec_table"):
        data["technical_specifications"] = {
            "value": [{"text": ln, "quote": ln, "status": "verified", "source": data["spec_table"]["source"]}
                      for ln in data["spec_table"]["value"][:25]],
            "status": "extracted", "source": data["spec_table"]["source"], "method": "rules"}
    # validation summary
    critical = ["min_turnover_lakh", "experience_years", "emd_required", "make_in_india", "mse_exemption",
                "documents_required", "important_dates"]
    missing = [k for k in critical if data.get(k, {}).get("status") != "extracted"]
    unverified = sum(1 for k in data for c in (data[k].get("value") if isinstance(data[k].get("value"), list) else [])
                     if isinstance(c, dict) and c.get("status") == "requires_verification")
    validation = {
        "pages": ext["page_count"], "chars": ext["chars"], "scanned": ext["scanned"],
        "extraction_method": ext["method"], "critical_fields_missing": missing,
        "llm_claims": llm_part.get("_stats", {}), "unverified_claims": unverified,
        "links": ext["links"],
    }
    if ext["scanned"]:
        validation["warning"] = "Little or no text layer — scanned document; OCR (Tesseract) required for full analysis"
    return {"data": data, "validation": validation, "method": method, "raw_fields": {k: v for k, v in raw.items() if k != "spec_table"}}


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ── document Q&A: grounded answers with verified page citations ─────────────
class AnswerCitation(BaseModel):
    page: int = Field(description="page number the quote is copied from")
    quote: str = Field(description="short verbatim quote copied exactly from that page")


class DocAnswer(BaseModel):
    found: bool = Field(description="false when the document does not contain the answer")
    answer: str = Field(description="concise answer using only the document")
    citations: list[AnswerCitation] = Field(description="one citation per statement in the answer")


QA_SYSTEM = (
    "You answer an analyst's question about ONE Indian government (GeM) bid document, for an aerospace & "
    "defence consultancy. Use ONLY the supplied document text: no outside knowledge, no assumptions. Support every "
    "statement with a citation: the page number shown as [Page N] and a short quote copied exactly from that page. "
    "If the document does not answer the question, set found=false, answer 'Not specified in this document.' and "
    "return no citations."
)


def answer_question(pages: list[str], doc_name: str, question: str) -> dict:
    """Answer from the document text only. Each citation is checked against the page text; an answer
    whose citations cannot be verified is returned flagged, never presented as fact."""
    truncated: dict[str, bool] = {}

    def prompt(provider: str) -> str:
        ctx, truncated[provider] = _qa_context(pages, question, 5000 if provider == "ollama" else 30000)
        return f"Question: {question}\n\n" + llm.wrap_untrusted(ctx, doc_name)
    fb = config.fallback()
    res, label = llm.complete_json("doc_qa", QA_SYSTEM, prompt(config.LLM_PROVIDER), DocAnswer,
                                   user_fallback=prompt(fb[0]) if fb else None)
    m = re.search(r"llm:([^/\s]+)/", label)
    partial = truncated.get(m.group(1) if m else "", truncated.get(config.LLM_PROVIDER, False))
    cites = []
    for c in res.citations[:6]:
        v = verify_claim(SimpleNamespace(text="", quote=c.quote, page=c.page), pages)
        cites.append({"page": (v["source"] or {}).get("page") or c.page, "document": doc_name, "quote": c.quote.strip(),
                      "status": v["status"], "note": v.get("note")})
    verified = sum(1 for c in cites if c["status"] == "verified")
    if not res.found and partial:
        # the model saw only part of a long document: absence there is not absence in the bid
        return {"question": question, "status": "requires_verification", "citations": [], "method": label,
                "answer": "Not found in the parts of the document the model could read (the document is longer "
                          "than this model takes in at once). Requires verification in the PDF."}
    if not res.found:
        status = "not_found"
    elif cites and verified == len(cites):
        status = "verified"
    else:
        status = "requires_verification"
    return {"question": question, "answer": res.answer.strip() if res.found else "Not specified in this document.",
            "status": status, "citations": cites if res.found else [], "method": label}
