"""What each page of the JSON API (endpoints.py) shows, gathered from the services. Each function needs a Flask app context (the services wired in by create_app) and raises
AnalysisError when there is no answer to show."""

from datetime import date

import pandas as pd
from flask import current_app
from werkzeug.datastructures import FileStorage

from draupnir.models.correlation import Correlation
from draupnir.models.errors import AnalysisError
from draupnir.models.fund import BOND_FUND, OTHER_FUND, STOCK_FUND, FundHoldings
from draupnir.models.portfolio import Backtest, FundBreakdown, PortfolioReport
from draupnir.models.ratios import UNAVAILABLE, IndustryComparison, PeerSet
from draupnir.models.search import SearchHit
from draupnir.models.valuation import verdict
from draupnir.services import bonds, financial_summary as summary_service, financials as financials_service
from draupnir.services import fund as fund_service, graham as graham_service
from draupnir.services import portfolio as portfolio_service, ratios as ratios_service, storage
from draupnir.services.graham_finder import GrahamFinder
from draupnir.services.returns import assumed_growth, price_assumes, return_with_sale
from draupnir.services.valuation import ValuationModel

STATEMENT_TITLES = (("BS", "Balance sheet"), ("IS", "Income statement"), ("CF", "Cash flow statement"))
MAX_SUMMARY_TICKERS = 4
INDUSTRY_WAIT_SECONDS = 50      # per request; under the time limits of serverless hosts and their proxies


def company(ticker: str) -> storage.CompanyData:
    """The company for `ticker`, from memory or fetched from SEC."""
    data = current_app.config["DRAUPNIR_COMPANIES"].get(ticker)
    if data.latest_period is None:
        raise AnalysisError(f"SEC has no 10-K or 10-Q figures for {ticker.upper()}.")
    return data


def quote(ticker: str) -> dict:
    """Today's price from Yahoo for the page header: {"price", "date"} or {"error"}."""
    try:
        price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    except AnalysisError as exc:
        return {"error": str(exc)}
    return {"price": price, "date": day}


def capm(ticker: str, day):
    """Beta and the risk-free rate for `ticker` as of `day` (models/valuation.CapmInputs), or why there are none."""
    lookup = current_app.config["DRAUPNIR_CAPM"]
    if lookup is None:
        return "no market prices on this server"
    try:
        return lookup(ticker, day)
    except AnalysisError as exc:
        return str(exc)


def consensus(ticker: str):
    """Analysts' EPS estimates for `ticker` (models/valuation.EpsConsensus), or why there are none."""
    lookup = current_app.config["DRAUPNIR_CONSENSUS"]
    if lookup is None:
        return "no analyst estimates on this server"
    try:
        return lookup(ticker)
    except AnalysisError as exc:
        return str(exc)


def consensus_line(ticker: str) -> dict:
    """The analysts' consensus line: {"figures": {key: Figure}, "analysts"} or {"error"}."""
    estimate = consensus(ticker)
    if isinstance(estimate, str):
        return {"error": estimate}
    figures = summary_service.consensus_figures(estimate, quote(ticker).get("price"))
    return {"figures": {f.key: f for f in figures}, "analysts": estimate.analysts}


def search(text: str) -> list[SearchHit]:
    """Stocks and ETFs matching `text`, best first."""
    find = current_app.config["DRAUPNIR_SEARCH"]
    if find is None:
        raise AnalysisError("No search on this server.")
    return find(text)


def overview(ticker: str) -> dict:
    """What every page of a company shows at its top: the company, its latest period and today's price."""
    data = company(ticker)
    return {"company": data.company, "ticker": ticker, "latest_period": data.latest_period,
            "latest_year": data.latest_year, "quote": quote(ticker)}


def statement_rows(ticker: str, period: str, annual: bool) -> tuple[dict, list[tuple[str, str]], pd.DataFrame]:
    """(company row, the periods shown from `period` back, their statement rows)."""
    data = company(ticker)
    periods = storage.statement_periods(period, annual)
    rows = storage.periods_statements(data.financials, periods)
    if rows.empty:
        raise AnalysisError(f"No statements loaded for {ticker} in the {len(periods)} "
                            f"{'years' if annual else 'quarters'} to {period}.")
    return data.company, periods, rows


def statements(ticker: str, period: str, annual: bool) -> dict:
    """The statements page: the company, today's price, the consensus line, the periods shown (newest first, `end`
    None for one with no filing) and one table per statement."""
    company_row, periods, rows = statement_rows(ticker, period, annual)
    ends = rows.groupby(["fy", "fq"])["data_date"].max()
    return {"company": company_row, "ticker": ticker, "basis": "annual" if annual else "quarterly", "period": period,
            "periods": [{"fy": fy, "fq": fq, "end": _iso_day(ends.get((fy, fq)))} for fy, fq in periods],
            "quote": quote(ticker), "consensus": consensus_line(ticker),
            "tables": {stmt: rows[rows["stmt"] == stmt] for stmt, _ in STATEMENT_TITLES}}


def _iso_day(yyyymmdd: str | None) -> str | None:
    return yyyymmdd and f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}"


def valuation_form(model: ValuationModel, args) -> dict:
    """The valuation form as typed: ticker, period and each parameter (as text; its default when not given)."""
    form = {"ticker": args.get("ticker", "").strip().lower(), "period": args.get("period", "").strip().upper()}
    form.update({key: args.get(key, "" if value is None else str(value))
                 for key, value in model.default_params().items()})
    return form


def valuation(model: ValuationModel, form: dict) -> dict:
    """The company valued with the form's parameters, and today's price with its verdict. A blank period is filled in
    the form with the latest loaded, also when the model then has no answer."""
    params = model.parse_params({key: form[key] for key in model.default_params()})
    data = company(form["ticker"])
    form["period"] = form["period"] or data.latest_period
    config = current_app.config
    result = model.calculate(form["ticker"], form["period"], data.financials,
                             config["DRAUPNIR_PRICE"], params, config["DRAUPNIR_CONSENSUS"], config["DRAUPNIR_CAPM"],
                             data.company.get("sic"))
    today = quote(form["ticker"])
    if "price" in today:
        today["verdict"] = verdict(result.intrinsic_value, today["price"])
        today["returns"] = [return_with_sale(today["price"], result.dividends, scenario.exit_price)
                            for scenario in result.scenarios]
        today["assumes"] = price_assumes(today["price"], result.intrinsic_value, result.projection)
        today["growth"] = assumed_growth(today["price"], result.intrinsic_value, result.projection)
    return {"company": data.company, "result": result, "quote": today}


def graham(ticker: str, basis: str) -> dict:
    """The Graham rating, with earning power for the margin of safety measured over `basis`."""
    listing, listing_note = None, None
    data = company(ticker)
    config = current_app.config
    try:
        listing = config["DRAUPNIR_LISTING"](ticker)
    except AnalysisError as exc:
        listing_note = str(exc)
    rating = graham_service.rate(ticker, data.company["name"], data.company["sic"], data.financials,
                                 config["DRAUPNIR_QUOTE"], listing, config["DRAUPNIR_WARRANT_PRICE"],
                                 config["DRAUPNIR_AAA_YIELD"], basis)
    return {"company": data.company, "rating": rating, "listing_note": listing_note}


def graham_finder() -> GrahamFinder:
    finder = current_app.config["DRAUPNIR_GRAHAM_FINDER"]
    if finder is None:
        raise AnalysisError("The Graham finder is not available on this server.")
    return finder


def ratios(ticker: str, standard: str) -> dict:
    """Key ratios at today's price against `standard`'s benchmarks, without industry medians (see `industry`)."""
    data = company(ticker)
    price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    report = ratios_service.compute(ticker, data.latest_period, data.financials, price, day, standard,
                                    current_app.config["DRAUPNIR_WARRANT_PRICE"], capm(ticker, day),
                                    data.company.get("sector"))
    return {"company": data.company, "report": report, "consensus": consensus_line(ticker)}


def industry(ticker: str) -> IndustryComparison:
    """The industry medians of the key ratios, waiting for an industry's first load. LOADING when that takes longer."""
    company(ticker)         # a fund or an unknown ticker has no industry: says so
    medians = current_app.config["DRAUPNIR_INDUSTRY"]
    if medians is None:
        return IndustryComparison(UNAVAILABLE, message="no industry medians on this server")
    return medians.wait(ticker, INDUSTRY_WAIT_SECONDS)


def financials(ticker: str) -> dict:
    """One company's column of the Financials comparison: its measures and the period they are for."""
    data = company(ticker)
    financials_service.require_financial(ticker, data.company.get("sector"))
    today = quote(ticker)       # a missing price costs the measures that use one, not the column
    report = ratios_service.compute(ticker, data.latest_period, data.financials, today.get("price"), today.get("date"),
                                    sector=data.company["sector"])
    return {"ticker": ticker, "name": data.company["name"], "fiscal_period": report.fiscal_period,
            "period_end": report.period_end, "groups": financials_service.compared(report)}


def financials_peers(ticker: str) -> PeerSet:
    """Whom a financial company is compared with."""
    financials_service.require_financial(ticker, company(ticker).company.get("sector"))
    return financials_service.peer_set(ticker)


def fund(ticker: str) -> dict:
    """A fund's (ETF's) holdings from its latest N-PORT filing, beside Yahoo's profile of the fund. Stock and bond
    funds are analyzed; any other fund (commodity, crypto, leveraged, allocation) gets its price, profile and beta."""
    holdings = _fund_holdings(ticker)
    profile, profile_note = None, None
    lookup = current_app.config["DRAUPNIR_FUND_PROFILE"]
    if lookup is not None:
        try:
            profile = lookup(ticker)
        except AnalysisError as exc:
            profile_note = str(exc)
    kind = fund_service.kind(holdings, profile.category if profile else None)
    bond = bonds.summarize(holdings) if kind == BOND_FUND else None
    today = quote(ticker)
    premium = (today["price"] / profile.nav - 1) if profile and profile.nav and "price" in today else None
    return {"kind": kind, "holdings": holdings,
            "summary": fund_service.summarize(holdings) if kind != OTHER_FUND else None,
            "bond": bond, "expected": bonds.expected_return(bond, profile.expense_ratio if profile else None)
            if bond else None,
            "profile": profile, "profile_note": profile_note, "quote": today, "premium": premium,
            "capm": capm(ticker, today["date"]) if "date" in today else None}


def _fund_holdings(ticker: str) -> FundHoldings | None:
    funds = current_app.config["DRAUPNIR_FUNDS"]
    if funds is None:
        raise AnalysisError("No fund data on this server.")
    return funds.get(ticker)


def fund_breakdown(ticker: str) -> FundBreakdown:
    """A stock fund by sector, and by industry within its largest holdings. Other funds have none (owner)."""
    holdings = _fund_holdings(ticker)
    lookup, by_sector = current_app.config["DRAUPNIR_FUND_PROFILE"], current_app.config["DRAUPNIR_FUND_BREAKDOWN"]
    if lookup is None or by_sector is None:
        raise AnalysisError("No fund breakdown on this server.")
    if fund_service.kind(holdings, lookup(ticker).category) != STOCK_FUND:
        raise AnalysisError(f"{ticker.upper()} is not a stock fund: only stock funds have a breakdown.")
    return by_sector(ticker, fund_service.summarize(holdings))


def fund_risk(ticker: str) -> Backtest:
    """Any fund's risk and return beside the S&P 500's, from its own prices."""
    _fund_holdings(ticker)      # not a fund: says so
    risk = current_app.config["DRAUPNIR_FUND_RISK"]
    if risk is None:
        raise AnalysisError("No fund risk measures on this server.")
    return risk(ticker, date.today())


def correlation(ticker: str, other: str) -> Correlation:
    """Two stocks' or funds' correlation, from their prices alone (neither has to be known to SEC)."""
    correlate = current_app.config["DRAUPNIR_CORRELATION"]
    if correlate is None:
        raise AnalysisError("No correlations on this server.")
    return correlate(ticker, other, date.today())


def portfolio(upload: FileStorage | None) -> PortfolioReport:
    """An uploaded positions export analyzed as held today. The file is read in memory and kept nowhere."""
    analyze = current_app.config["DRAUPNIR_PORTFOLIO"]
    if analyze is None:
        raise AnalysisError("No portfolio analysis on this server.")
    if upload is None or not upload.filename:
        raise AnalysisError("Choose a positions export (CSV) to upload.")
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AnalysisError("The file is not a text (CSV) positions export.") from exc
    listed = {entry["ticker"] for entry in current_app.config["DRAUPNIR_TICKERS"]()}
    held = portfolio_service.parse_positions(text, lambda symbol: symbol.lower().replace(".", "-") in listed)
    return analyze(held, date.today())


def ticker_list(text: str) -> list[str]:
    """'ko, pep' -> ['ko', 'pep']: distinct, at most MAX_SUMMARY_TICKERS."""
    return list(dict.fromkeys(text.replace(",", " ").split()))[:MAX_SUMMARY_TICKERS]


def financial_summary(tickers: list[str], compare: list[str]) -> dict:
    """The Intelligent Investor's chapter 18 table, one column per ticker, each followed by its related
    company (closest in size in its Yahoo industry), as Graham compared pairs. Companies in `compare`
    replace the related companies. Companies without figures are left out and listed in `errors`."""
    result = summary_service.compare(tickers, compare, _summary, current_app.config["DRAUPNIR_INDUSTRY_COMPANIES"])
    summaries = list(result.summaries)
    return {"summaries": summaries, "related_to": result.related_to,
            "rows": summary_service.rows(summaries) if summaries else [], "errors": list(result.errors)}


def _summary(ticker: str):
    data = company(ticker)
    price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    try:
        listing = current_app.config["DRAUPNIR_LISTING"](ticker)
    except AnalysisError:
        listing = None          # "dividends since" falls back to SEC's fiscal years
    return summary_service.summarize(ticker, data.company["name"], data.financials, price, day, listing,
                                     current_app.config["DRAUPNIR_WARRANT_PRICE"], consensus(ticker))
