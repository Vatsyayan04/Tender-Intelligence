from datetime import timedelta
from types import SimpleNamespace

from app.services import matching as M
from app.services import relevance as R
from app.services.briefs import _guard
from app.timeutil import now_ist


def tender(**kw):
    base = dict(title="Surveillance Drone / Unmanned Aerial Vehicle (V2)", items="Surveillance Drone", category="",
                organization="Indian Army", ministry="Ministry of Defence", department="Department of Military Affairs",
                technologies=["drone"], products_services=[], keyword_hits=[{"term": "drone", "field": "content", "weight": 3}],
                deadline=now_ist() + timedelta(days=10), estimated_value=None, relevance_score=90, sector="Defence",
                location="Udhampur", source_url="https://bidplus.gem.gov.in/showbidDocument/1", quantity="2")
    base.update(kw)
    return SimpleNamespace(**base)


def client(**kw):
    base = dict(id=1, name="Demo UAV Co", sector="Defence — UAV", description="drones", keywords=["drone", "uav"],
                products_services=["Surveillance drones"], manufacturing_capabilities=[], technical_specializations=[],
                certifications=["ISO 9001:2015"], turnover_min_cr=12.0, years_in_operation=6, msme_status="Small",
                startup_recognised=False, make_in_india_local_content_pct=65, previous_projects=["Drones for Indian Army"],
                geographic_coverage=["Pan-India"], preferred_contract_min_lakh=5, preferred_contract_max_lakh=800, updated_at=None)
    base.update(kw)
    return SimpleNamespace(**base)


def f(value, page=1):
    return {"value": value, "status": "extracted", "source": {"document": "bid.pdf", "page": page}}


# ── relevance ────────────────────────────────────────────────────────────────

def test_stage1_accepts_defence_uav():
    s = R.stage1("Surveillance Drone / Unmanned Aerial Vehicle", "", "Department of Military Affairs", "Ministry of Defence")
    assert s["pass"] and s["sector"] == "Defence"


def test_stage1_rejects_office_supplies_even_from_defence_buyer():
    s = R.stage1("JK A4 Paper 70 GSM, Register 160 Pages, stationery", "", "Department of Military Affairs", "Ministry of Defence")
    assert not s["pass"]


def test_stage1_rejects_housekeeping():
    s = R.stage1("Housekeeping services manpower outsourcing", "", "Indian Army", "Ministry of Defence")
    assert not s["pass"]


def test_stage1_word_boundaries():
    # "mro" must not match inside "chromium"
    s = R.stage1("Chromium plated taps", "", "Municipal Corporation")
    assert not any(h["term"] == "mro" for h in s["hits"])


def test_rules_fallback_is_labelled():
    t = SimpleNamespace(title="Radar signal simulator", items="", organization="Indian Air Force", ministry="Ministry of Defence",
                        department="", category="")
    out = R.classify(t, use_llm=False)
    assert out["method"] == "rules" and t.relevance_method == "rules" and t.is_relevant


# ── matching & eligibility ───────────────────────────────────────────────────

def test_confirmed_turnover_failure_blocks_qualification():
    analysis = {"min_turnover_lakh": f(5000.0), "experience_years": f(3.0), "mse_exemption": f("No")}
    res = M.evaluate(tender(), client(turnover_min_cr=12.0), analysis, use_llm=False)
    assert res["eligibility_status"] == "ineligible"
    assert res["qualified"] is False
    assert "Do not pursue" in res["recommended_action"]


def test_high_fit_never_overrides_ineligibility():
    analysis = {"min_turnover_lakh": f(5000.0), "mse_exemption": f("No"), "experience_years": f(0.0)}
    res = M.evaluate(tender(), client(), analysis, weights={"capability": 100, "eligibility": 0, "experience": 0,
                                                            "financial": 0, "geographic": 0, "strategic": 0}, use_llm=False)
    assert res["eligibility_status"] == "ineligible" and not res["qualified"]


def test_unknown_requirements_are_not_treated_as_eligible():
    res = M.evaluate(tender(), client(), {}, use_llm=False)  # no document analysis
    assert res["eligibility_status"] == "potentially_eligible"
    assert any(c["status"] == "unknown" for c in res["eligibility_checks"])
    assert any("not analysed" in r for r in res["risks"])


def test_mse_exemption_satisfies_turnover_and_experience():
    analysis = {"min_turnover_lakh": f(5000.0), "experience_years": f(10.0), "mse_exemption": f("Yes | Complete"),
                "make_in_india": f("No"), "documents_required": f(["Experience Criteria"])}
    res = M.evaluate(tender(), client(msme_status="Small"), analysis, use_llm=False)
    assert res["eligibility_status"] == "eligible"
    assert res["qualified"]


def test_expired_tender_is_not_qualified():
    analysis = {"min_turnover_lakh": f(0.0), "experience_years": f(0.0)}
    res = M.evaluate(tender(deadline=now_ist() - timedelta(days=1)), client(), analysis, use_llm=False)
    assert not res["qualified"]


def test_missing_certification_is_confirmed_failure():
    analysis = {"min_turnover_lakh": f(0.0), "experience_years": f(0.0), "documents_required": f(["AS9100 certificate"])}
    res = M.evaluate(tender(), client(certifications=["ISO 9001:2015"]), analysis, use_llm=False)
    assert res["eligibility_status"] == "ineligible"


def test_score_breakdown_is_explainable_and_weighted():
    res = M.evaluate(tender(), client(), {}, use_llm=False)
    b = res["breakdown"]
    assert set(b) == set(M.DEFAULT_WEIGHTS)
    assert abs(sum(x["points"] for x in b.values()) - res["fit_score"]) < 0.5
    assert all(x["note"] for x in b.values())
    assert b["capability"]["weight"] == 35 and b["eligibility"]["weight"] == 25


def test_weights_are_configurable():
    a = M.evaluate(tender(), client(), {}, use_llm=False)
    b = M.evaluate(tender(), client(), {}, weights={**M.DEFAULT_WEIGHTS, "capability": 0, "strategic": 60}, use_llm=False)
    assert a["fit_score"] != b["fit_score"]


def test_unrelated_client_scores_low():
    res = M.evaluate(tender(), client(keywords=["toner"], products_services=["Printer cartridges"], previous_projects=[]), {}, use_llm=False)
    assert res["breakdown"]["capability"]["score"] < 0.3


# ── outreach guard ───────────────────────────────────────────────────────────

def test_eligibility_claim_guard():
    assert not _guard("Good news: you are eligible for this bid.", "potentially_eligible")
    assert not _guard("Your company meets all the eligibility requirements.", "potentially_eligible")
    assert _guard("Eligibility needs to be verified before bidding.", "potentially_eligible")
    assert _guard("You are eligible based on available information.", "eligible")


def test_stage1_rejects_books_and_scale_models():
    assert not R.stage1("Books: 1962 war history, Drone warfare book", "", "Indian Army", "Ministry of Defence")["pass"]
    assert not R.stage1("Handcrafted MH-60R Helicopter Scale Model as an Instructional Aid", "", "Indian Navy", "Ministry of Defence")["pass"]


def test_subsector_taxonomy_is_canonical():
    assert R.canonical_subsector("Radar & Electronic Warfare Systems") == "Defence Electronics"
    assert R.canonical_subsector("Satellites & Navigation Systems") == "Satellites & Payloads"
    assert R.canonical_subsector("UAV & Counter-UAS") == "UAV & Counter-UAS"
    assert R.canonical_subsector("Something odd") == "General"


def claims(*items, status="verified"):
    return {"value": [{"text": t, "quote": t, "status": status, "source": {"document": "bid.pdf", "page": 3}} for t in items]}


def _check(res, name):
    return next(c for c in res["eligibility_checks"] if c["check"] == name)


def test_verified_licence_requirement_missing_from_profile_blocks():
    a = {"min_turnover_lakh": f(0.0), "experience_years": f(0.0),
         "mandatory_certifications": claims("The bidder shall possess a valid Defence Industrial License (DIL).")}
    res = M.evaluate(tender(), client(), a, use_llm=False)
    chk = _check(res, "Defence Industrial Licence")
    assert chk["status"] == "fail" and chk["evidence"] == "bid.pdf p.3"
    assert res["eligibility_status"] == "ineligible" and not res["qualified"]


def test_licence_held_by_client_passes():
    a = {"mandatory_certifications": claims("Catalogs must carry a valid Type Certificate as per Drone Rules, 2021.")}
    res = M.evaluate(tender(), client(certifications=["DGCA Type Certificate (Small category)"]), a, use_llm=False)
    assert _check(res, "Drone Type Certificate")["status"] == "pass"


def test_requirement_the_oem_may_meet_or_needed_later_is_unknown_not_fail():
    a = {"mandatory_certifications": claims("The bidder or the OEM of the offered products must have AS9100 certification.",
                                            "DIL licence through DPIIT is mandatory before placing Supply Order.")}
    res = M.evaluate(tender(), client(certifications=["ISO 9001:2015"]), a, use_llm=False)
    assert _check(res, "AS9100")["status"] == "unknown"
    assert _check(res, "Defence Industrial Licence")["status"] == "unknown"
    assert res["eligibility_status"] != "ineligible"


def test_unverified_findings_never_decide_eligibility():
    a = {"mandatory_certifications": claims("The bidder shall possess a Defence Industrial License.", status="requires_verification")}
    res = M.evaluate(tender(), client(), a, use_llm=False)
    assert not any(c["check"] == "Defence Industrial Licence" for c in res["eligibility_checks"])


def test_tidy_email_adds_paragraphs_without_changing_words():
    import re
    from app.services.briefs import tidy_email
    block = ("Dear Kavachit Advanced Composites Ltd. Team, ANS has identified a GeM bid for armour panels issued by "
             "the Indian Army. It is relevant because Kavachit Pvt. Ltd. makes composite armour. The deadline is "
             "19 Dec 2026, 12:00 PM IST. Eligibility needs verification against the bid document. Our recommended "
             "next step is to review the ATC. Original tender: https://bidplus.gem.gov.in/showbidDocument/1 "
             "Business Development Team, ANS — Aerospace & Defence Consulting")
    out = tidy_email(block)
    assert out.startswith("Dear Kavachit Advanced Composites Ltd. Team,\n\n")
    assert "\nOriginal tender: https://bidplus.gem.gov.in/showbidDocument/1\n" in out
    assert out.endswith("Business Development Team\nANS — Aerospace & Defence Consulting")
    assert "Kavachit Pvt. Ltd. makes" in out                        # abbreviations are not sentence breaks
    norm = lambda s: re.sub(r"\s+", " ", s.replace("Development Team, ANS", "Development Team ANS")).strip()
    assert norm(out) == norm(block)                                 # whitespace only
    already = "Dear team,\n\nShort note.\n\nRegards"
    assert tidy_email(already) == already
