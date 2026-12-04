"""SEC EDGAR client: ticker list, company submissions, companyfacts (XBRL) JSON, and filings' cover pages.

Requests are throttled to SEC's fair-access limit and always carry the configured User-Agent.
"""

import logging
import threading
import time

import requests

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FILING_FILE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/{name}"   # a filing's folder: R pages, FilingSummary.xml
MIN_INTERVAL_S = 0.11  # SEC allows at most 10 requests/second
ATTEMPTS = 4


class SecClient:
    def __init__(self, user_agent: str):
        self._session = requests.Session()
        self._session.headers["User-Agent"] = user_agent
        self._lock = threading.Lock()   # the web UI serves requests on several threads
        self._last_request = 0.0
        self._listing: list[dict] | None = None   # SEC's ticker list, fetched once per process

    def _get(self, url: str) -> requests.Response:
        """GET with throttling; retries connection errors and 5xx/429 up to ATTEMPTS times."""
        for attempt in range(1, ATTEMPTS + 1):
            with self._lock:
                wait = self._last_request + MIN_INTERVAL_S - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last_request = time.monotonic()
            try:
                response = self._session.get(url, timeout=60)
            except requests.RequestException as exc:
                if attempt == ATTEMPTS:
                    raise
                log.warning("GET %s failed (%s); retry %d", url, exc, attempt)
            else:
                if response.status_code < 500 and response.status_code != 429:
                    return response
                if attempt == ATTEMPTS:
                    return response
                log.warning("GET %s -> %d; retry %d", url, response.status_code, attempt)
            time.sleep(0.5 * attempt)
        raise AssertionError("unreachable")

    def _json(self, url: str) -> dict:
        response = self._get(url)
        response.raise_for_status()
        return response.json()

    def _ticker_list(self) -> list[dict]:
        if self._listing is None:
            self._listing = list(self._json(TICKERS_URL).values())
        return self._listing

    def cik_for(self, ticker: str) -> int | None:
        """SEC's CIK for an exchange ticker (case-insensitive; 'BRK.B' and 'BRK-B' both work)."""
        wanted = ticker.upper().replace(".", "-")
        return next((int(e["cik_str"]) for e in self._ticker_list() if e["ticker"].upper() == wanted), None)

    def tickers(self) -> list[dict]:
        """Every ticker SEC lists: {"ticker", "name"}, sorted by name."""
        return sorted(({"ticker": e["ticker"].lower(), "name": e["title"]} for e in self._ticker_list()),
                      key=lambda e: e["name"].upper())

    def submissions(self, cik: int) -> dict:
        """Company profile (name, SIC, addresses, fiscal year end) and filing index."""
        return self._json(SUBMISSIONS_URL.format(cik=cik))

    def company_facts(self, cik: int) -> dict:
        """Every XBRL fact the company filed. Companies that never filed XBRL have none (SEC: 404)."""
        response = self._get(COMPANY_FACTS_URL.format(cik=cik))
        if response.status_code == 404:
            return {"cik": cik, "facts": {}}
        response.raise_for_status()
        return response.json()

    def filing_file(self, cik: int, accession: str, name: str) -> str | None:
        """A text file of a filing's folder, e.g. SEC's rendering of its XBRL (R1.htm = cover page,
        FilingSummary.xml); None when there is no such file (filings before about 2011 were rendered
        in another format)."""
        response = self._get(FILING_FILE_URL.format(cik=cik, accn=accession.replace("-", ""), name=name))
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.text
