"""GeM (Government e-Marketplace) BidPlus connector.

How access works (verified against the live portal):

* https://bidplus.gem.gov.in/all-bids is public. Plain HTTP clients receive an F5
  JavaScript challenge page, so the connector drives a real, plainly identified
  browser (Playwright; Microsoft Edge or bundled Chromium). No login, no CAPTCHA,
  no stealth flags. If the portal ever presents a CAPTCHA or login wall, the
  connector stops and reports the source as blocked instead of working around it.
* The listing page loads bids from POST /all-bids-data, using a CSRF token the page
  embeds in hidden inputs (#cname/#chash). The connector issues that same request
  from inside the loaded page, exactly as the page's own script does.
* Bid PDFs come from /showbidDocument/<b_id> (RA: /showradocumentPdf/<b_id>),
  fetched with the browser's own session.
* Corrigenda: POST /public-bid-other-details/<b_id> then /bidding/bid/viewCorrigendum/<b_id>
  (the calls behind the page's "View Corrigendum" link).
* robots.txt disallows /resources/ and three /bg_emd/ endpoints; this connector
  never requests them (ATC attachments under /resources/ are recorded, not fetched).

Tools exposed to the agent: search_tenders, get_active_tenders, get_tender_details,
download_bid_document, get_corrigendum, get_award_details.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

from .. import config
from ..timeutil import now_ist, parse_gem_solr

log = logging.getLogger(__name__)

BASE = "https://bidplus.gem.gov.in"
LISTING_URL = f"{BASE}/all-bids"
DISALLOWED_PREFIXES = ("/resources/", "/bg_emd/epbgservice/")
STATUS_LABELS = ["Not Evaluated", "Technical Evaluation", "Financial Evaluation", "Bid Award"]
USER_AGENT_NOTE = "ANS-Tender-Intelligence/1.0 (+public bid listing reader)"

_SEARCH_JS = """async ([kw, page, statusType, byStatus, sort]) => {
  const tokEl = document.querySelector('#chash'), nameEl = document.querySelector('#cname');
  if (!tokEl || !nameEl) return {status: 0, text: 'NO_TOKEN'};
  const payload = {param: {searchBid: kw, searchType: 'fullText'},
    filter: {bidStatusType: statusType, byType: 'all', highBidValue: '', byEndDate: {from: '', to: ''}, sort: sort}};
  if (byStatus) payload.filter.byStatus = byStatus;
  if (page > 1) payload.page = page;
  const body = new URLSearchParams(); body.set('payload', JSON.stringify(payload)); body.set(nameEl.value, tokEl.value);
  const r = await fetch('/all-bids-data', {method: 'POST', body, headers: {'X-Requested-With': 'XMLHttpRequest'}});
  return {status: r.status, text: await r.text()};
}"""

_POST_JS = """async ([path]) => {
  const tokEl = document.querySelector('#chash'), nameEl = document.querySelector('#cname');
  const body = new URLSearchParams(); body.set(nameEl.value, tokEl.value);
  const r = await fetch(path, {method: 'POST', body, headers: {'X-Requested-With': 'XMLHttpRequest'}});
  return {status: r.status, text: await r.text()};
}"""


class GeMBlocked(RuntimeError):
    """Portal presented a challenge we must not bypass (CAPTCHA/login) or refused access."""


class GeMError(RuntimeError):
    pass


GENERIC_TITLES = {"BOQ BID", "BOQ", "CUSTOM BID", "BID"}


def _one(v, default=""):
    if isinstance(v, list):
        return v[0] if v else default
    return default if v is None else v


def doc_path_for(bid_type_code) -> str:
    code = int(_one(bid_type_code, 1) or 1)
    if code == 5:
        return "showdirectradocumentPdf"
    if code == 2:
        return "showradocumentPdf"
    return "showbidDocument"


def normalize(doc: dict) -> dict:
    """Solr doc from /all-bids-data -> flat tender record (no invented fields)."""
    b_id = str(_one(doc.get("b_id"), doc.get("id", "")))
    bid_no = str(_one(doc.get("b_bid_number")))
    bid_type_code = int(_one(doc.get("b_bid_type"), 1) or 1)
    bbt = str(_one(doc.get("bbt_title")) or "").strip()
    full_cat = str(_one(doc.get("bd_category_name")) or _one(doc.get("b_category_name")) or "").strip()
    # GeM puts a generic "BOQ BID" in bbt_title for BOQ bids; the category text is the real description
    title = bbt if bbt and bbt.upper() not in GENERIC_TITLES else full_cat
    items = str(_one(doc.get("b_category_name")) or _one(doc.get("bd_category_name")))
    status_code = int(_one(doc.get("b_status"), 0) or 0)
    deadline = parse_gem_solr(_one(doc.get("final_end_date_sort")))
    status = "cancelled" if status_code in (3, 5) else (
        "expired" if deadline and deadline < now_ist() else "open")
    doc_url = f"{BASE}/{doc_path_for(bid_type_code)}/{b_id}"
    ministry = str(_one(doc.get("ba_official_details_minName")))
    dept = str(_one(doc.get("ba_official_details_deptName")))
    dept = "" if dept.strip().upper() in ("NA", "N/A") else dept
    return {
        "bid_no": bid_no,
        "external_id": b_id,
        "title": title.strip(),
        "items": items.strip(),
        "quantity": str(_one(doc.get("b_total_quantity"), "")),
        "ministry": ministry,
        "department": dept,
        "organization": dept or ministry,
        "category": str(_one(doc.get("bd_category_name"))),
        "bid_type": {1: "Bid", 2: "Reverse Auction", 5: "Direct RA"}.get(bid_type_code, "Bid"),
        "published_at": parse_gem_solr(_one(doc.get("final_start_date_sort"))),
        "deadline": deadline,
        "status": status,
        "is_high_value": bool(_one(doc.get("is_high_value"), False)),
        "is_global": bool(_one(doc.get("ba_is_global_tendering"), 0)),
        "buyer_status": STATUS_LABELS[int(_one(doc.get("b_buyer_status"), 0) or 0)] if str(_one(doc.get("b_buyer_status"), 0)).isdigit() and int(_one(doc.get("b_buyer_status"), 0) or 0) < 4 else "",
        "source_url": doc_url,
        "document_urls": [doc_url],
        "raw": doc,
    }


def content_hash(rec: dict) -> str:
    keys = ("title", "items", "quantity", "ministry", "department", "deadline", "status", "bid_type")
    return hashlib.sha256(json.dumps({k: str(rec.get(k)) for k in keys}, sort_keys=True).encode()).hexdigest()


@dataclass
class SyncStats:
    requests: int = 0
    bids_seen: int = 0
    errors: list[str] = field(default_factory=list)


class GeMConnector:
    """Use as a context manager: one browser session per sync run."""

    def __init__(self, headless: bool | None = None, delay: float | None = None):
        self.headless = config.GEM_HEADLESS if headless is None else headless
        self.delay = config.GEM_REQUEST_DELAY if delay is None else delay
        self._pw = self._browser = self._ctx = self._page = None
        self.stats = SyncStats()
        self._last_req = 0.0

    # ── session lifecycle ────────────────────────────────────────────────────
    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    def open(self) -> None:
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        last_err = None
        for channel in ("msedge", "chrome", None):
            try:
                self._browser = self._pw.chromium.launch(headless=self.headless, channel=channel) if channel else \
                    self._pw.chromium.launch(headless=self.headless)
                break
            except Exception as e:  # noqa: BLE001 - try next browser
                last_err = e
        if not self._browser:
            self.close()
            raise GeMError(f"No Playwright browser available: {last_err}")
        self._ctx = self._browser.new_context(accept_downloads=True, locale="en-IN",
                                              extra_http_headers={"X-Client-Note": USER_AGENT_NOTE})
        self._page = self._ctx.new_page()
        try:
            self._load_listing()
        except BaseException:
            # stop Playwright too: a sync instance left running blocks every later session in this thread
            self.close()
            raise

    def close(self) -> None:
        for obj in (self._ctx, self._browser):
            try:
                if obj:
                    obj.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self._pw = self._browser = self._ctx = self._page = None

    def _load_listing(self) -> None:
        last = "timeout"
        for attempt in range(3):
            try:
                resp = self._page.goto(LISTING_URL, wait_until="domcontentloaded", timeout=60000)
                if resp is not None and resp.status >= 500:
                    # portal-side outage (e.g. 502 Bad Gateway): no point waiting for the form
                    last = f"the portal returned HTTP {resp.status}"
                    raise GeMError(last)
                self._page.wait_for_selector("#chash", state="attached", timeout=45000)
                self._check_not_blocked()
                return
            except GeMBlocked:
                raise
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, GeMError):
                    last = "timeout"
                log.warning("GeM listing load attempt %d failed: %s", attempt + 1, e)
                time.sleep(3 * (attempt + 1))
        self._check_not_blocked()
        raise GeMError(f"GeM listing page did not load ({last})")

    def _check_not_blocked(self) -> None:
        html = (self._page.content() or "").lower()
        if any(s in html for s in ("g-recaptcha", "h-captcha", "captcha-image", "please complete the security check")):
            raise GeMBlocked("GeM presented a CAPTCHA; automated access stopped (not bypassed)")

    def _throttle(self) -> None:
        wait = self.delay - (time.time() - self._last_req)
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.time()

    def _search_raw(self, keyword: str, page: int, status_type: str, by_status: str, sort: str) -> dict:
        last = ""
        for attempt in range(3):
            self._throttle()
            self.stats.requests += 1
            try:
                res = self._page.evaluate(_SEARCH_JS, [keyword, page, status_type, by_status, sort])
            except Exception as e:  # noqa: BLE001
                last = f"evaluate failed: {e}"
                self._load_listing()
                continue
            if res["status"] == 200:
                try:
                    data = json.loads(res["text"])
                except json.JSONDecodeError:
                    last = "non-JSON response (session challenge?)"
                    self._load_listing()
                    continue
                if data.get("code") == 200:
                    return data["response"]["response"]
                last = f"API code {data.get('code')}: {str(data.get('message'))[:120]}"
            elif res["status"] == 404:
                # observed: the endpoint answers 404 when a search has no hits (e.g. an
                # open bid number searched in the Bid/RA status listing)
                return {"numFound": 0, "start": 0, "docs": []}
            elif res["status"] in (429, 503):
                last = f"HTTP {res['status']} throttled"
                time.sleep(min(60, 5 * 2 ** attempt))
                continue
            else:
                last = f"HTTP {res['status']}" if res["status"] else res["text"]
                self._load_listing()
        raise GeMError(f"search '{keyword}' p{page} failed: {last}")

    # ── tools ────────────────────────────────────────────────────────────────
    def search_tenders(self, keyword: str, max_pages: int = 2, status_type: str = "ongoing_bids",
                       by_status: str = "", sort: str = "Bid-Start-Date-Latest") -> dict:
        """Full-text search of GeM bids. Returns {total, records}. 10 bids per page."""
        records, total = [], 0
        for p in range(1, max_pages + 1):
            resp = self._search_raw(keyword, p, status_type, by_status, sort)
            total = int(resp.get("numFound", 0))
            docs = resp.get("docs", [])
            for d in docs:
                rec = normalize(d)
                if rec["bid_no"]:
                    rec["matched_keyword"] = keyword
                    records.append(rec)
            self.stats.bids_seen += len(docs)
            if p * 10 >= total or not docs:
                break
        return {"keyword": keyword, "total": total, "records": records}

    def get_active_tenders(self, max_pages: int = 1) -> dict:
        """Most recently published ongoing bids across all categories."""
        return self.search_tenders("", max_pages=max_pages, sort="Bid-Start-Date-Latest")

    def get_tender_details(self, bid_no: str) -> dict | None:
        """Current listing record for one bid number (ongoing or closed)."""
        for status_type in ("ongoing_bids", "bidrastatus"):
            res = self.search_tenders(bid_no, max_pages=1, status_type=status_type)
            for r in res["records"]:
                if r["bid_no"].strip().upper() == bid_no.strip().upper():
                    r["listing_status_type"] = status_type
                    return r
        return None

    def download_bid_document(self, url: str, dest_dir: Path | None = None) -> dict:
        """Fetch a public bid PDF with the browser session. Cached on disk by URL."""
        path_part = re.sub(r"^https?://[^/]+", "", url)
        if not url.startswith(BASE) or any(path_part.startswith(p) for p in DISALLOWED_PREFIXES):
            raise GeMError(f"refusing to fetch {url}: outside permitted GeM paths (robots.txt)")
        dest_dir = dest_dir or config.DOCS_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        fname = "GeM-" + re.sub(r"[^A-Za-z0-9]+", "-", path_part.strip("/")) + ".pdf"
        dest = dest_dir / fname
        if dest.exists() and dest.stat().st_size > 1000 and dest.read_bytes()[:4] == b"%PDF":
            body = dest.read_bytes()
            return {"path": str(dest), "filename": fname, "bytes": len(body), "cached": True,
                    "sha256": hashlib.sha256(body).hexdigest()}
        last = ""
        for attempt in range(3):
            self._throttle()
            self.stats.requests += 1
            try:
                r = self._ctx.request.get(url, timeout=90000)
                body = r.body()
            except Exception as e:  # noqa: BLE001
                last = str(e)
                time.sleep(3 * (attempt + 1))
                continue
            if r.status == 200 and body[:4] == b"%PDF":
                dest.write_bytes(body)
                cd = r.headers.get("content-disposition", "")
                m = re.search(r'filename="?([^";]+)', cd)
                return {"path": str(dest), "filename": m.group(1) if m else fname, "bytes": len(body),
                        "cached": False, "sha256": hashlib.sha256(body).hexdigest()}
            last = f"HTTP {r.status}, content-type {r.headers.get('content-type')}"
            if r.status in (429, 503):
                time.sleep(10 * (attempt + 1))
            else:
                self._load_listing()  # refresh session cookies and retry
        raise GeMError(f"document download failed for {url}: {last}")

    def _page_post(self, path: str, want_json: bool = False) -> dict:
        """POST from inside the listing page (same-origin, page CSRF token). A long-lived session
        can go stale (observed after ~30 min: 'Failed to fetch'), so reload the listing once and retry."""
        last = ""
        for attempt in range(2):
            self._throttle()
            self.stats.requests += 1
            try:
                res = self._page.evaluate(_POST_JS, [path])
            except Exception as e:  # noqa: BLE001
                last = f"evaluate failed: {str(e).splitlines()[0][:120]}"
                self._load_listing()
                continue
            if res["status"] == 200 and want_json:
                try:
                    res["json"] = json.loads(res["text"])
                except json.JSONDecodeError:
                    last = "non-JSON response (session challenge?)"
                    self._load_listing()
                    continue
            if res["status"] in (403, 419, 0) and attempt == 0:
                last = f"HTTP {res['status']}"
                self._load_listing()
                continue
            return res
        raise GeMError(f"POST {path} failed after session refresh: {last}")

    def get_corrigendum(self, b_id: str) -> dict:
        """Corrigendum / representation flags and corrigendum text for a bid."""
        res = self._page_post(f"/public-bid-other-details/{b_id}", want_json=True)
        out = {"b_id": b_id, "has_corrigendum": False, "has_representation": False, "corrigenda": [],
               "checked_at": now_ist().isoformat()}
        if res["status"] != 200:
            raise GeMError(f"corrigendum details HTTP {res['status']}")
        details = (res.get("json") or {}).get("response") or {}
        out["has_corrigendum"] = bool(details.get("corrigendum"))
        out["has_representation"] = bool(details.get("representation"))
        if out["has_corrigendum"]:
            r2 = self._page_post(f"/bidding/bid/viewCorrigendum/{b_id}")
            if r2["status"] == 200 and r2["text"].strip() not in ("", "0"):
                soup = BeautifulSoup(r2["text"], "html.parser")
                text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
                out["corrigenda"].append({"text": text[:6000]})
                dates = re.findall(r"(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}:\d{2})", text)
                if dates:
                    out["dates_mentioned"] = dates[:10]
        return out

    def get_award_details(self, bid_no: str) -> dict:
        """Evaluation / award status as published in the public Bid/RA status listing."""
        res = self.search_tenders(bid_no, max_pages=1, status_type="bidrastatus", sort="Bid-End-Date-Latest")
        for r in res["records"]:
            if r["bid_no"].strip().upper() == bid_no.strip().upper():
                raw = r["raw"]
                schedules = raw.get("bid_schedule") or []
                return {"bid_no": bid_no, "found": True, "status": r.get("buyer_status") or "Not Evaluated",
                        "schedules": schedules, "source_url": r["source_url"],
                        "checked_at": now_ist().isoformat()}
        return {"bid_no": bid_no, "found": False, "status": "Not in public Bid/RA status listing (bid may still be open)",
                "checked_at": now_ist().isoformat()}
