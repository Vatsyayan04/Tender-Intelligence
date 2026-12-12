"""End-to-end workflow through the HTTP API using a genuine GeM bid document
(imported via the manual fallback, so the test needs no network)."""
from datetime import datetime, timedelta

import pytest

from conftest import FIXTURES


@pytest.fixture(scope="module")
def imported(client):
    with open(FIXTURES / "GeM-Bidding-10186132.pdf", "rb") as fh:
        r = client.post("/api/import/pdf", files={"file": ("GeM-Bidding-10186132.pdf", fh, "application/pdf")},
                        data={"source_url": "https://bidplus.gem.gov.in/showbidDocument/10186132"})
    assert r.status_code == 200, r.text
    body = r.json()
    # the fixture's original deadline has passed; extend it so the workflow can be exercised
    from app.db import SessionLocal
    from app.models import Tender
    with SessionLocal() as db:
        t = db.get(Tender, body["tender_id"])
        t.deadline, t.status = datetime.now() + timedelta(days=9), "open"
        db.commit()
    return body


def test_seeded_fictional_clients(client):
    cs = client.get("/api/clients").json()
    assert len(cs) == 4 and all(c["is_fictional"] for c in cs)


def test_pdf_import_is_labelled_and_sourced(client, imported):
    assert imported["bid_no"] == "GEM/2026/B/8291557"
    t = client.get(f"/api/tenders/{imported['tender_id']}").json()
    assert t["data_origin"] == "manual_import"
    assert t["source_url"] == "https://bidplus.gem.gov.in/showbidDocument/10186132"
    assert t["organization"] == "Indian Army"
    assert t["estimated_value"] == 100000.0 and "p.2" in t["estimated_value_source"]
    assert t["analysis"]["experience_years"]["value"] == 3.0
    assert t["is_relevant"] is True


def test_non_gem_pdf_rejected(client):
    r = client.post("/api/import/pdf", files={"file": ("x.pdf", b"%PDF-1.4 nothing here", "application/pdf")})
    assert r.status_code == 400


def test_matching_brief_and_outreach_flow(client, imported):
    cs = client.get("/api/clients").json()
    uav = next(c for c in cs if "Unmanned" in c["name"])
    assert client.post(f"/api/clients/{uav['id']}/rematch?use_llm=false").status_code == 200
    ms = client.get(f"/api/matches?client_id={uav['id']}").json()
    m = next(x for x in ms if x["tender_id"] == imported["tender_id"])
    detail = client.get(f"/api/matches/{m['id']}").json()
    assert set(detail["breakdown"]) == {"capability", "eligibility", "experience", "financial", "geographic", "strategic"}
    assert detail["eligibility_status"] in ("eligible", "potentially_eligible")
    assert any(e["source"] for e in detail["evidence"])

    b = client.post(f"/api/matches/{m['id']}/brief").json()["brief"]
    assert "GEM/2026/B/8291557" in b["markdown"]
    assert "https://bidplus.gem.gov.in/showbidDocument/10186132" in b["markdown"]
    assert b["method"].startswith("template")  # LLM disabled in tests -> labelled template
    exp = client.get(f"/api/matches/{m['id']}/brief/export")
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]

    d = client.post(f"/api/matches/{m['id']}/drafts").json()["drafts"]
    assert {x["channel"] for x in d} == {"email", "whatsapp", "followup"}
    for x in d:
        assert "https://bidplus.gem.gov.in/showbidDocument/10186132" in x["body"]
        assert x["status"] == "pending"

    email = next(x for x in d if x["channel"] == "email")
    wa = next(x for x in d if x["channel"] == "whatsapp")
    e2 = client.put(f"/api/drafts/{email['id']}", json={"body": email["body"] + "\nEdited by BD lead."}).json()
    assert e2["edited"] and e2["version"] == 2
    assert client.post(f"/api/drafts/{email['id']}/approve", json={}).json()["status"] == "approved"
    assert client.post(f"/api/drafts/{wa['id']}/reject", json={}).json()["status"] == "rejected"
    # states persist
    drafts = {x["id"]: x for x in client.get("/api/drafts").json()["items"]}
    assert drafts[email["id"]]["status"] == "approved" and "Edited by BD lead." in drafts[email["id"]]["body"]
    assert drafts[wa["id"]]["status"] == "rejected"
    # approved drafts are locked against edits
    assert client.put(f"/api/drafts/{email['id']}", json={"body": "x"}).status_code == 409
    regen = client.post(f"/api/drafts/{wa['id']}/regenerate").json()
    assert regen["status"] == "pending" and regen["version"] > 1


def test_client_crud_and_edit_rescoring(client, imported):
    r = client.post("/api/clients", json={"name": "Test Radar Co", "keywords": ["radar"], "turnover_min_cr": 1,
                                          "msme_status": "Micro", "is_fictional": True})
    assert r.status_code == 201
    cid = r.json()["id"]
    upd = client.put(f"/api/clients/{cid}", json={**r.json(), "name": "Test Drone Co", "keywords": ["drone", "unmanned aerial"]})
    assert upd.json()["name"] == "Test Drone Co"
    ms = client.get(f"/api/matches?client_id={cid}").json()
    assert any(m["tender_id"] == imported["tender_id"] for m in ms)
    assert client.delete(f"/api/clients/{cid}").status_code == 200
    assert client.get(f"/api/clients/{cid}").status_code == 404


def test_ineligible_match_blocks_brief(client, imported):
    r = client.post("/api/clients", json={"name": "Too New Co", "keywords": ["drone"], "years_in_operation": 1,
                                          "turnover_min_cr": 0.1, "msme_status": "Not MSME", "is_fictional": True})
    cid = r.json()["id"]
    m = next(x for x in client.get(f"/api/matches?client_id={cid}").json() if x["tender_id"] == imported["tender_id"])
    assert m["eligibility_status"] == "ineligible" and not m["qualified"]
    assert client.post(f"/api/matches/{m['id']}/brief").status_code == 400
    assert client.post(f"/api/matches/{m['id']}/drafts").status_code == 400
    client.delete(f"/api/clients/{cid}")


def test_deadlines_and_digest(client, imported):
    dl = client.get("/api/deadlines?days=30").json()
    row = next(x for x in dl if x["id"] == imported["tender_id"])
    assert row["urgency"] in ("medium", "high")
    dg = client.post("/api/digest").json()
    assert "Morning Digest" in dg["markdown"]
    assert client.get(f"/api/digest/{dg['id']}/export").status_code == 200


def test_csv_import_validation(client):
    bad = client.post("/api/import/csv", files={"file": ("t.csv", b"title\nX\n", "text/csv")})
    assert bad.status_code == 400
    ok = client.post("/api/import/csv", files={"file": ("t.csv",
        b"bid_no,title,source_url,organization,deadline\nCPPP-TEST-1,Radar spares,https://eprocure.gov.in/x,DRDO,31-12-2099\n"
        b"NOURL-1,Something,,X,\n", "text/csv")}).json()
    assert ok["created"] == 1 and len(ok["errors"]) == 1
    t = client.get("/api/tenders?q=CPPP-TEST-1&relevance=all&status=all").json()["items"][0]
    assert t["data_origin"] == "manual_import" and t["source_url"] == "https://eprocure.gov.in/x"


def test_pipeline_survives_gem_outage(client, monkeypatch):
    """A failing source must not crash the run; stored data stays available."""
    from app.agent import orchestrator

    opens = []

    class Down:
        def __init__(self, *a, **k): pass
        def open(self):
            opens.append(1)
            raise RuntimeError("simulated GeM outage")
        def close(self): pass
    monkeypatch.setattr(orchestrator, "GeMConnector", Down)
    before = client.get("/api/tenders?relevance=all&status=all").json()["total"]
    rid = orchestrator.start_run("test", {"use_llm": True}, background=False)
    run = client.get(f"/api/agent/runs/{rid}").json()
    assert run["status"] in ("completed", "completed_with_errors")
    assert run["steps"]["discover"]["status"] == "failed"
    assert all(run["steps"][s]["status"] == "completed" for s in ("filter", "documents", "match", "brief", "outreach", "track"))
    assert client.get("/api/tenders?relevance=all&status=all").json()["total"] == before
    src = next(s for s in client.get("/api/sources").json() if s["key"] == "gem")
    assert src["status"] == "down" and "simulated GeM outage" in src["last_error"]
    assert client.get("/api/overview").status_code == 200
    assert len(opens) == 1          # later steps do not retry a portal that is already known to be down


def test_settings_weights_validation(client):
    s = client.get("/api/settings").json()
    assert "key" not in str(s["llm"]).lower() or "api key" in str(s["llm"]).lower()  # no secrets exposed
    assert client.put("/api/settings", json={"match_weights": {"capability": -5}}).status_code == 400
    r = client.put("/api/settings", json={"match_weights": {**s["match_weights"], "capability": 40}})
    assert r.json()["match_weights"]["capability"] == 40


def test_document_question_needs_the_model(client, imported):
    t = client.get(f"/api/tenders/{imported['tender_id']}").json()
    doc_id = t["documents"][0]["id"]
    assert client.post(f"/api/documents/{doc_id}/ask", json={"question": ""}).status_code == 400
    r = client.post(f"/api/documents/{doc_id}/ask", json={"question": "What experience is required?"})
    assert r.status_code == 503 and "never produced without it" in r.json()["detail"]   # LLM disabled in tests


def test_closed_bid_blocks_approval_and_withdraws_pending_drafts(client, imported):
    from app.agent.orchestrator import withdraw_stale_drafts
    from app.db import SessionLocal
    from app.models import Tender
    cs = client.get("/api/clients").json()
    uav = next(c for c in cs if "Unmanned" in c["name"])
    client.post(f"/api/clients/{uav['id']}/rematch?use_llm=false")
    m = next(x for x in client.get(f"/api/matches?client_id={uav['id']}").json() if x["tender_id"] == imported["tender_id"])
    drafts = client.post(f"/api/matches/{m['id']}/drafts").json()["drafts"]
    pending = next(x for x in drafts if x["status"] == "pending")
    with SessionLocal() as db:                       # the bid closes before anyone reviews the draft
        t = db.get(Tender, imported["tender_id"])
        keep = t.deadline
        t.deadline = datetime.now() - timedelta(hours=1)
        db.commit()
    try:
        r = client.post(f"/api/drafts/{pending['id']}/approve", json={})
        assert r.status_code == 409 and "closed" in r.json()["detail"]
        assert client.post(f"/api/matches/{m['id']}/drafts").status_code == 400
        with SessionLocal() as db:
            assert withdraw_stale_drafts(db) >= 1
        got = {x["id"]: x for x in client.get("/api/drafts").json()["items"]}[pending["id"]]
        assert got["status"] == "withdrawn" and "bid has closed" in got["reviewer_note"]
        assert client.get("/api/drafts").json()["counts"]["withdrawn"] >= 1
        # approved/rejected decisions are never touched by the agent
        assert all(x["status"] != "withdrawn" for x in client.get("/api/drafts").json()["items"]
                   if x["decided_at"] and x["reviewer_note"] in ("", None))
    finally:
        with SessionLocal() as db:
            db.get(Tender, imported["tender_id"]).deadline = keep
            db.commit()
