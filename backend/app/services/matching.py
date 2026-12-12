"""Explainable hybrid tender-to-client matching.

Score = Σ weight_i × component_i, where each component is in [0, 1] and computed
from deterministic rules, optionally blended with an LLM semantic judgement for the
capability component only. Mandatory eligibility is evaluated separately:

  eligible              every mandatory check passed on available evidence
  potentially_eligible  no confirmed failure, but at least one check is unknown
  ineligible            at least one mandatory requirement confirmed unmet

An ineligible match can never be `qualified`, whatever its score.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime

from pydantic import BaseModel, Field

from .. import llm
from ..timeutil import now_ist

DEFAULT_WEIGHTS = {
    "capability": 35, "eligibility": 25, "experience": 15,
    "financial": 10, "geographic": 10, "strategic": 5,
}
QUALIFY_THRESHOLD = 55

STATUS_LABEL = {
    "eligible": "Eligible based on available information",
    "potentially_eligible": "Potentially eligible — verification required",
    "ineligible": "Ineligible based on a confirmed requirement",
}

STRATEGIC_BUYERS = ["drdo", "hindustan aeronautics", "bharat electronics", "isro", "indian space", "army",
                    "navy", "air force", "bharat dynamics", "defence", "coast guard", "munitions india",
                    "mazagon", "shipyard", "ordnance", "department of space"]

STOP = set("and or the of for to in on with a an by from as at is are be supply procurement item items "
           "set sets no nos number type pcs piece pieces unit units system systems equipment services service "
           "various other misc spares spare parts part kit kits".split())

INDIAN_STATES = ["andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat",
                 "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh",
                 "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha", "punjab", "rajasthan",
                 "sikkim", "tamil nadu", "telangana", "tripura", "uttar pradesh", "uttarakhand", "west bengal",
                 "delhi", "jammu", "kashmir", "ladakh", "chandigarh", "puducherry", "andaman"]


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9\-]{2,}", (text or "").lower()) if w not in STOP}


def _phrase_in(phrase: str, text: str) -> bool:
    p = phrase.lower().strip()
    if not p:
        return False
    if p in text:
        return True
    toks = [t for t in _tokens(p)]
    return bool(toks) and sum(1 for t in toks if re.search(r"(?<![a-z])" + re.escape(t[:max(4, len(t) - 2)]), text)) >= max(1, (len(toks) + 1) // 2) and len(toks) <= 3


MATCHER_VERSION = "3"  # bump when eligibility/scoring logic changes so stored pairs are re-evaluated

# (check name, pattern in a verified document finding, terms that show the client holds it)
LICENCE_REQUIREMENTS = [
    ("Defence Industrial Licence", r"defen[cs]e industrial licen[cs]e|\bDIL\b|industries \(development|industrial licen[cs]e",
     ["industrial licen", "dil "]),
    ("Drone Type Certificate", r"type certificate", ["type certificate"]),
    ("ISO 9001", r"iso\s?9001", ["iso 9001", "iso9001"]),
    ("AS9100", r"as\s?9100", ["as9100", "as 9100"]),
    ("CEMILAC approval", r"cemilac", ["cemilac"]),
    ("BIS licence", r"\bBIS licen[cs]e|\bBIS certif", ["bis "]),
]


def _field(analysis: dict, key: str) -> dict:
    v = (analysis or {}).get(key) or {}
    return v if isinstance(v, dict) else {"value": v}


def _num(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _evidence(f: dict) -> str:
    src = f.get("source") or {}
    if isinstance(src, dict) and src.get("document"):
        pg = f" p.{src['page']}" if src.get("page") else ""
        return f"{src['document']}{pg}"
    return ""


# ── eligibility ──────────────────────────────────────────────────────────────

def eligibility_checks(tender, client, analysis: dict) -> list[dict]:
    checks: list[dict] = []
    is_mse = (client.msme_status or "").lower() in ("micro", "small")
    mse_exempt_f = _field(analysis, "mse_exemption")
    startup_exempt_f = _field(analysis, "startup_exemption")
    mse_exempt = str(mse_exempt_f.get("value", "")).lower().startswith("yes")
    startup_exempt = str(startup_exempt_f.get("value", "")).lower().startswith("yes")
    exempt = (is_mse and mse_exempt) or (client.startup_recognised and startup_exempt)
    exempt_reason = ("MSE exemption applies" if is_mse and mse_exempt else
                     "Startup exemption applies" if client.startup_recognised and startup_exempt else "")

    # 1. minimum average annual turnover
    tf = _field(analysis, "min_turnover_lakh")
    req = _num(tf.get("value"))
    if req is None:
        checks.append({"check": "Minimum annual turnover", "status": "unknown", "mandatory": True,
                       "detail": "Turnover requirement not specified in analysed documents" if analysis else
                       "Bid document not analysed — requirement unverified", "evidence": _evidence(tf)})
    elif req == 0:
        checks.append({"check": "Minimum annual turnover", "status": "pass", "mandatory": True,
                       "detail": "No minimum turnover stated (0)", "evidence": _evidence(tf)})
    elif exempt:
        checks.append({"check": "Minimum annual turnover", "status": "pass", "mandatory": True,
                       "detail": f"Requires ₹{req:,.0f} lakh; {exempt_reason}", "evidence": _evidence(tf)})
    elif client.turnover_min_cr is None:
        checks.append({"check": "Minimum annual turnover", "status": "unknown", "mandatory": True,
                       "detail": f"Requires ₹{req:,.0f} lakh; client turnover not on file", "evidence": _evidence(tf)})
    else:
        have_lakh = client.turnover_min_cr * 100
        ok = have_lakh >= req
        checks.append({"check": "Minimum annual turnover", "status": "pass" if ok else "fail", "mandatory": True,
                       "detail": f"Requires ₹{req:,.0f} lakh avg. annual turnover; client minimum ₹{have_lakh:,.0f} lakh",
                       "evidence": _evidence(tf)})

    # 2. years of past experience
    ef = _field(analysis, "experience_years")
    req_y = _num(ef.get("value"))
    if req_y is None:
        checks.append({"check": "Prior experience (years)", "status": "unknown", "mandatory": True,
                       "detail": "Experience requirement not specified" if analysis else
                       "Bid document not analysed — requirement unverified", "evidence": _evidence(ef)})
    elif req_y == 0:
        checks.append({"check": "Prior experience (years)", "status": "pass", "mandatory": True,
                       "detail": "No minimum experience stated", "evidence": _evidence(ef)})
    elif exempt:
        checks.append({"check": "Prior experience (years)", "status": "pass", "mandatory": True,
                       "detail": f"Requires {req_y:g} yrs; {exempt_reason}", "evidence": _evidence(ef)})
    elif client.years_in_operation is None:
        checks.append({"check": "Prior experience (years)", "status": "unknown", "mandatory": True,
                       "detail": f"Requires {req_y:g} yrs; client history not on file", "evidence": _evidence(ef)})
    else:
        ok = client.years_in_operation >= req_y
        checks.append({"check": "Prior experience (years)", "status": "pass" if ok else "fail", "mandatory": True,
                       "detail": f"Requires {req_y:g} yrs of similar supply; client has {client.years_in_operation} yrs in operation",
                       "evidence": _evidence(ef)})

    # 3. certifications / documents demanded from seller
    docs_f = _field(analysis, "documents_required")
    reqs = docs_f.get("value") if isinstance(docs_f.get("value"), list) else []
    certs_l = " ".join(client.certifications or []).lower() + " "
    cert_keywords = {
        "iso 9001": ["iso 9001", "iso9001"], "as9100": ["as9100", "as 9100"], "iso 14001": ["iso 14001"],
        "bis": ["bis "], "oem authori": ["oem"], "cemilac": ["cemilac"], "dgaqa": ["dgaqa"], "nabl": ["nabl"],
    }
    for r in reqs:
        rl = str(r).lower()
        for key, client_terms in cert_keywords.items():
            if key in rl:
                have = any(ct in certs_l for ct in client_terms)
                if key == "oem authori":
                    checks.append({"check": "OEM authorisation", "status": "pass" if have else "unknown",
                                   "mandatory": True,
                                   "detail": "Bid asks for OEM authorisation; " + (
                                       "client is OEM/authorised per profile" if have else
                                       "confirm client is the OEM or holds an authorisation"),
                                   "evidence": _evidence(docs_f)})
                else:
                    checks.append({"check": f"Certification: {key.upper()}", "status": "pass" if have else "fail",
                                   "mandatory": True,
                                   "detail": f"Document list requires '{str(r)[:90]}'; client {'holds' if have else 'does not list'} it",
                                   "evidence": _evidence(docs_f)})

    # 3b. licences / certifications stated in VERIFIED document findings (quote found on the cited page)
    done = {c["check"] for c in checks}
    for name, pattern, client_terms in LICENCE_REQUIREMENTS:
        if name in done or f"Certification: {name.upper()}" in done:
            continue
        claim = next((c for key in ("mandatory_certifications", "eligibility_conditions")
                      for c in (_field(analysis, key).get("value") or [])
                      if isinstance(c, dict) and c.get("status") == "verified"
                      and re.search(pattern, c.get("text", "") + " " + c.get("quote", ""), re.I)), None)
        if not claim:
            continue
        text = f"{claim.get('text', '')} {claim.get('quote', '')}"
        have = any(t in certs_l for t in client_terms)
        if have:
            status, why = "pass", "client profile lists it"
        elif re.search(r"\bor (?:the )?oem\b|\boem of\b", text, re.I):
            status, why = "unknown", "may be met by the OEM of the offered product; confirm"
        elif re.search(r"before (?:placing|issu\w*)|supply order", text, re.I):
            status, why = "unknown", "needed before the supply order, not at bid stage; confirm the client can obtain it"
        else:
            status, why = "fail", "client profile does not list it"
        checks.append({"check": name, "status": status, "mandatory": True,
                       "detail": f"Bid states: “{claim.get('text', '')[:140]}” — {why}",
                       "evidence": _evidence(claim)})

    # 4. Make in India / local content (Class-I / Class-II)
    mii = _field(analysis, "make_in_india")
    if str(mii.get("value", "")).lower().startswith("yes"):
        lc = client.make_in_india_local_content_pct
        if lc is None:
            checks.append({"check": "Make in India local content", "status": "unknown", "mandatory": False,
                           "detail": "MII purchase preference applies; client local content not on file",
                           "evidence": _evidence(mii)})
        else:
            checks.append({"check": "Make in India local content", "status": "pass" if lc >= 50 else "unknown",
                           "mandatory": False,
                           "detail": f"MII preference applies; client declares {lc:.0f}% local content "
                                     f"({'Class-I' if lc >= 50 else 'Class-II' if lc >= 20 else 'Non-local'})",
                           "evidence": _evidence(mii)})

    # 5. deadline
    if tender.deadline:
        open_ = tender.deadline > now_ist()
        checks.append({"check": "Bid submission window", "status": "pass" if open_ else "fail", "mandatory": True,
                       "detail": f"Bid end {tender.deadline:%d %b %Y %H:%M}" + ("" if open_ else " — deadline passed"),
                       "evidence": "GeM listing"})
    else:
        checks.append({"check": "Bid submission window", "status": "unknown", "mandatory": True,
                       "detail": "Submission deadline not specified", "evidence": ""})
    return checks


def eligibility_status(checks: list[dict]) -> str:
    mand = [c for c in checks if c.get("mandatory")]
    if any(c["status"] == "fail" for c in mand):
        return "ineligible"
    if any(c["status"] == "unknown" for c in checks):
        return "potentially_eligible"
    return "eligible"


# ── components ───────────────────────────────────────────────────────────────

def _tender_text(tender, analysis: dict) -> str:
    parts = [tender.title, tender.items, tender.category, " ".join(tender.technologies or []),
             " ".join(tender.products_services or [])]
    for k in ("technical_specifications", "procurement_requirements"):
        v = _field(analysis, k).get("value")
        if isinstance(v, list):
            parts.extend(str(x) for x in v)
        elif v:
            parts.append(str(v))
    return " ".join(p for p in parts if p).lower()


def capability_rules(tender, client, analysis: dict) -> tuple[float, list[str]]:
    text = _tender_text(tender, analysis)
    phrases = list(dict.fromkeys((client.keywords or []) + (client.products_services or []) +
                                 (client.technical_specializations or []) + (client.manufacturing_capabilities or [])))
    matched = [p for p in phrases if _phrase_in(p, text)]
    # also: tender technologies found in client profile text
    ctext = " ".join(phrases + [client.sector or "", client.description or ""]).lower()
    techs = [t for t in (tender.technologies or []) + [h["term"] for h in (tender.keyword_hits or []) if h.get("field") == "content"]
             if t and _phrase_in(t, ctext)]
    techs = list(dict.fromkeys(techs))
    raw = 0.18 * len(matched) + 0.15 * len(techs)
    return min(1.0, raw), list(dict.fromkeys(matched + [f"{t} (tender term)" for t in techs]))[:10]


class CapabilityJudgement(BaseModel):
    capability_fit: int = Field(ge=0, le=100, description="How well the client's products/capabilities can deliver what is being procured")
    matching_capabilities: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    explanation: str


def capability_llm(tender, client, analysis: dict) -> tuple[CapabilityJudgement, str]:
    specs = _field(analysis, "technical_specifications").get("value") or []
    system = ("You assess whether a supplier can deliver what a government tender procures. Judge only "
              "product/technical capability (not eligibility or finances). Be conservative: score 70+ only if "
              "the client clearly makes or engineers the procured item; 30-69 adjacent capability; <30 unrelated.")
    user = (llm.wrap_untrusted(f"Tender title: {tender.title}\nItems: {tender.items}\nCategory: {tender.category}\n"
                               f"Specs: {json.dumps(specs)[:1500]}", "tender")
            + f"\n\nSupplier profile (trusted, internal):\nSector: {client.sector}\nProducts: {client.products_services}\n"
              f"Capabilities: {client.manufacturing_capabilities}\nSpecialisations: {client.technical_specializations}")
    return llm.complete_json("capability", system, user, CapabilityJudgement)


def experience_component(tender, client, analysis: dict) -> tuple[float, list[str]]:
    text = _tender_text(tender, analysis)
    buyer = " ".join([tender.organization, tender.ministry, tender.department]).lower()
    ev, score = [], 0.0
    for proj in client.previous_projects or []:
        pl = str(proj).lower()
        overlap = _tokens(pl) & _tokens(text)
        buyer_overlap = [b for b in STRATEGIC_BUYERS if b in pl and b in buyer]
        if len(overlap) >= 2:
            score += 0.35
            ev.append(f"Similar scope: '{proj}'")
        if buyer_overlap:
            score += 0.25
            ev.append(f"Prior work with same buyer type ({buyer_overlap[0]}): '{proj}'")
    yrs = client.years_in_operation or 0
    score += min(0.3, yrs / 30)
    return min(1.0, score), ev[:5]


def financial_component(tender, client, analysis: dict) -> tuple[float, str]:
    value_lakh = None
    if tender.estimated_value:
        value_lakh = tender.estimated_value / 1e5
    emd = _num(_field(analysis, "emd_amount").get("value"))
    lo, hi = client.preferred_contract_min_lakh, client.preferred_contract_max_lakh
    if value_lakh is None:
        note = "Estimated value not published; capacity assumed moderate"
        s = 0.5
        if emd and client.turnover_min_cr:
            # EMD on GeM is typically ~2-5% of value; implied value check
            implied = emd / 1e5 / 0.03
            s = 0.7 if implied <= (client.turnover_min_cr * 100) else 0.3
            note = f"Value not published; EMD ₹{emd:,.0f} implies roughly ₹{implied:,.0f} lakh order"
        return s, note
    in_range = (lo is None or value_lakh >= lo * 0.5) and (hi is None or value_lakh <= hi * 1.5)
    cap = client.turnover_min_cr * 100 if client.turnover_min_cr else None
    s = 0.6 + (0.3 if in_range else -0.3) + (0.1 if cap and value_lakh <= cap * 0.5 else -0.2 if cap and value_lakh > cap else 0)
    return max(0.0, min(1.0, s)), f"Estimated value ₹{value_lakh:,.1f} lakh vs preferred ₹{lo or 0:g}–{hi or 0:g} lakh"


def geographic_component(tender, client, analysis: dict) -> tuple[float, str]:
    cov = [c.lower() for c in client.geographic_coverage or []]
    loc = (tender.location or "") + " " + str(_field(analysis, "delivery_locations").get("value") or "")
    loc_l = loc.lower()
    if any("pan" in c and "india" in c for c in cov):
        return 1.0, "Client delivers pan-India"
    states = [s for s in INDIAN_STATES if s in loc_l]
    if not states:
        return 0.6, "Consignee location not specified — delivery feasibility to verify"
    hit = [s for s in states if any(s in c for c in cov)]
    return (1.0 if hit else 0.35), (f"Delivery to {', '.join(states)}; client covers {', '.join(hit)}" if hit
                                    else f"Delivery to {', '.join(states)} outside stated coverage")


def strategic_component(tender, client) -> tuple[float, str]:
    buyer = " ".join([tender.organization, tender.ministry, tender.department]).lower()
    s = 0.0
    notes = []
    if any(b in buyer for b in STRATEGIC_BUYERS):
        s += 0.5
        notes.append("strategic A&D buyer")
    if tender.sector and tender.sector.lower() in (client.sector or "").lower():
        s += 0.2
        notes.append(f"{tender.sector} sector alignment")
    s += 0.3 * min(1.0, (tender.relevance_score or 0) / 100)
    return min(1.0, s), ", ".join(notes) or "limited strategic signal"


def input_hash(tender, client, analysis: dict, weights: dict) -> str:
    blob = json.dumps({"v": MATCHER_VERSION, "t": [tender.title, tender.items, tender.deadline.isoformat() if tender.deadline else None,
                             tender.estimated_value, tender.relevance_score, tender.location],
                       "c": [client.updated_at.isoformat() if client.updated_at else None, client.id],
                       "a": analysis, "w": weights}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def evaluate(tender, client, analysis: dict | None, weights: dict | None = None, use_llm: bool = True) -> dict:
    analysis = analysis or {}
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    total_w = sum(w.values()) or 1

    cap_rule, cap_matches = capability_rules(tender, client, analysis)
    cap = cap_rule
    method = "rules"
    gaps: list[str] = []
    cap_note = f"Lexical capability overlap {cap_rule:.0%}"
    if use_llm and llm.is_configured() and (cap_rule > 0 or (tender.relevance_score or 0) >= 50):
        try:
            j, label = capability_llm(tender, client, analysis)
            cap = 0.5 * cap_rule + 0.5 * (j.capability_fit / 100)
            cap_matches = list(dict.fromkeys(cap_matches + j.matching_capabilities))[:10]
            gaps = j.gaps[:5]
            cap_note = f"Lexical overlap {cap_rule:.0%} blended with semantic assessment {j.capability_fit}%: {j.explanation}"
            method = f"rules+{label}"
        except llm.LLMUnavailable as e:
            method = f"rules (LLM unavailable: {str(e)[:60]})"

    checks = eligibility_checks(tender, client, analysis)
    status = eligibility_status(checks)
    elig = (sum({"pass": 1.0, "unknown": 0.5, "fail": 0.0}[c["status"]] for c in checks) / len(checks)) if checks else 0.5
    exp, exp_ev = experience_component(tender, client, analysis)
    fin, fin_note = financial_component(tender, client, analysis)
    geo, geo_note = geographic_component(tender, client, analysis)
    strat, strat_note = strategic_component(tender, client)

    comps = {"capability": cap, "eligibility": elig, "experience": exp, "financial": fin,
             "geographic": geo, "strategic": strat}
    notes = {"capability": cap_note, "eligibility": STATUS_LABEL[status],
             "experience": "; ".join(exp_ev) or f"{client.years_in_operation or 'Unknown'} years in operation; no directly similar project on file",
             "financial": fin_note, "geographic": geo_note, "strategic": strat_note}
    breakdown = {k: {"weight": w[k], "score": round(v, 3), "points": round(w[k] * v * 100 / total_w, 1),
                     "note": notes[k]} for k, v in comps.items()}
    fit = round(sum(b["points"] for b in breakdown.values()), 1)

    expired = bool(tender.deadline and tender.deadline < now_ist())
    qualified = status != "ineligible" and fit >= QUALIFY_THRESHOLD and not expired

    missing = [f"{c['check']}: {c['detail']}" for c in checks if c["status"] != "pass"] + [f"Capability gap: {g}" for g in gaps]
    risks = []
    if not analysis:
        risks.append("Bid document not analysed — eligibility based on listing metadata only")
    if any(c["status"] == "unknown" for c in checks):
        risks.append("One or more eligibility conditions require verification against the bid document")
    if tender.deadline and not expired and (tender.deadline - now_ist()).days < 5:
        risks.append(f"Tight timeline: bid closes in {(tender.deadline - now_ist()).days} day(s)")
    if _field(analysis, "emd_required").get("value") == "Yes":
        risks.append("EMD payable" + (" (MSE may claim exemption)" if (client.msme_status or '').lower() in ("micro", "small") else ""))
    if cap < 0.3:
        risks.append("Weak product/capability alignment")

    evidence = [{"claim": c["check"], "detail": c["detail"], "source": c["evidence"]} for c in checks if c.get("evidence")]
    evidence.append({"claim": "Tender listing", "detail": tender.title[:140], "source": tender.source_url})

    if status == "ineligible":
        failed = [c["check"] for c in checks if c["status"] == "fail" and c.get("mandatory")]
        action = f"Do not pursue as qualified: confirmed unmet requirement ({', '.join(failed)}). Consider a consortium/OEM partner if strategic."
    elif expired:
        action = "Bid closed — archive and monitor for re-tender or award details."
    elif qualified and status == "eligible":
        action = "Notify client and prepare bid: compile seller documents and confirm EMD/ePBG arrangements."
    elif qualified:
        action = "Notify client with caveats; verify open eligibility items against the bid document before committing."
    elif fit >= 40:
        action = "Monitor: partial fit. Share as an FYI only if the client is expanding into this product line."
    else:
        action = "No action: low fit."

    reasoning = (f"{client.name} scores {fit}/100 for this tender. Capability {cap:.0%}, eligibility "
                 f"{STATUS_LABEL[status].lower()}. " + ("Matching capabilities: " + ", ".join(cap_matches[:4]) + "." if cap_matches else "No direct capability overlap found."))
    return {
        "fit_score": fit, "eligibility_status": status, "qualified": qualified, "breakdown": breakdown,
        "eligibility_checks": checks, "matching_capabilities": cap_matches, "missing_requirements": missing[:10],
        "risks": risks, "evidence": evidence, "recommended_action": action, "reasoning": reasoning,
        "method": method, "weights": w,
    }
