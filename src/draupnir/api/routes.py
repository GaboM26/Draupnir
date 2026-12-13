"""HTTP routes. Thin: parse the request, call services, render a template.

AnalysisError (unknown ticker, period not loaded, missing line item, no price) is the expected
"no answer" case and is shown to the user; anything else is a bug and surfaces as a 500.

The company last shown (and its fiscal period, when one was chosen) is remembered in a cookie, and the
navigation links carry it, so moving between pages keeps the company loaded.
"""

import re
from datetime import date

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, url_for

from draupnir.api import serializers
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.fund import BOND_FUND, OTHER_FUND
from draupnir.models.valuation import verdict
from draupnir.services import bonds, financial_summary, fund, graham, portfolio, ratios, storage
from draupnir.services.valuation import MODELS

bp = Blueprint("main", __name__)

TICKER_COOKIE = "draupnir_ticker"
PERIOD_COOKIE = "draupnir_period"
FISCAL_PERIOD = re.compile(r"\d{4}Q[1-4]")


def _requested() -> tuple[str, str]:
    """(ticker, fiscal period) this request asks for, "" where none: query string or path; the
    financial summary's first ticker."""
    view = request.view_args or {}
    summary = _ticker_list(request.args.get("tickers", "").lower())
    ticker = (request.args.get("ticker", "").strip().lower() or (summary[0] if summary else "")
              or view.get("ticker", "").lower())
    period = (request.args.get("period") or view.get("fiscal_period") or "").strip().upper()
    return ticker, period if FISCAL_PERIOD.fullmatch(period) else ""


@bp.app_context_processor
def _navigation() -> dict:
    """`nav`: the company (and period) the navigation links carry: this page's, else the remembered one."""
    ticker, period = _requested()
    remembered = request.cookies.get(TICKER_COOKIE, "")
    if not ticker:
        ticker = remembered
    if not period and ticker == remembered:
        period = request.cookies.get(PERIOD_COOKIE, "")
    return {"nav": {"ticker": ticker or None,
                    "period": period if FISCAL_PERIOD.fullmatch(period) else None}}


@bp.after_app_request
def _remember_company(response: Response) -> Response:
    """Remember the company of a page that showed it; a new company without a period forgets the old period."""
    ticker, period = _requested()
    if not ticker or response.status_code != 200 or response.mimetype != "text/html":
        return response
    if period:
        response.set_cookie(PERIOD_COOKIE, period, httponly=True, samesite="Lax")
    elif ticker != request.cookies.get(TICKER_COOKIE):
        response.delete_cookie(PERIOD_COOKIE)
    response.set_cookie(TICKER_COOKIE, ticker, httponly=True, samesite="Lax")
    return response


def _company(ticker: str) -> storage.CompanyData:
    """The company for `ticker`, from memory or fetched from SEC."""
    data = current_app.config["DRAUPNIR_COMPANIES"].get(ticker)
    if data.latest_period is None:
        raise AnalysisError(f"SEC has no 10-K or 10-Q figures for {ticker.upper()}.")
    return data


def _quote(ticker: str) -> dict:
    """Today's price from Yahoo for the page header: {"price", "date"} or {"error"}."""
    try:
        price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    except AnalysisError as exc:
        return {"error": str(exc)}
    return {"price": price, "date": day}


def _capm(ticker: str, day):
    """Beta and the risk-free rate for `ticker` as of `day` (models/valuation.CapmInputs), or why there are none."""
    lookup = current_app.config["DRAUPNIR_CAPM"]
    if lookup is None:
        return "no market prices on this server"
    try:
        return lookup(ticker, day)
    except AnalysisError as exc:
        return str(exc)


def _consensus(ticker: str):
    """Analysts' EPS estimates for `ticker` (models/valuation.EpsConsensus), or why there are none."""
    lookup = current_app.config["DRAUPNIR_CONSENSUS"]
    if lookup is None:
        return "no analyst estimates on this server"
    try:
        return lookup(ticker)
    except AnalysisError as exc:
        return str(exc)


def _consensus_line(ticker: str) -> dict:
    """The statements page's consensus line: {"figures": [Figure, ...], "analysts"} or {"error"}."""
    estimate = _consensus(ticker)
    if isinstance(estimate, str):
        return {"error": estimate}
    quote = _quote(ticker)
    figures = financial_summary.consensus_figures(estimate, quote.get("price"))
    return {"figures": {f.key: f for f in figures}, "analysts": estimate.analysts}


def _period_statements(ticker: str, fiscal_period: str) -> tuple[dict, object]:
    year, quarter = split_fiscal_period(fiscal_period)
    data = _company(ticker)
    statements = storage.period_statements(data.financials, year, quarter)
    if statements.empty:
        raise AnalysisError(f"No statements loaded for {ticker} in {fiscal_period}.")
    return data.company, statements


@bp.get("/")
def index():
    ticker = request.args.get("ticker", "").strip().lower()
    period = request.args.get("period", "").strip().upper()
    if not ticker:
        return render_template("index.html", period=period, models=MODELS)
    if not period:
        try:
            period = _company(ticker).latest_period
        except FundTickerError:
            return redirect(url_for("main.fund_page", ticker=ticker))
        except AnalysisError as exc:
            return render_template("index.html", period=period, models=MODELS, ticker=ticker, message=str(exc)), 404
    return redirect(url_for("main.statements", ticker=ticker, fiscal_period=period))


@bp.get("/data_query/<ticker>_<fiscal_period>")
def statements(ticker: str, fiscal_period: str):
    try:
        company, rows = _period_statements(ticker, fiscal_period)
    except AnalysisError as exc:
        return render_template("index.html", period=fiscal_period, models=MODELS, ticker=ticker, message=str(exc)), 404
    period_end = rows["data_date"].max()
    return render_template(
        "statements.html",
        company=company,
        ticker=ticker,
        fiscal_period=fiscal_period,
        period_end=f"{period_end[:4]}-{period_end[4:6]}-{period_end[6:]}",
        quote=_quote(ticker),
        consensus=_consensus_line(ticker),
        tables={stmt: rows[rows["stmt"] == stmt] for stmt in ("BS", "IS", "CF")},
    )


@bp.get("/data_query/download_csv/<ticker>_<fiscal_period>")
def statements_csv(ticker: str, fiscal_period: str):
    try:
        _, rows = _period_statements(ticker, fiscal_period)
    except AnalysisError as exc:
        abort(404, str(exc))
    return Response(
        serializers.statements_csv(rows),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={ticker}_{fiscal_period}.csv"},
    )


@bp.get("/REST/<ticker>_<fiscal_period>")
def statements_json(ticker: str, fiscal_period: str):
    try:
        company, rows = _period_statements(ticker, fiscal_period)
    except AnalysisError as exc:
        return {"error": str(exc)}, 404
    return serializers.statements_json(company, ticker, fiscal_period, rows)


@bp.get("/ticker_search")
def ticker_search():
    return render_template("ticker_search.html", companies=current_app.config["DRAUPNIR_TICKERS"]())


@bp.get("/valuation/<name>")
def valuation(name: str):
    model = MODELS.get(name)
    if model is None:
        abort(404)
    defaults = model.default_params()
    form = {"ticker": request.args.get("ticker", "").strip().lower(),
            "period": request.args.get("period", "").strip().upper()}
    form.update({key: request.args.get(key, "" if value is None else str(value)) for key, value in defaults.items()})
    context = {"model": model, "params": defaults, "form": form}
    if not form["ticker"]:
        return render_template("valuation.html", **context)
    try:
        params = model.parse_params({key: form[key] for key in defaults})
        data = _company(form["ticker"])
        form["period"] = form["period"] or data.latest_period
        result = model.calculate(form["ticker"], form["period"], data.financials, current_app.config["DRAUPNIR_PRICE"],
                                 params, current_app.config["DRAUPNIR_CONSENSUS"], current_app.config["DRAUPNIR_CAPM"])
    except AnalysisError as exc:
        return render_template("valuation.html", message=str(exc), **context), 422
    quote = _quote(form["ticker"])
    if "price" in quote:
        quote["verdict"] = verdict(result.intrinsic_value, quote["price"])
    return render_template("valuation.html", company=data.company, result=result, quote=quote, **context)


@bp.get("/graham")
def graham_rating():
    ticker = request.args.get("ticker", "").strip().lower()
    margin = {"basis": request.args.get("margin", graham.PAST_10)}
    if not ticker:
        return render_template("graham.html", ticker="", margin=margin)
    listing, listing_note = None, None
    try:
        data = _company(ticker)
        try:
            listing = current_app.config["DRAUPNIR_LISTING"](ticker)
        except AnalysisError as exc:
            listing_note = str(exc)
        rating = graham.rate(ticker, data.company["name"], data.company["sic"], data.financials,
                             current_app.config["DRAUPNIR_QUOTE"], listing, current_app.config["DRAUPNIR_WARRANT_PRICE"],
                             current_app.config["DRAUPNIR_AAA_YIELD"], margin["basis"])
    except AnalysisError as exc:
        return render_template("graham.html", ticker=ticker, margin=margin, message=str(exc)), 404
    return render_template("graham.html", ticker=ticker, company=data.company, rating=rating,
                           listing_note=listing_note, margin=margin)



@bp.get("/ratios")
def key_ratios():
    ticker = request.args.get("ticker", "").strip().lower()
    standard = request.args.get("standard", ratios.MODERN)
    if not ticker:
        return render_template("ratios.html", ticker="", standard=standard)
    try:
        data = _company(ticker)
        price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
        report = ratios.compute(ticker, data.latest_period, data.financials, price, day, standard,
                                current_app.config["DRAUPNIR_WARRANT_PRICE"], _capm(ticker, day))
    except AnalysisError as exc:
        return render_template("ratios.html", ticker=ticker, standard=standard, message=str(exc)), 404
    industry = current_app.config["DRAUPNIR_INDUSTRY"]
    if industry is not None:
        report = ratios.with_industry(report, industry.lookup(ticker))
    return render_template("ratios.html", ticker=ticker, standard=standard, company=data.company, report=report,
                           consensus=_consensus_line(ticker))


@bp.get("/fund")
def fund_page():
    """A fund's (ETF's) holdings from its latest N-PORT filing, beside Yahoo's profile of the fund. Stock and bond
    funds are analyzed; any other fund (commodity, crypto, leveraged, allocation) gets its price, profile and beta."""
    ticker = request.args.get("ticker", "").strip().lower()
    funds = current_app.config["DRAUPNIR_FUNDS"]
    if not ticker:
        return render_template("fund.html", ticker="")
    if funds is None:
        return render_template("fund.html", ticker=ticker, message="No fund data on this server."), 404
    try:
        holdings = funds.get(ticker)
    except AnalysisError as exc:
        return render_template("fund.html", ticker=ticker, message=str(exc)), 404
    profile, profile_note = None, None
    lookup = current_app.config["DRAUPNIR_FUND_PROFILE"]
    if lookup is not None:
        try:
            profile = lookup(ticker)
        except AnalysisError as exc:
            profile_note = str(exc)
    kind = fund.kind(holdings, profile.category if profile else None)
    bond = bonds.summarize(holdings) if kind == BOND_FUND else None
    quote = _quote(ticker)
    premium = (quote["price"] / profile.nav - 1) if profile and profile.nav and "price" in quote else None
    capm = _capm(ticker, quote["date"]) if "date" in quote else None
    return render_template("fund.html", ticker=ticker, kind=kind, holdings=holdings,
                           summary=fund.summarize(holdings) if kind != OTHER_FUND else None,
                           bond=bond, expected=bonds.expected_return(bond, profile.expense_ratio if profile else None)
                           if bond else None, profile=profile, profile_note=profile_note, quote=quote, premium=premium, capm=capm)


@bp.route("/portfolio", methods=["GET", "POST"])
def portfolio_page():
    """An uploaded positions export analyzed: holdings, concentration warnings, beta, Sharpe and other risk measures.
    The file is read in memory and kept nowhere."""
    if request.method == "GET":
        return render_template("portfolio.html")
    analyze = current_app.config["DRAUPNIR_PORTFOLIO"]
    upload = request.files.get("positions")
    try:
        if analyze is None:
            raise AnalysisError("No portfolio analysis on this server.")
        if upload is None or not upload.filename:
            raise AnalysisError("Choose a positions export (CSV) to upload.")
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AnalysisError("The file is not a text (CSV) positions export.") from exc
        listed = {entry["ticker"] for entry in current_app.config["DRAUPNIR_TICKERS"]()}
        held = portfolio.parse_positions(text, lambda symbol: symbol.lower().replace(".", "-") in listed)
        report = analyze(held, date.today())
    except AnalysisError as exc:
        return render_template("portfolio.html", message=str(exc)), 422
    return render_template("portfolio.html", report=report, filename=upload.filename)


@bp.app_errorhandler(413)
def upload_too_large(exc):
    """An upload over MAX_CONTENT_LENGTH (only the portfolio page takes uploads)."""
    return render_template("portfolio.html", message="The file is too large for a positions export (1 MB at most)."), 413


@bp.get("/data_manual")
def data_manual():
    return render_template("data_manual.html")


@bp.get("/compounding_interest")
def compounding_interest():
    return render_template("compounding_interest.html")


MAX_SUMMARY_TICKERS = 4


@bp.get("/financial_summary")
def financial_summary_table():
    """The Intelligent Investor's chapter 18 table, one column per ticker, each followed by its related
    company (closest in size in its Yahoo industry), as Graham compared pairs. Companies given in
    `compare` replace the related companies."""
    text = request.args.get("tickers", "").strip().lower()
    compare_text = request.args.get("compare", "").strip().lower()
    tickers = _ticker_list(text)
    result = financial_summary.compare(tickers, _ticker_list(compare_text), _summary,
                                       current_app.config["DRAUPNIR_INDUSTRY_COMPANIES"])
    summaries = list(result.summaries)
    status = 404 if tickers and not summaries else 200
    return render_template("financial_summary.html", tickers=text, compare=compare_text, summaries=summaries,
                           related_to=result.related_to,
                           rows=financial_summary.rows(summaries) if summaries else [],
                           message="; ".join(result.errors) or None), status


def _ticker_list(text: str) -> list[str]:
    """'ko, pep' -> ['ko', 'pep']: distinct, at most MAX_SUMMARY_TICKERS."""
    return list(dict.fromkeys(text.replace(",", " ").split()))[:MAX_SUMMARY_TICKERS]


def _summary(ticker: str):
    data = _company(ticker)
    price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    try:
        listing = current_app.config["DRAUPNIR_LISTING"](ticker)
    except AnalysisError:
        listing = None          # "dividends since" falls back to SEC's fiscal years
    return financial_summary.summarize(ticker, data.company["name"], data.financials, price, day, listing,
                                       current_app.config["DRAUPNIR_WARRANT_PRICE"], _consensus(ticker))
