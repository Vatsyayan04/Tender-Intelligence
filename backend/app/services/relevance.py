"""Two-stage relevance filtering.

Stage 1 (deterministic, instant): weighted domain vocabulary + buyer organisation
signals. Produces a keyword score and the exact terms that fired.

Stage 2 (contextual): the LLM classifies the tender with a structured output
(sector, subsector, relevance score, reasoning, technologies, products/services).
If the LLM is unavailable the Stage 1 result is kept and the record is labelled
"rules" so nobody mistakes it for an AI judgement.
"""
from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .. import llm

# term -> (weight, sector, subsector)
DOMAIN_TERMS: dict[str, tuple[float, str, str]] = {
    # UAV / drones
    "drone": (3, "Defence", "UAV & Counter-UAS"), "uav": (3, "Defence", "UAV & Counter-UAS"),
    "unmanned aerial": (3, "Defence", "UAV & Counter-UAS"), "quadcopter": (3, "Defence", "UAV & Counter-UAS"),
    "rpas": (3, "Defence", "UAV & Counter-UAS"), "anti drone": (3, "Defence", "UAV & Counter-UAS"),
    "anti-drone": (3, "Defence", "UAV & Counter-UAS"), "counter drone": (3, "Defence", "UAV & Counter-UAS"),
    "loitering munition": (3, "Defence", "UAV & Counter-UAS"), "kamikaze drone": (3, "Defence", "UAV & Counter-UAS"),
    "fpv": (2, "Defence", "UAV & Counter-UAS"), "gimbal": (1.5, "Defence", "UAV & Counter-UAS"),
    # Aerospace / aircraft
    "aircraft": (2.5, "Aerospace", "Aircraft & MRO"), "helicopter": (2.5, "Aerospace", "Aircraft & MRO"),
    "aero engine": (3, "Aerospace", "Aircraft & MRO"), "avionics": (3, "Aerospace", "Avionics"),
    "airframe": (3, "Aerospace", "Aircraft & MRO"), "landing gear": (3, "Aerospace", "Aircraft & MRO"),
    "aerospace": (3, "Aerospace", "Aerospace Components"), "aviation": (1.5, "Aerospace", "Aircraft & MRO"),
    "aeronautical": (2.5, "Aerospace", "Aircraft & MRO"), "flight simulator": (3, "Aerospace", "Training & Simulation"),
    "hydraulic actuator": (2, "Aerospace", "Aerospace Components"), "turbine blade": (2.5, "Aerospace", "Aerospace Components"),
    "mro": (1.5, "Aerospace", "Aircraft & MRO"),
    # Composites / materials
    "carbon fibre": (3, "Aerospace", "Composites & Materials"), "carbon fiber": (3, "Aerospace", "Composites & Materials"),
    "composite": (2, "Aerospace", "Composites & Materials"), "prepreg": (3, "Aerospace", "Composites & Materials"),
    "kevlar": (2.5, "Defence", "Composites & Materials"), "aramid": (2.5, "Defence", "Composites & Materials"),
    "radome": (3, "Aerospace", "Composites & Materials"), "titanium": (1.5, "Aerospace", "Composites & Materials"),
    "ballistic": (2.5, "Defence", "Protection Systems"), "bullet proof": (2.5, "Defence", "Protection Systems"),
    "bulletproof": (2.5, "Defence", "Protection Systems"), "armour": (2, "Defence", "Protection Systems"),
    "armor": (2, "Defence", "Protection Systems"),
    # Defence electronics
    "radar": (3, "Defence", "Defence Electronics"), "electronic warfare": (3, "Defence", "Defence Electronics"),
    "sonar": (3, "Defence", "Naval Systems"), "night vision": (3, "Defence", "Electro-Optics"),
    "thermal imag": (3, "Defence", "Electro-Optics"), "electro optic": (3, "Defence", "Electro-Optics"),
    "electro-optic": (3, "Defence", "Electro-Optics"), "infrared": (1.5, "Defence", "Electro-Optics"),
    "antenna": (2, "Defence", "Defence Electronics"), "rf module": (2.5, "Defence", "Defence Electronics"),
    "transceiver": (2, "Defence", "Defence Electronics"), "jammer": (3, "Defence", "Defence Electronics"),
    "software defined radio": (3, "Defence", "Defence Electronics"), "manpack radio": (3, "Defence", "Defence Electronics"),
    "mil-std": (3, "Defence", "Defence Electronics"), "mil std": (3, "Defence", "Defence Electronics"),
    "jss 55555": (3, "Defence", "Defence Electronics"), "rugged": (1.5, "Defence", "Defence Electronics"),
    "fpga": (2.5, "Defence", "Defence Electronics"), "embedded": (1.5, "Defence", "Defence Electronics"),
    "pcb": (1.5, "Defence", "Defence Electronics"), "printed circuit": (1.5, "Defence", "Defence Electronics"),
    "gyroscope": (2.5, "Aerospace", "Navigation & Guidance"), "inertial navigation": (3, "Aerospace", "Navigation & Guidance"),
    "gnss": (2, "Aerospace", "Navigation & Guidance"), "navic": (2.5, "Space", "Navigation & Guidance"),
    "telemetry": (2, "Aerospace", "Defence Electronics"), "oscilloscope": (1, "Defence", "Test & Measurement"),
    "spectrum analyzer": (1.5, "Defence", "Test & Measurement"), "spectrum analyser": (1.5, "Defence", "Test & Measurement"),
    "signal generator": (1.2, "Defence", "Test & Measurement"),
    # Weapons / munitions / naval / land systems
    "missile": (3, "Defence", "Weapons & Munitions"), "ammunition": (3, "Defence", "Weapons & Munitions"),
    "torpedo": (3, "Defence", "Naval Systems"), "rocket": (2, "Defence", "Weapons & Munitions"),
    "warhead": (3, "Defence", "Weapons & Munitions"), "fuze": (3, "Defence", "Weapons & Munitions"),
    "rifle": (2, "Defence", "Weapons & Munitions"), "weapon": (2, "Defence", "Weapons & Munitions"),
    "submarine": (3, "Defence", "Naval Systems"), "warship": (3, "Defence", "Naval Systems"),
    "tank": (0.8, "Defence", "Land Systems"), "armoured vehicle": (3, "Defence", "Land Systems"),
    "simulator": (1.5, "Defence", "Training & Simulation"), "camouflage": (2, "Defence", "Land Systems"),
    "parachute": (2.5, "Defence", "Aerial Delivery"),
    # Space
    "satellite": (3, "Space", "Satellites & Payloads"), "spacecraft": (3, "Space", "Satellites & Payloads"),
    "launch vehicle": (3, "Space", "Launch Vehicles"), "payload": (1.5, "Space", "Satellites & Payloads"),
    "ground station": (2.5, "Space", "Ground Segment"), "cryogenic": (2, "Space", "Launch Vehicles"),
    "space grade": (3, "Space", "Satellites & Payloads"), "star sensor": (3, "Space", "Satellites & Payloads"),
    # Precision engineering
    "cnc": (1.5, "Aerospace", "Precision Engineering"), "precision machin": (2.5, "Aerospace", "Precision Engineering"),
    "5 axis": (2.5, "Aerospace", "Precision Engineering"), "5-axis": (2.5, "Aerospace", "Precision Engineering"),
    "fabrication": (1, "Aerospace", "Precision Engineering"), "forging": (1.5, "Aerospace", "Precision Engineering"),
    "investment casting": (2, "Aerospace", "Precision Engineering"), "jig": (1, "Aerospace", "Precision Engineering"),
    "fixture": (1, "Aerospace", "Precision Engineering"),
}

ORG_TERMS: dict[str, float] = {
    "ministry of defence": 3, "department of defence production": 3, "department of military affairs": 3,
    "indian army": 3, "indian navy": 3, "indian air force": 3, "air force": 2.5, "army": 1.5, "navy": 2,
    "coast guard": 2.5, "border security force": 1.5, "drdo": 3,
    "defence research": 3, "hindustan aeronautics": 3, "hal ": 1.5, "bharat electronics": 3,
    "bharat dynamics": 3, "mazagon dock": 3, "garden reach": 3, "goa shipyard": 3, "cochin shipyard": 2.5,
    "bharat earth movers": 2, "beml": 2, "munitions india": 3, "armoured vehicles nigam": 3,
    "advanced weapons and equipment": 3, "yantra india": 3, "gliders india": 3, "troop comforts": 1.5,
    "india optel": 3, "indian space research": 3, "isro": 3, "department of space": 3,
    "vikram sarabhai": 3, "satish dhawan": 3, "u r rao satellite": 3, "liquid propulsion": 3,
    "space applications centre": 3, "newspace india": 3, "nsil": 2, "airports authority": 1.5,
    "directorate general of civil aviation": 2, "ordnance": 2.5, "defence": 2,
}

NEGATIVE_TERMS = {
    "housekeeping": -3, "manpower outsourcing": -3, "catering": -3, "stationery": -2, "printer cartridge": -2,
    "toner": -2, "furniture": -2, "office chair": -2, "cleaning": -2, "sanitation": -2, "medical": -1.5,
    "medicine": -2, "pharmaceutical": -2, "vehicle hiring": -2, "taxi": -2, "security manpower": -2,
    "uniform": -1, "ration": -2, "book": -2.5, "books": -2.5, "scale model": -3, "instructional aid": -2,
    "magazine": -2, "novel": -2, "grocery": -2, "hospital": -1.5, "pest control": -2, "gardening": -2,
}

STAGE1_THRESHOLD = 3.0


def _norm(s: str) -> str:
    return " " + re.sub(r"\s+", " ", (s or "").lower()) + " "


def _term_hit(term: str, text: str) -> bool:
    # word-boundary on the left so "mro" does not match "chromium"; stems like "thermal imag" allowed on the right
    return re.search(r"(?<![a-z])" + re.escape(term), text) is not None


def stage1(title: str, items: str, organization: str, ministry: str = "", department: str = "",
           category: str = "") -> dict:
    content = _norm(" ".join([title, items, category]))
    org = _norm(" ".join([organization, ministry, department]))
    hits: list[dict] = []
    score = 0.0
    sectors: dict[tuple[str, str], float] = {}
    for term, (w, sector, sub) in DOMAIN_TERMS.items():
        if _term_hit(term, content):
            hits.append({"term": term, "weight": w, "field": "content"})
            score += w
            sectors[(sector, sub)] = sectors.get((sector, sub), 0) + w
    org_score = 0.0
    for term, w in ORG_TERMS.items():
        if _term_hit(term, org):
            hits.append({"term": term.strip(), "weight": w, "field": "organization"})
            org_score = max(org_score, w)  # organisation is a single signal, not additive
    score += org_score
    for term, w in NEGATIVE_TERMS.items():
        if _term_hit(term, content):
            hits.append({"term": term, "weight": w, "field": "negative"})
            score += w
    best = max(sectors.items(), key=lambda kv: kv[1])[0] if sectors else (
        ("Space" if any(k in org for k in ("space", "isro")) else "Defence") if org_score else ("Other", ""))
    content_score = sum(h["weight"] for h in hits if h["field"] == "content")
    # pass if: strong technical signal, or a defence/space buyer plus at least some technical signal,
    # or a pure defence buyer without negative signals (the LLM decides those)
    neg = sum(h["weight"] for h in hits if h["field"] == "negative")
    passed = score >= STAGE1_THRESHOLD and (content_score > 0 or (org_score >= 2.5 and neg == 0))
    return {"score": round(score, 2), "hits": hits, "pass": bool(passed),
            "sector": best[0], "subsector": best[1]}


SUBSECTORS = [
    "UAV & Counter-UAS", "Aircraft & MRO", "Avionics", "Aerospace Components", "Training & Simulation",
    "Composites & Materials", "Protection Systems", "Defence Electronics", "Electro-Optics", "Naval Systems",
    "Navigation & Guidance", "Test & Measurement", "Weapons & Munitions", "Land Systems", "Aerial Delivery",
    "Satellites & Payloads", "Launch Vehicles", "Ground Segment", "Precision Engineering", "Communications",
    "General",
]
_SUB_HINTS = [
    ("uav", "UAV & Counter-UAS"), ("drone", "UAV & Counter-UAS"), ("unmanned", "UAV & Counter-UAS"),
    ("radar", "Defence Electronics"), ("electronic warfare", "Defence Electronics"), ("electronic", "Defence Electronics"),
    ("communication", "Communications"), ("radio", "Communications"), ("avionic", "Avionics"),
    ("optic", "Electro-Optics"), ("night vision", "Electro-Optics"), ("thermal", "Electro-Optics"),
    ("munition", "Weapons & Munitions"), ("ammunition", "Weapons & Munitions"), ("weapon", "Weapons & Munitions"),
    ("missile", "Weapons & Munitions"), ("naval", "Naval Systems"), ("sonar", "Naval Systems"), ("ship", "Naval Systems"),
    ("simulat", "Training & Simulation"), ("training", "Training & Simulation"), ("composite", "Composites & Materials"),
    ("material", "Composites & Materials"), ("armour", "Protection Systems"), ("ballistic", "Protection Systems"),
    ("protect", "Protection Systems"), ("satellite", "Satellites & Payloads"), ("space", "Satellites & Payloads"),
    ("launch", "Launch Vehicles"), ("ground station", "Ground Segment"), ("navigation", "Navigation & Guidance"),
    ("test", "Test & Measurement"), ("measurement", "Test & Measurement"), ("aircraft", "Aircraft & MRO"),
    ("helicopter", "Aircraft & MRO"), ("mro", "Aircraft & MRO"), ("maintenance", "Aircraft & MRO"),
    ("precision", "Precision Engineering"), ("machin", "Precision Engineering"), ("component", "Aerospace Components"),
    ("vehicle", "Land Systems"), ("land", "Land Systems"), ("parachute", "Aerial Delivery"),
]


def canonical_subsector(raw: str, fallback: str = "General") -> str:
    """Map free-text subsectors to the fixed taxonomy so analytics do not fragment."""
    if raw in SUBSECTORS:
        return raw
    low = (raw or "").lower()
    for hint, sub in _SUB_HINTS:
        if hint in low:
            return sub
    return fallback if fallback in SUBSECTORS else "General"


class RelevanceResult(BaseModel):
    is_relevant: bool
    sector: Literal["Defence", "Aerospace", "Space", "Dual-use", "Not relevant"]
    subsector: str = Field(description="One of: " + ", ".join(SUBSECTORS))
    relevance_score: int = Field(ge=0, le=100)
    reasoning: str = Field(description="2-3 sentences citing words from the tender")
    technologies: list[str] = Field(default_factory=list)
    products_services: list[str] = Field(default_factory=list)

    @field_validator("technologies", "products_services")
    @classmethod
    def _trim(cls, v: list[str]) -> list[str]:
        return [x.strip()[:80] for x in v if x and x.strip()][:8]


SYSTEM = (
    "You are a procurement analyst for ANS, an Indian aerospace & defence consulting firm. "
    "Classify whether a government tender is a genuine business opportunity for companies that "
    "manufacture or engineer aerospace, defence or space products (UAVs, avionics, radar, electronics, "
    "composites, precision components, satellites, munitions, naval systems, simulators, test equipment). "
    "Generic office supplies, housekeeping, catering, civil works, manpower, medical supplies, books and "
    "publications, scale/display models, furniture, generic IT peripherals or vehicles hired for transport are "
    "NOT relevant even if the buyer is a defence organisation. UAV/drone products, drone services and drone "
    "components ARE relevant (Aerospace) whoever the buyer is, because drone makers are aerospace companies. "
    "relevance_score: 80-100 core A&D product; 50-79 A&D-adjacent or dual-use engineering; "
    "20-49 weak link; 0-19 not relevant."
)


CLASSIFIER_VERSION = "2"  # bump when prompts/vocabulary change so tenders are re-classified once


def input_hash(t) -> str:
    return hashlib.sha256("|".join([CLASSIFIER_VERSION, t.title or "", t.items or "", t.organization or "", t.ministry or "",
                                    t.department or "", t.category or ""]).encode()).hexdigest()


def stage2(t, s1: dict) -> tuple[RelevanceResult, str]:
    user = (
        "Classify this tender.\n" + llm.wrap_untrusted(
            f"Title: {t.title}\nItems: {t.items}\nCategory: {t.category}\nBuyer ministry: {t.ministry}\n"
            f"Buyer department: {t.department}\nBuyer organisation: {t.organization}\n"
            f"Quantity: {t.quantity}", "tender listing")
        + f"\nKeyword pre-filter matched: {[h['term'] for h in s1['hits']][:12]}"
    )
    return llm.complete_json("relevance", SYSTEM, user, RelevanceResult)


def rules_result(s1: dict) -> RelevanceResult:
    """Deterministic fallback when no LLM is available. Clearly labelled 'rules'."""
    content_terms = [h["term"] for h in s1["hits"] if h["field"] == "content"]
    org_terms = [h["term"] for h in s1["hits"] if h["field"] == "organization"]
    score = max(0, min(100, int(s1["score"] * 10)))
    return RelevanceResult(
        is_relevant=s1["pass"],
        sector=s1["sector"] if s1["pass"] and s1["sector"] in ("Defence", "Aerospace", "Space") else (
            "Not relevant" if not s1["pass"] else "Dual-use"),
        subsector=s1["subsector"] or "General",
        relevance_score=score,
        reasoning=("Rule-based classification (LLM unavailable). Domain terms matched: "
                   f"{', '.join(content_terms) or 'none'}; buyer signals: {', '.join(org_terms) or 'none'}."),
        technologies=content_terms[:6],
        products_services=[],
    )


def classify(t, use_llm: bool = True) -> dict:
    """Run both stages on a Tender ORM object and write results onto it. Returns a summary."""
    s1 = stage1(t.title, t.items, t.organization, t.ministry, t.department, t.category)
    t.keyword_score = s1["score"]
    t.keyword_hits = s1["hits"]
    t.stage1_pass = s1["pass"]
    method = "rules"
    result: RelevanceResult
    if s1["pass"] and use_llm and llm.is_configured():
        try:
            result, method = stage2(t, s1)
        except llm.LLMUnavailable as e:
            result = rules_result(s1)
            method = f"rules (LLM unavailable: {str(e)[:80]})"
    else:
        result = rules_result(s1)
        if not s1["pass"]:
            result.reasoning = ("Rejected at Stage 1: insufficient aerospace/defence/space signal "
                                f"(score {s1['score']} < {STAGE1_THRESHOLD}).") + (
                f" Matched: {', '.join(h['term'] for h in s1['hits'])}." if s1["hits"] else "")
    # a confirmed non-A&D classification from the LLM overrides the keyword pass; an
    # LLM 'relevant' with very low score is treated as not relevant
    relevant = bool(result.is_relevant and result.relevance_score >= 40 and result.sector != "Not relevant")
    t.is_relevant = relevant
    t.relevance_score = float(result.relevance_score)
    t.sector = result.sector
    t.subsector = canonical_subsector(result.subsector, s1["subsector"] or "General")
    t.relevance_reasoning = result.reasoning
    t.technologies = result.technologies
    t.products_services = result.products_services
    t.relevance_method = method
    t.relevance_input_hash = input_hash(t)
    return {"stage1": s1["pass"], "relevant": relevant, "method": method}
