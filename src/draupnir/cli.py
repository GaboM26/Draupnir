"""Draupnir entry point. Every way of running the project starts here."""

import argparse
import functools
import logging
import threading
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pandas as pd
import requests

from draupnir.clients.sec import SecClient, commodity_pool_code, files_nport
from draupnir.config import GRAHAM_FINDER_FILE, Settings, load_settings
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.models.fund import FundHoldings, NportFiling
from draupnir.models.graham import GrahamRating
from draupnir.models.portfolio import Classification
from draupnir.services import (fund, graham, graham_finder, industry, ingest, market, nport, peers, portfolio,
                               ratios, search, storage)

log = logging.getLogger("draupnir")


def load_company(ticker: str, sec: SecClient) -> tuple[dict, pd.DataFrame]:
    """Fetch one company's filings from SEC and turn them into a company row and statement rows,
    per-share figures restated for stock splits (Yahoo Finance's split history). Companies with several
    share classes also have each filing's cover page fetched (one request per filing)."""
    from draupnir.clients import yahoo

    if sec.listed_fund(ticker) is not None:
        raise FundTickerError(ticker)
    cik = sec.cik_for(ticker)
    if cik is None:
        raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
    submissions = sec.submissions(cik)
    if files_nport(submissions) or _exchange_traded_trust(ticker, submissions):
        raise FundTickerError(ticker)
    company, financials = ingest.parse_company(submissions, sec.company_facts(cik), ingest.load_tag_map(),
                                               ticker, yahoo.splits(ticker),
                                               filing_file=lambda accession, name: sec.filing_file(cik, accession, name),
                                               class_price=lambda symbol: yahoo.latest_price(symbol)[0])
    log.info("%s (CIK %d): %d statement rows, latest %s %s%s",
             ticker, cik, len(financials), company.get("form"), company.get("fy"), company.get("fp"))
    return company, financials


def _exchange_traded_trust(ticker: str, submissions: dict) -> bool:
    """A commodity or crypto trust (GLD, IBIT): files 10-Ks under the commodity-pool code and trades as an ETF."""
    from draupnir.clients import yahoo

    if not commodity_pool_code(submissions):
        return False
    try:
        return yahoo.quote_type(ticker) == "ETF"
    except AnalysisError as exc:      # raised, not answered: a company or fund answer would be cached for hours
        raise AnalysisError(f"{ticker.upper()} files under the commodity-pool code and Yahoo Finance cannot say "
                            f"whether it is an ETF; try again later ({exc}).") from exc


def load_fund(ticker: str, sec: SecClient, ticker_lookup: fund.TickerLookup | None = None) -> FundHoldings | None:
    """A fund's (ETF's) holdings from its public N-PORT filing for the latest report period (the newest
    filed among equal ones, so an amendment wins; see SecClient.nport_filings). Filings whose period SEC's
    index does not list are read too when they could report a later period (filed after the best one ended);
    their own XML gives the period.
    Tickers the filer left out are looked up for the largest positions (OpenFIGI); when that fails the
    holdings are kept without them. None for a commodity or crypto trust, which files no N-PORT."""
    fund_id = sec.fund_for(ticker)
    if fund_id is None:
        cik = sec.cik_for(ticker)
        if cik is not None and _exchange_traded_trust(ticker, sec.submissions(cik)):
            return None
        raise AnalysisError(f"{ticker.upper()} is not a fund SEC lists.")
    filings = sec.nport_filings(fund_id)
    if not filings:
        raise AnalysisError(f"SEC has no N-PORT holdings report for {ticker.upper()}.")

    def read(filing: NportFiling) -> FundHoldings | None:
        """The filing's holdings; None (logged) when it has no primary document or is unreadable, so one
        bad filing does not hide the others."""
        document = sec.filing_file(filing.cik, filing.accession, "primary_doc.xml")
        try:
            if document is None:
                raise AnalysisError(f"N-PORT filing {filing.accession} for {ticker.upper()} has no primary document.")
            return nport.parse(document, filing.accession, filing.filed)
        except AnalysisError as exc:
            errors.append(exc)
            log.warning("%s: skipped N-PORT filing %s: %s", ticker, filing.accession, exc)
            return None

    errors: list[AnalysisError] = []
    # Filings with a listed period are read in order until one is readable. If its XML disagrees with the
    # index (rare), a later-listed filing that truly reports the newer period is not looked at.
    holdings = None
    for filing in (f for f in filings if f.report_date is not None):
        if (holdings := read(filing)) is not None:
            break
    for filing in sorted((f for f in filings if f.report_date is None), key=lambda f: f.filed, reverse=True):
        if holdings is not None and filing.filed < holdings.report_date:
            break                       # filed before the best period ended: it reports an earlier one
        candidate = read(filing)
        if candidate is not None and (holdings is None or (candidate.report_date, filing.filed)
                                      > (holdings.report_date, holdings.filed)):
            holdings = candidate
    if holdings is None:
        raise errors[-1]
    log.info("%s: %d holdings as of %s (N-PORT %s)", ticker, len(holdings.holdings), holdings.report_date,
             holdings.accession)
    if ticker_lookup is not None:
        try:
            holdings = fund.with_tickers(holdings, ticker_lookup)
        except requests.RequestException as exc:
            log.warning("%s: no tickers for the largest holdings (OpenFIGI %s)", ticker, type(exc).__name__)
    return holdings


def peer_ratios(ticker: str, sec: SecClient) -> ratios.RatioReport:
    """A peer's key ratios from its latest filing at today's price (every ratio, Graham's included)."""
    from draupnir.clients import yahoo

    company, financials = load_company(ticker, sec)
    period = storage.CompanyData(company, financials, datetime.now(UTC)).latest_period
    if period is None:
        raise AnalysisError(f"SEC has no 10-K or 10-Q figures for {ticker.upper()}.")
    price, day = yahoo.latest_price(ticker)
    return ratios.compute(ticker, period, financials, price, day, ratios.GRAHAM, sector=company.get("sector"))


def graham_rating(ticker: str, sec: SecClient) -> tuple[GrahamRating, str | None]:
    """A company's Graham rating at today's price, and its sector. AnalysisError also when Yahoo has no trading record:
    without its dividends a company would silently miss the defensive grade."""
    from draupnir.clients import yahoo

    company, financials = load_company(ticker, sec)
    rating = graham.rate(ticker, company["name"], company["sic"], financials, yahoo.latest_price,
                         yahoo.listing_history(ticker), yahoo.warrant_price)
    return rating, company.get("sector")


@dataclass(frozen=True)
class _Services:
    """What the web UI and the bot share: SEC, the company and fund stores, the industry medians and the Aaa yield."""
    sec: SecClient
    store: storage.CompanyStore
    funds: storage.Store[FundHoldings | None]
    industry: peers.IndustryMedians
    aaa_yield: graham.AaaYieldLookup


def _services(settings: Settings) -> _Services:
    from draupnir.clients import yahoo

    sec = SecClient(settings.require_sec_user_agent())
    return _Services(sec, storage.CompanyStore(lambda ticker: load_company(ticker, sec)),
                     storage.Store(lambda ticker: load_fund(ticker, sec, _ticker_lookup(settings))),
                     peers.IndustryMedians(yahoo.industry_peers, lambda ticker: peer_ratios(ticker, sec)),
                     _aaa_yield(settings))


def _ticker_lookup(settings: Settings) -> fund.TickerLookup:
    from draupnir.clients import openfigi

    return functools.partial(openfigi.tickers, api_key=settings.openfigi_api_key)


def _aaa_yield(settings: Settings) -> graham.AaaYieldLookup:
    """Moody's Aaa yield from FRED; without a key, a lookup that says which setting is missing."""
    from draupnir.clients import fred

    if not settings.fred_api_key:
        def not_set_up() -> tuple[float, date]:
            raise AnalysisError("No Aaa bond yield: add DRAUPNIR_FRED_API_KEY to .env (a free FRED API key; "
                                "see .env.example).")
        return not_set_up
    return functools.partial(fred.aaa_yield, settings.fred_api_key)


def _web_app(services: _Services):
    from draupnir.api import create_app
    from draupnir.clients import yahoo

    sec = services.sec

    def find(text: str):
        return search.find(text, sec.tickers(), lambda ticker: sec.listed_fund(ticker) is not None, yahoo.search)

    return create_app(services.store, price=yahoo.closing_price, quote=yahoo.latest_price,
                      listing=yahoo.listing_history, tickers=sec.tickers, industry=services.industry,
                      warrant_price=yahoo.warrant_price, industry_companies=yahoo.industry_companies,
                      consensus=yahoo.eps_consensus, capm=_capm(), aaa_yield=services.aaa_yield,
                      funds=services.funds, fund_profile=yahoo.fund_profile,
                      portfolio=functools.partial(portfolio.analyze, closes=yahoo.adjusted_closes, is_fund=_is_fund,
                                                  classify=_classify(sec),
                                                  fund_profile=yahoo.fund_profile),
                      search=find,
                      fund_breakdown=functools.partial(portfolio.fund_breakdown, classify=yahoo.classification,
                                                       fund_profile=yahoo.fund_profile),
                      fund_risk=functools.partial(portfolio.fund_backtest, closes=yahoo.adjusted_closes),
                      correlation=functools.partial(market.correlation, closes=yahoo.adjusted_closes),
                      graham_finder=_graham_finder(sec))


def _graham_finder(sec: SecClient) -> graham_finder.GrahamFinder:
    behind = sec.in_background()
    return graham_finder.GrahamFinder(behind.exchange_listed, behind.frame, lambda ticker: graham_rating(ticker, behind),
                                      GRAHAM_FINDER_FILE)


def _classify(sec: SecClient) -> portfolio.Classify:
    """A stock's sector and SEC industry from its SEC submissions, kept for the life of the process."""
    @functools.lru_cache(maxsize=1024)
    def classify(ticker: str) -> Classification:
        try:
            cik = sec.cik_for(ticker)
            if cik is None:
                raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
            return industry.classification(sec.submissions(cik))
        except (requests.RequestException, ValueError) as exc:     # ValueError: an answer that is not JSON
            log.warning("SEC submissions for %s unavailable: %s", ticker, exc)
            raise AnalysisError(f"SEC did not answer for {ticker.upper()}.") from exc
    return classify


def _is_fund(ticker: str) -> bool:
    """An exchange-traded or mutual fund, by Yahoo's listing type."""
    from draupnir.clients import yahoo

    return yahoo.quote_type(ticker) in ("ETF", "MUTUALFUND")


def _capm():
    """CAPM inputs (beta, risk-free rate) from Yahoo prices."""
    from draupnir.clients import yahoo

    return functools.partial(market.capm_inputs, closes=yahoo.adjusted_closes, risk_free=yahoo.treasury_yield)


def _mailer(settings: Settings):
    """`!email`'s sender; when email is not set up, one that says which settings are missing."""
    from draupnir.clients import mail

    try:
        email = settings.require_email()
    except RuntimeError as exc:
        reason = str(exc)

        def not_set_up(subject: str, text: str, html: str, to: str | None) -> None:
            raise AnalysisError(reason)
        return not_set_up
    return lambda subject, text, html, to: mail.send(email, subject, text, html, to)


def _bot_client(services: _Services, settings: Settings, users: frozenset[int]):
    from draupnir import bot
    from draupnir.clients import yahoo

    sources = bot.Sources(services.store, price=yahoo.closing_price, quote=yahoo.latest_price,
                          listing=yahoo.listing_history, industry=services.industry,
                          warrant_price=yahoo.warrant_price, industry_companies=yahoo.industry_companies,
                          consensus=yahoo.eps_consensus, capm=_capm(), send_email=_mailer(settings),
                          aaa_yield=services.aaa_yield, funds=services.funds, fund_profile=yahoo.fund_profile)
    return bot.create_client(sources, users)


def _serve(args: argparse.Namespace) -> int:
    _web_app(_services(load_settings())).run(host="127.0.0.1", port=args.port, debug=args.debug)
    return 0


def _discord(args: argparse.Namespace) -> int:
    settings = load_settings()
    token, users = settings.require_discord()
    _bot_client(_services(settings), settings, users).run(token, log_handler=None)   # logging is set up in main()
    return 0


def _all(args: argparse.Namespace) -> int:
    """JSON API on a background thread, Discord bot on the main thread, sharing one company store and
    one set of industry medians."""
    settings = load_settings()
    token, users = settings.require_discord()   # fail before starting anything
    services = _services(settings)
    app = _web_app(services)
    threading.Thread(target=app.run, kwargs={"host": "127.0.0.1", "port": args.port, "use_reloader": False},
                     name="web", daemon=True).start()
    _bot_client(services, settings, users).run(token, log_handler=None)
    return 0


API_PORT = 5001   # the web UI (frontend/) runs on 5000 and proxies /api here


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="draupnir", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the JSON API on localhost (the web UI in frontend/ runs over it)")
    serve.add_argument("--port", type=int, default=API_PORT)
    serve.add_argument("--debug", action="store_true")
    serve.set_defaults(handler=_serve)

    discord = commands.add_parser("discord", help="run the Discord bot (!summary, !compare, !dcf, !pe, !ratios, !graham, !email, !help)")
    discord.set_defaults(handler=_discord)

    both = commands.add_parser("all", help="run the JSON API and the Discord bot together, sharing one cache")
    both.add_argument("--port", type=int, default=API_PORT)
    both.set_defaults(handler=_all)

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return args.handler(args)
