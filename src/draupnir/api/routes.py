"""HTTP routes. Thin: parse the request, call services, render a template.

AnalysisError (unknown ticker, period not loaded, missing line item, no price) is the expected
"no answer" case and is shown to the user; anything else is a bug and surfaces as a 500.
"""

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, url_for

from draupnir.api import serializers
from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.valuation import verdict
from draupnir.services import financial_summary, graham, ratios, storage
from draupnir.services.valuation import MODELS

bp = Blueprint("main", __name__)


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
        result = model.calculate(form["ticker"], form["period"], data.financials, current_app.config["DRAUPNIR_PRICE"], params)
    except AnalysisError as exc:
        return render_template("valuation.html", message=str(exc), **context), 422
    quote = _quote(form["ticker"])
    if "price" in quote:
        quote["verdict"] = verdict(result.intrinsic_value, quote["price"])
    return render_template("valuation.html", company=data.company, result=result, quote=quote, **context)


@bp.get("/graham")
def graham_rating():
    ticker = request.args.get("ticker", "").strip().lower()
    if not ticker:
        return render_template("graham.html", ticker="")
    listing, listing_note = None, None
    try:
        data = _company(ticker)
        try:
            listing = current_app.config["DRAUPNIR_LISTING"](ticker)
        except AnalysisError as exc:
            listing_note = str(exc)
        rating = graham.rate(ticker, data.company["name"], data.company["sic"], data.financials,
                             current_app.config["DRAUPNIR_QUOTE"], listing, current_app.config["DRAUPNIR_WARRANT_PRICE"])
    except AnalysisError as exc:
        return render_template("graham.html", ticker=ticker, message=str(exc)), 404
    return render_template("graham.html", ticker=ticker, company=data.company, rating=rating, listing_note=listing_note)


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
                                current_app.config["DRAUPNIR_WARRANT_PRICE"])
    except AnalysisError as exc:
        return render_template("ratios.html", ticker=ticker, standard=standard, message=str(exc)), 404
    industry = current_app.config["DRAUPNIR_INDUSTRY"]
    if industry is not None:
        report = ratios.with_industry(report, industry.lookup(ticker))
    return render_template("ratios.html", ticker=ticker, standard=standard, company=data.company, report=report)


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
    compare = [c for c in _ticker_list(compare_text) if c not in tickers]
    summaries = []
    related_to: dict[str, str] = {}       # compared company -> "closest in size to KO in Beverages" / "your choice"
    errors = []
    for ticker in tickers + compare:
        try:
            summaries.append(_summary(ticker))
        except AnalysisError as exc:
            errors.append(f"{ticker.upper()}: {exc}")
            continue
        if ticker in compare:
            related_to[ticker] = "chosen for comparison"
            continue
        if compare_text:
            continue                      # the chosen companies replace the related ones
        try:
            related = _related_summary(ticker, tickers + [s.ticker for s in summaries])
        except AnalysisError as exc:
            errors.append(f"No related company for {ticker.upper()}: {exc}")
            continue
        if related is not None:
            summary, industry = related
            summaries.append(summary)
            related_to[summary.ticker] = f"closest in size to {ticker.upper()} in {industry}"
    status = 404 if tickers and not summaries else 200
    return render_template("financial_summary.html", tickers=text, compare=compare_text, summaries=summaries,
                           related_to=related_to,
                           rows=financial_summary.rows(summaries) if summaries else [],
                           message="; ".join(errors) or None), status


def _ticker_list(text: str) -> list[str]:
    """'ko, pep' -> ['ko', 'pep']: distinct, at most MAX_SUMMARY_TICKERS."""
    return list(dict.fromkeys(text.replace(",", " ").split()))[:MAX_SUMMARY_TICKERS]


RELATED_TRIES = 3   # companies tried, closest in size first, until one has SEC figures


def _related_summary(ticker: str, shown: list[str]) -> tuple[object, str] | None:
    """(summary of the related company, industry name); None when the app has no industry lookup."""
    lookup = current_app.config["DRAUPNIR_INDUSTRY_COMPANIES"]
    if lookup is None:
        return None
    industry, companies = lookup(ticker)
    candidates = [c.replace("-", ".") for c in financial_summary.related_companies(ticker, companies)]  # BRK-B -> BRK.B
    candidates = [c for c in candidates if c not in shown][:RELATED_TRIES]
    if not candidates:
        raise AnalysisError(f"{ticker.upper()} is not among the largest companies Yahoo Finance lists in {industry}.")
    skipped = []
    for candidate in candidates:
        try:
            return _summary(candidate), industry
        except AnalysisError as exc:
            skipped.append(f"{candidate.upper()} ({exc})")
    raise AnalysisError(f"none of the closest in {industry} has SEC figures: {'; '.join(skipped)}")


def _summary(ticker: str):
    data = _company(ticker)
    price, day = current_app.config["DRAUPNIR_QUOTE"](ticker)
    try:
        listing = current_app.config["DRAUPNIR_LISTING"](ticker)
    except AnalysisError:
        listing = None          # "dividends since" falls back to SEC's fiscal years
    return financial_summary.summarize(ticker, data.company["name"], data.financials, price, day, listing,
                                       current_app.config["DRAUPNIR_WARRANT_PRICE"])
