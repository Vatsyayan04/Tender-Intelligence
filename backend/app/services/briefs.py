"""Opportunity briefs and outreach drafts.

Facts come only from the stored tender, its validated document analysis and the
match evaluation. The LLM is used to write prose around those facts; a guard
rejects text that claims eligibility the evidence does not support, and a
deterministic template (labelled "template") is used when no LLM is available.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, Field

from .. import llm
from ..timeutil import now_ist
from .matching import STATUS_LABEL

ANS_SIGNATURE = "Business Development Team\nANS — Aerospace & Defence Consulting"

UNSUPPORTED_ELIGIBILITY = re.compile(
    r"\b(you are|you're|is|are)\s+(fully\s+|clearly\s+|definitely\s+)?(eligible|qualified)\b|meets all (the )?(eligibility )?(requirements|criteria)|guaranteed",
    re.I)


def _f(analysis: dict, key: str):
    v = (analysis or {}).get(key) or {}
    return v.get("value") if isinstance(v, dict) else v


def _src(analysis: dict, key: str) -> str:
    v = (analysis or {}).get(key) or {}
    s = v.get("source") if isinstance(v, dict) else None
    return f" [{s['document']}, p.{s['page']}]" if isinstance(s, dict) and s.get("document") else ""


def _days_left(tender) -> int | None:
    if not tender.deadline:
        return None
    return (tender.deadline - now_ist()).days


def _fmt_dt(d) -> str:
    return d.strftime("%d %b %Y, %I:%M %p IST") if d else "Not specified"


def fact_sheet(tender, client, match, analysis: dict) -> dict:
    """The only facts a brief/draft may use."""
    eligibility_lines = []
    for key, label in (("min_turnover_lakh", "Minimum average annual turnover (₹ lakh)"),
                       ("experience_years", "Years of past experience"),
                       ("mse_exemption", "MSE relaxation"), ("startup_exemption", "Startup relaxation"),
                       ("documents_required", "Documents required from seller"),
                       ("emd_required", "EMD required"), ("emd_amount", "EMD amount (₹)"),
                       ("epbg_required", "ePBG required"), ("make_in_india", "MII purchase preference"),
                       ("mse_purchase_preference", "MSE purchase preference"),
                       ("delivery_days", "Delivery period (days)"), ("delivery_locations", "Consignee location(s)")):
        val = _f(analysis, key)
        if val in (None, "", []):
            val = "Not specified"
        if isinstance(val, list):
            val = ", ".join(map(str, val))
        eligibility_lines.append(f"{label}: {val}{_src(analysis, key)}")
    est = (f"₹{tender.estimated_value:,.0f}" + (f" ({tender.estimated_value_source})" if tender.estimated_value_source else "")
           if tender.estimated_value else "Not published")
    return {
        "tender_title": tender.title, "bid_no": tender.bid_no, "items": tender.items,
        "buyer": ", ".join(x for x in [tender.organization, tender.department, tender.ministry] if x),
        "ministry": tender.ministry, "organization": tender.organization,
        "deadline": _fmt_dt(tender.deadline), "days_left": _days_left(tender),
        "published": _fmt_dt(tender.published_at), "quantity": tender.quantity or "Not specified",
        "estimated_value": est, "location": tender.location or "Not specified",
        "source_url": tender.source_url, "data_origin": tender.data_origin,
        "sector": f"{tender.sector} / {tender.subsector}".strip(" /"),
        "relevance_reasoning": tender.relevance_reasoning,
        "client_name": client.name, "client_sector": client.sector,
        "fit_score": match.fit_score, "eligibility_status": STATUS_LABEL[match.eligibility_status],
        "eligibility_status_code": match.eligibility_status,
        "matching_capabilities": match.matching_capabilities[:6],
        "missing_requirements": match.missing_requirements[:6], "risks": match.risks[:6],
        "recommended_action": match.recommended_action,
        "eligibility_facts": eligibility_lines,
        "important_dates": _f(analysis, "important_dates") if isinstance(_f(analysis, "important_dates"), dict) else {},
        "doc_analysed": bool(analysis),
    }


class BriefOut(BaseModel):
    executive_summary: str = Field(description="3-4 sentences")
    tender_overview: str
    buyer_information: str
    business_opportunity: str
    why_suitable: str = Field(description="Why this client fits, citing matching capabilities; mention caveats")
    key_eligibility_requirements: list[str]
    risks_and_missing_information: list[str]
    important_deadlines: list[str]
    recommended_action: str


def _guard(text: str, status_code: str) -> bool:
    """True if text is acceptable for the given eligibility status."""
    return status_code == "eligible" or not UNSUPPORTED_ELIGIBILITY.search(text or "")


def template_brief(f: dict) -> BriefOut:
    caveat = "" if f["eligibility_status_code"] == "eligible" else " Eligibility is not yet confirmed and must be verified against the bid document."
    deadlines = [f"Bid submission closes: {f['deadline']}" + (f" ({f['days_left']} days left)" if f["days_left"] is not None and f["days_left"] >= 0 else "")]
    deadlines += [f"{k}: {v['value']}" for k, v in (f["important_dates"] or {}).items() if isinstance(v, dict)]
    return BriefOut(
        executive_summary=(f"{f['buyer'] or 'A government buyer'} has published GeM bid {f['bid_no']} for {f['tender_title']}. "
                           f"{f['client_name']} scores {f['fit_score']:.0f}/100 against this requirement "
                           f"({f['eligibility_status']}).{caveat}"),
        tender_overview=(f"Items: {f['items'] or f['tender_title']}. Quantity: {f['quantity']}. Estimated value: "
                         f"{f['estimated_value']}. Sector: {f['sector'] or 'Not classified'}."),
        buyer_information=f"{f['buyer'] or 'Not specified'}. Consignee/location: {f['location']}.",
        business_opportunity=(f"{f['relevance_reasoning'] or 'Relevant to aerospace/defence supply.'}"),
        why_suitable=("Matching capabilities: " + ", ".join(f["matching_capabilities"]) + "." if f["matching_capabilities"]
                      else "Limited direct capability overlap identified.") + caveat,
        key_eligibility_requirements=f["eligibility_facts"],
        risks_and_missing_information=(f["risks"] + f["missing_requirements"]) or ["None identified from available information"],
        important_deadlines=deadlines,
        recommended_action=f["recommended_action"],
    )


def generate_brief(tender, client, match, analysis: dict, use_llm: bool = True) -> tuple[dict, str, str]:
    f = fact_sheet(tender, client, match, analysis)
    out, method = None, "template"
    if use_llm and llm.is_configured():
        system = ("You write concise, professional opportunity briefs for ANS, an aerospace & defence consultancy, "
                  "for its client's leadership. Use ONLY the facts provided. Do not invent values, dates or requirements; "
                  "write 'Not specified' where a fact is missing. Never state the client is eligible or qualified unless "
                  "eligibility_status is 'Eligible based on available information'. Keep each paragraph under 70 words.")
        user = "FACTS (JSON):\n" + llm.wrap_untrusted(str(f), "fact sheet built from tender data")
        try:
            out, method = llm.complete_json("brief", system, user, BriefOut)
            joined = " ".join([out.executive_summary, out.why_suitable, out.recommended_action])
            if not _guard(joined, f["eligibility_status_code"]):
                out, method = None, "template (LLM draft rejected: unsupported eligibility claim)"
            else:
                # deterministic sections always come from facts, not the model
                out.key_eligibility_requirements = f["eligibility_facts"]
                out.recommended_action = f["recommended_action"]
        except llm.LLMUnavailable as e:
            method = f"template (LLM unavailable: {str(e)[:60]})"
    if out is None:
        out = template_brief(f)
    sections = out.model_dump()
    sections["source"] = {"bid_no": f["bid_no"], "url": f["source_url"], "data_origin": f["data_origin"]}
    sections["eligibility_status"] = f["eligibility_status"]
    sections["fit_score"] = f["fit_score"]
    return sections, brief_markdown(sections, tender, client), method


def brief_markdown(s: dict, tender, client) -> str:
    def bullets(xs):
        return "\n".join(f"- {x}" for x in xs) or "- Not specified"
    return f"""# Opportunity Brief — {tender.title}

**Client:** {client.name}{' (fictional demo profile)' if client.is_fictional else ''}
**GeM Bid:** {tender.bid_no}  |  **Fit score:** {s['fit_score']:.0f}/100  |  **Eligibility:** {s['eligibility_status']}
**Prepared by:** ANS Tender Intelligence Agent, {now_ist():%d %b %Y %H:%M} IST

## Executive summary
{s['executive_summary']}

## Tender overview
{s['tender_overview']}

## Buyer information
{s['buyer_information']}

## Business opportunity
{s['business_opportunity']}

## Why {client.name} is a suitable match
{s['why_suitable']}

## Key eligibility requirements
{bullets(s['key_eligibility_requirements'])}

## Risks and missing information
{bullets(s['risks_and_missing_information'])}

## Important deadlines
{bullets(s['important_deadlines'])}

## Recommended action
{s['recommended_action']}

## Original tender source
{s['source']['url']} ({'GeM live listing' if s['source']['data_origin'] == 'live_scrape' else 'manually imported genuine record'})
"""


# ── outreach ─────────────────────────────────────────────────────────────────

class DraftOut(BaseModel):
    subject: str = ""
    body: str


EMAIL_LAYOUT = (" Lay the body out as a real email with line breaks (\\n): the greeting on its own line, a blank line, "
                "2-3 short paragraphs separated by blank lines, the tender link on its own line, then the sign-off "
                "lines exactly as given.")
CHANNEL_GUIDE = {
    "email": "A client notification email (120-200 words) with a clear subject line." + EMAIL_LAYOUT,
    "whatsapp": "A short WhatsApp message (max 70 words, no subject, plain text, 1-2 line breaks).",
    "followup": "A polite follow-up email (80-130 words) sent a few days after the first notification, with a subject line."
                + EMAIL_LAYOUT,
}

_ABBREV = re.compile(r"\b(Pvt|Ltd|Co|No|Nos|Dr|Mr|Ms|Mrs|St|approx|e\.g|i\.e|etc|Rs|Inc|Govt|Dept|vs)\.$", re.I)
_LINK_LINE = re.compile(r"\s*((?:Original tender(?: link)?|Tender link|Link)\s*:?\s*https?://\S+|https?://\S+)")


def tidy_email(body: str) -> str:
    """Give a single-block email paragraphs. Whitespace only: no word is added, removed or changed,
    so it is safe on drafts already written. Bodies that already contain line breaks are left alone."""
    text = body.strip()
    if "\n" in text or len(text) < 200:
        return body
    sig = ANS_SIGNATURE.split("\n")[0]
    tail = ""
    i = text.find(sig)
    if i > 0:
        text, tail = text[:i].rstrip(), text[i:].replace(sig + ", ", sig + "\n", 1).replace(sig + " ", sig + "\n", 1)
    m = re.match(r"((?:Dear|Hello|Hi)\b[^,\n]{0,120},)\s*", text)
    head = ""
    if m:
        head, text = m.group(1), text[m.end():]
    closing = ""
    m = re.search(r"\s*((?:Best regards|Warm regards|Kind regards|Regards|Sincerely|Thank you|Thanks)[,.]?)\s*$", text)
    if m:
        closing, text = m.group(1), text[:m.start()]
    links = [l.strip() for l in _LINK_LINE.findall(text)]
    text = _LINK_LINE.sub("", text).strip()
    sentences, cur = [], ""
    for tok in re.split(r"(?<=[.!?])\s+", text):
        cur = f"{cur} {tok}".strip()
        if not _ABBREV.search(cur):
            sentences.append(cur)
            cur = ""
    if cur:
        sentences.append(cur)
    paras, para = [], []
    for snt in sentences:
        para.append(snt)
        if len(para) == 3 or sum(len(x) for x in para) > 320:
            paras.append(" ".join(para))
            para = []
    if para:
        paras.append(" ".join(para))
    blocks = ([head] if head else []) + paras + links + (["\n".join(x for x in (closing, tail) if x)] if (closing or tail) else [])
    return "\n\n".join(blocks)


def template_draft(channel: str, f: dict) -> DraftOut:
    elig = ("Based on the information available, your profile meets the stated eligibility conditions."
            if f["eligibility_status_code"] == "eligible" else
            "A few eligibility points still need to be verified against the bid document before committing.")
    caps = ", ".join(f["matching_capabilities"][:3]) or "your product portfolio"
    days = f" ({f['days_left']} days left)" if f["days_left"] is not None and f["days_left"] >= 0 else ""
    if channel == "whatsapp":
        return DraftOut(body=(f"Hello from ANS. New GeM bid relevant to {f['client_name']}: {f['tender_title'][:80]} "
                              f"({f['bid_no']}), buyer {f['organization'] or f['ministry']}. Closes {f['deadline']}{days}. "
                              f"Fit {f['fit_score']:.0f}/100. {'Eligibility to be verified. ' if f['eligibility_status_code'] != 'eligible' else ''}"
                              f"Shall we prepare the bid? {f['source_url']}"))
    if channel == "followup":
        return DraftOut(subject=f"Follow-up: GeM bid {f['bid_no']} closes {f['deadline']}",
                        body=(f"Dear {f['client_name']} team,\n\nFollowing up on our note about GeM bid {f['bid_no']} "
                              f"({f['tender_title']}). The submission deadline is {f['deadline']}{days}. {elig}\n\n"
                              f"Recommended next step: {f['recommended_action']}\n\nTender link: {f['source_url']}\n\n"
                              f"Regards,\n{ANS_SIGNATURE}"))
    return DraftOut(subject=f"New GeM opportunity for {f['client_name']}: {f['tender_title'][:70]}",
                    body=(f"Dear {f['client_name']} team,\n\nOur tender intelligence agent has identified a GeM bid that aligns "
                          f"with {caps}.\n\nBid: {f['bid_no']} — {f['tender_title']}\nBuyer: {f['buyer']}\n"
                          f"Quantity: {f['quantity']}  |  Estimated value: {f['estimated_value']}\n"
                          f"Bid closes: {f['deadline']}{days}\n\nWhy it fits: fit score {f['fit_score']:.0f}/100. {elig}\n\n"
                          f"Recommended next step: {f['recommended_action']}\n\nOriginal tender: {f['source_url']}\n\n"
                          f"We would be glad to support document preparation and submission.\n\nRegards,\n{ANS_SIGNATURE}"))


def generate_draft(channel: str, tender, client, match, analysis: dict, use_llm: bool = True,
                   variation: int = 0) -> tuple[DraftOut, str]:
    f = fact_sheet(tender, client, match, analysis)
    if use_llm and llm.is_configured():
        system = ("You draft business-development messages from ANS (an Indian aerospace & defence consultancy) to its "
                  "client about a government tender. Use ONLY the facts given. Mention: what the opportunity is, why it "
                  "is relevant to the client, the deadline, the recommended next step, and include the original tender "
                  "link verbatim. Never claim the client is eligible or qualified unless eligibility_status is "
                  "'Eligible based on available information'; otherwise say eligibility needs verification. "
                  f"Sign off as:\n{ANS_SIGNATURE}\nFormat: {CHANNEL_GUIDE[channel]}"
                  + (f" Write a fresh variation #{variation} with different wording." if variation else ""))
        user = "FACTS:\n" + llm.wrap_untrusted(str(f), "fact sheet built from tender data")
        try:
            d, label = llm.complete_json(f"draft_{channel}", system, user, DraftOut, use_cache=variation == 0)
            body_ok = _guard(d.body + " " + d.subject, f["eligibility_status_code"])
            if body_ok:
                if f["source_url"] and f["source_url"] not in d.body:
                    d.body = d.body.rstrip() + f"\n\nOriginal tender: {f['source_url']}"
                if channel == "whatsapp":
                    d.subject = ""
                else:
                    d.body = tidy_email(d.body)
                return d, label
            return template_draft(channel, f), "template (LLM draft rejected: unsupported eligibility claim)"
        except llm.LLMUnavailable as e:
            return template_draft(channel, f), f"template (LLM unavailable: {str(e)[:60]})"
    return template_draft(channel, f), "template"
