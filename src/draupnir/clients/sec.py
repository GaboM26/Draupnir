"""SEC EDGAR client: ticker lists (companies and funds), company submissions, companyfacts (XBRL) JSON, frames (one
figure of every company), filings' files (cover pages, rendered reports, N-PORT schedules) and a fund's N-PORT filings.

Requests are throttled to SEC's fair-access limit and always carry the configured User-Agent.
"""

import copy
import logging
import threading
import time

import xml.etree.ElementTree as ET
from datetime import date

import requests

from draupnir.models.fund import FundId, NportFiling

log = logging.getLogger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
EXCHANGE_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
OVER_THE_COUNTER = "OTC"
FUND_TICKERS_URL = "https://www.sec.gov/files/company_tickers_mf.json"   # mutual funds and ETFs: cik, series, class
SERIES_FILINGS_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={series}&type={form}"
                      "&dateb=&owner=include&count=10&output=atom")   # count must be 10, 20, ... or 100
NPORT_FORMS = ("NPORT-P", "NPORT-P/A")
ATOM = "{http://www.w3.org/2005/Atom}"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FRAME_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/{unit}/{period}.json"
FILING_FILE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/{name}"   # a filing's folder: R pages, FilingSummary.xml
MIN_INTERVAL_S = 0.11  # SEC allows at most 10 requests/second
ATTEMPTS = 4


class _Pace:
    """Spaces out requests, MIN_INTERVAL_S apart over all threads. A background one goes only when no other waits."""

    def __init__(self):
        self._lock = threading.Lock()
        self._last = 0.0
        self._waiting = 0       # requests that are not in the background

    def wait_turn(self, background: bool) -> None:
        if not background:
            with self._lock:
                self._waiting += 1
        while True:
            with self._lock:
                wait = self._last + MIN_INTERVAL_S - time.monotonic()
                if background and self._waiting:
                    wait = max(wait, MIN_INTERVAL_S)
                if wait <= 0:
                    self._last = time.monotonic()
                    self._waiting -= not background
                    return
            time.sleep(wait)


class SecClient:
    def __init__(self, user_agent: str):
        self._session = requests.Session()
        self._session.headers["User-Agent"] = user_agent
        self._pace = _Pace()            # the web UI serves requests on several threads
        self._background = False
        self._listing: list[dict] | None = None   # SEC's ticker list, fetched once per process
        self._listing_lock = threading.Lock()     # threads that ask at once wait for one download
        self._funds: dict[str, FundId] | None = None   # SEC's fund ticker list, likewise

    def in_background(self) -> "SecClient":
        """This client for work nobody waits for: its requests let all others go first."""
        client = copy.copy(self)
        client._background = True
        return client

    def _get(self, url: str) -> requests.Response:
        """GET with throttling; retries connection errors and 5xx/429 up to ATTEMPTS times."""
        for attempt in range(1, ATTEMPTS + 1):
            self._pace.wait_turn(self._background)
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
        with self._listing_lock:
            if self._listing is None:
                self._listing = list(self._json(TICKERS_URL).values())
        return self._listing

    def cik_for(self, ticker: str) -> int | None:
        """SEC's CIK for an exchange ticker (case-insensitive; 'BRK.B' and 'BRK-B' both work)."""
        wanted = ticker.upper().replace(".", "-")
        return next((int(e["cik_str"]) for e in self._ticker_list() if e["ticker"].upper() == wanted), None)

    def listed_fund(self, ticker: str) -> FundId | None:
        """The fund (registrant CIK and series) SEC's fund list gives for `ticker`; None when it is not there,
        or when the list cannot be fetched (logged, retried on the next call): the list is optional, since
        companies and unit trusts are found without it. Unit investment trusts (SPY, DIA) are not on that
        list: see `fund_for`."""
        if self._funds is None:
            try:
                listing = self._json(FUND_TICKERS_URL)
                columns = listing["fields"]
                rows = (dict(zip(columns, row)) for row in listing["data"])
                self._funds = {str(row["symbol"]).upper(): FundId(int(row["cik"]), row["seriesId"] or None)
                               for row in rows}
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                log.warning("SEC's fund list is unavailable (%s); looking %s up without it", exc, ticker)
                return None
        return self._funds.get(ticker.upper().replace(".", "-"))

    def fund_for(self, ticker: str) -> FundId | None:
        """The fund `ticker` is: from SEC's fund list, else a registrant on the company list that files
        N-PORT and no 10-K or 10-Q (a unit investment trust such as SPY); None for anything else."""
        fund = self.listed_fund(ticker)
        if fund is not None:
            return fund
        cik = self.cik_for(ticker)
        if cik is not None and files_nport(self.submissions(cik)):
            return FundId(cik)
        return None

    def nport_filings(self, fund: FundId) -> list[NportFiling]:
        """The fund's public N-PORT filings, latest report period first and, within a period, newest filed
        first (so an amendment wins over the report it amends, and a late report of an older period never
        comes before a newer one); filings whose period is not listed come last. Periods come from the filing
        index of the CIK holding each filing (its submissions). A trust's own filing index mixes all its
        series, so a series' filings are looked up by its id."""
        if fund.series_id is None:
            recent = self.submissions(fund.cik)["filings"]["recent"]
            filings = [(fund.cik, accession, filed, form) for form, accession, filed
                       in zip(recent["form"], recent["accessionNumber"], recent["filingDate"]) if form in NPORT_FORMS]
        else:
            response = self._get(SERIES_FILINGS_URL.format(series=fund.series_id, form="NPORT-P"))
            response.raise_for_status()
            filings = []
            for entry in ET.fromstring(response.content).iterfind(f"{ATOM}entry"):
                content = entry.find(f"{ATOM}content")
                fields = ({child.tag.removeprefix(ATOM): (child.text or "").strip() for child in content}
                          if content is not None else {})
                if fields.get("filing-type") not in NPORT_FORMS:
                    continue
                folder = fields.get("filing-href", "").split("/edgar/data/", 1)[-1].split("/", 1)[0]
                filings.append((int(folder) if folder.isdigit() else fund.cik, fields["accession-number"],
                                fields["filing-date"], fields["filing-type"]))
        periods = {}
        for cik in {filing[0] for filing in filings}:
            recent = self.submissions(cik)["filings"]["recent"]
            periods.update((accession, period) for accession, period
                           in zip(recent["accessionNumber"], recent.get("reportDate", [])) if period)
        result = [NportFiling(cik, accession, date.fromisoformat(filed), form,
                              date.fromisoformat(periods[accession]) if accession in periods else None)
                  for cik, accession, filed, form in filings]
        return sorted(result, key=lambda f: (f.report_date or date.min, f.filed), reverse=True)

    def tickers(self) -> list[dict]:
        """Every ticker SEC lists: {"ticker", "name"}, sorted by name."""
        return sorted(({"ticker": e["ticker"].lower(), "name": e["title"]} for e in self._ticker_list()),
                      key=lambda e: e["name"].upper())

    def exchange_listed(self) -> dict[int, str]:
        """CIK -> ticker (lower case, the first SEC lists) of every company and fund on an exchange, not over the counter."""
        listing = self._json(EXCHANGE_TICKERS_URL)
        cik, ticker, exchange = (listing["fields"].index(name) for name in ("cik", "ticker", "exchange"))
        listed: dict[int, str] = {}
        for row in listing["data"]:
            if row[exchange] and row[exchange] != OVER_THE_COUNTER:
                listed.setdefault(int(row[cik]), row[ticker].lower())
        return listed

    def frame(self, tag: str, period: str, unit: str = "USD") -> dict[int, float]:
        """CIK -> what each company reported in `unit` (USD, or "USD-per-shares") under a us-gaap tag for a
        period: "CY2025" (a year), "CY2025Q4I" (a quarter's end). Empty when SEC has no such frame, as for a period
        that has just begun."""
        response = self._get(FRAME_URL.format(tag=tag, period=period, unit=unit))
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        return {int(row["cik"]): float(row["val"]) for row in response.json()["data"]}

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


def files_nport(submissions: dict) -> bool:
    """A registrant that files N-PORT schedules and no 10-K or 10-Q: a fund, not an operating company."""
    forms = set(submissions.get("filings", {}).get("recent", {}).get("form", []))
    return bool(forms & set(NPORT_FORMS)) and not forms & {"10-K", "10-Q", "10-K/A", "10-Q/A"}


COMMODITY_POOL_SIC = "6221"   # "Commodity Contracts Brokers & Dealers": SEC's code for gold, silver, oil and crypto trusts


def commodity_pool_code(submissions: dict) -> bool:
    """The registrant's industry code is the one exchange-traded commodity and crypto trusts (GLD, IBIT, USO) file
    under: they file 10-Ks like a company, but are funds. A few brokers share the code; confirm with the listing."""
    return str(submissions.get("sic", "")) == COMMODITY_POOL_SIC
