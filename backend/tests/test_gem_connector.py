import json
from datetime import datetime

import pytest

from app.connectors.gem import GeMConnector, GeMError, content_hash, doc_path_for, normalize
from app.timeutil import parse_gem_solr
from conftest import FIXTURES

DOCS = json.loads((FIXTURES / "gem_listing_drone_page1.json").read_text())


def test_normalize_real_listing_record():
    rec = normalize(DOCS[0])
    assert rec["bid_no"] == "GEM/2026/B/8291557"
    assert rec["external_id"] == "10186132"
    assert rec["source_url"] == "https://bidplus.gem.gov.in/showbidDocument/10186132"
    assert rec["ministry"] == "Ministry of Defence"
    assert rec["department"] == "Department of Military Affairs"
    assert "Unmanned Aerial Vehicle" in rec["title"]
    assert isinstance(rec["deadline"], datetime)


def test_all_listing_records_have_traceable_source():
    for d in DOCS:
        rec = normalize(d)
        assert rec["bid_no"].startswith("GEM/")
        assert rec["source_url"].startswith("https://bidplus.gem.gov.in/show")
        assert rec["document_urls"] == [rec["source_url"]]


def test_generic_boq_title_replaced_by_item_description():
    d = {"b_id": [1], "b_bid_number": ["GEM/2026/B/1"], "bbt_title": ["BOQ BID"],
         "b_category_name": ["UAV Top Arm,UAV Bottom Arm"], "bd_category_name": ["UAV Top Arm,UAV Bottom Arm,UAV Battery"],
         "final_end_date_sort": ["2099-01-01T10:00:00Z"]}
    assert normalize(d)["title"] == "UAV Top Arm,UAV Bottom Arm,UAV Battery"


def test_ra_document_path():
    assert doc_path_for([2]) == "showradocumentPdf"
    assert doc_path_for([1]) == "showbidDocument"


def test_solr_dates_are_ist_wall_clock():
    # the portal renders these with UTC getters, so the digits are IST
    assert parse_gem_solr("2026-12-12T09:00:00Z") == datetime(2026, 12, 12, 9, 0)


def test_content_hash_detects_deadline_change():
    a = normalize(DOCS[0])
    b = dict(a, deadline=datetime(2030, 1, 1))
    assert content_hash(a) != content_hash(b)
    assert content_hash(a) == content_hash(dict(a))


def test_robots_disallowed_paths_refused():
    g = GeMConnector.__new__(GeMConnector)
    with pytest.raises(GeMError):
        GeMConnector.download_bid_document(g, "https://bidplus.gem.gov.in/resources/upload/atc.pdf")
    with pytest.raises(GeMError):
        GeMConnector.download_bid_document(g, "https://example.com/x.pdf")


def test_failed_listing_load_stops_playwright(monkeypatch):
    """A sync Playwright left running blocks every later session in the same thread."""
    import playwright.sync_api as pw_api
    from app.connectors import gem as G
    state = {"stopped": False}

    class Obj:
        def __getattr__(self, name):
            return lambda *a, **k: Obj()

    class PW(Obj):
        def stop(self):
            state["stopped"] = True

    monkeypatch.setattr(pw_api, "sync_playwright", lambda: type("S", (), {"start": lambda self: PW()})())
    monkeypatch.setattr(G.GeMConnector, "_load_listing", lambda self: (_ for _ in ()).throw(G.GeMError("HTTP 502")))
    c = G.GeMConnector()
    with pytest.raises(G.GeMError):
        c.open()
    assert state["stopped"] and c._pw is None
