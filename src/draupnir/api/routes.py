"""HTTP routes. Thin: parse the request, call services, render a template.

AnalysisError (unknown ticker, period not loaded, missing line item, no price) is the expected
"no answer" case and is shown to the user; anything else is a bug and surfaces as a 500.

The company last shown (and its fiscal period, when one was chosen) is remembered in a cookie, and the
navigation links carry it, so moving between pages keeps the company loaded.
"""

import re

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, url_for

from draupnir.api import endpoints, pages, serializers
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.services import graham, ratios
from draupnir.services.valuation import MODELS

bp = Blueprint("main", __name__)

TICKER_COOKIE = "draupnir_ticker"
PERIOD_COOKIE = "draupnir_period"
FISCAL_PERIOD = re.compile(r"\d{4}Q[1-4]")


def _requested() -> tuple[str, str]:
    """(ticker, fiscal period) this request asks for, "" where none: query string or path; the
    financial summary's first ticker."""
    view = request.view_args or {}
    summary = pages.ticker_list(request.args.get("tickers", "").lower())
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


@bp.get("/")
def index():
    ticker = request.args.get("ticker", "").strip().lower()
    period = request.args.get("period", "").strip().upper()
    if not ticker:
        return render_template("index.html", period=period, models=MODELS)
    if not period:
        try:
            period = pages.company(ticker).latest_period
        except FundTickerError:
            return redirect(url_for("main.fund_page", ticker=ticker))
        except AnalysisError as exc:
            return render_template("index.html", period=period, models=MODELS, ticker=ticker, message=str(exc)), 404
    return redirect(url_for("main.statements", ticker=ticker, fiscal_period=period))


@bp.get("/data_query/<ticker>_<fiscal_period>")
def statements(ticker: str, fiscal_period: str):
    try:
        page = pages.statements(ticker, fiscal_period)
    except AnalysisError as exc:
        return render_template("index.html", period=fiscal_period, models=MODELS, ticker=ticker, message=str(exc)), 404
    return render_template("statements.html", **page)


@bp.get("/data_query/download_csv/<ticker>_<fiscal_period>")
def statements_csv(ticker: str, fiscal_period: str):
    try:
        _, rows = pages.period_statements(ticker, fiscal_period)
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
        company, rows = pages.period_statements(ticker, fiscal_period)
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
    form = pages.valuation_form(model, request.args)
    context = {"model": model, "params": model.default_params(), "form": form}
    if not form["ticker"]:
        return render_template("valuation.html", **context)
    try:
        page = pages.valuation(model, form)
    except AnalysisError as exc:
        return render_template("valuation.html", message=str(exc), **context), 422
    return render_template("valuation.html", **page, **context)


@bp.get("/graham")
def graham_rating():
    ticker = request.args.get("ticker", "").strip().lower()
    margin = {"basis": request.args.get("margin", graham.PAST_10)}
    if not ticker:
        return render_template("graham.html", ticker="", margin=margin)
    try:
        page = pages.graham(ticker, margin["basis"])
    except AnalysisError as exc:
        return render_template("graham.html", ticker=ticker, margin=margin, message=str(exc)), 404
    return render_template("graham.html", ticker=ticker, margin=margin, **page)


@bp.get("/ratios")
def key_ratios():
    ticker = request.args.get("ticker", "").strip().lower()
    standard = request.args.get("standard", ratios.MODERN)
    if not ticker:
        return render_template("ratios.html", ticker="", standard=standard)
    try:
        page = pages.with_industry(pages.ratios(ticker, standard), ticker)
    except AnalysisError as exc:
        return render_template("ratios.html", ticker=ticker, standard=standard, message=str(exc)), 404
    return render_template("ratios.html", ticker=ticker, standard=standard, **page)


@bp.get("/fund")
def fund_page():
    ticker = request.args.get("ticker", "").strip().lower()
    if not ticker:
        return render_template("fund.html", ticker="")
    try:
        page = pages.fund(ticker)
    except AnalysisError as exc:
        return render_template("fund.html", ticker=ticker, message=str(exc)), 404
    return render_template("fund.html", ticker=ticker, **page)


@bp.route("/portfolio", methods=["GET", "POST"])
def portfolio_page():
    if request.method == "GET":
        return render_template("portfolio.html")
    upload = request.files.get("positions")
    try:
        report = pages.portfolio(upload)
    except AnalysisError as exc:
        return render_template("portfolio.html", message=str(exc)), 422
    return render_template("portfolio.html", report=report, filename=upload.filename)


@bp.app_errorhandler(413)
def upload_too_large(exc):
    """An upload over MAX_CONTENT_LENGTH (only the portfolio page takes uploads). A handler for one status code wins
    over endpoints.http_error, so this one answers /api itself; any other app-wide status handler must do the same."""
    message = "The file is too large for a positions export (1 MB at most)."
    if endpoints.is_api(request.path):
        return {"error": message}, 413
    return render_template("portfolio.html", message=message), 413


@bp.get("/data_manual")
def data_manual():
    return render_template("data_manual.html")


@bp.get("/compounding_interest")
def compounding_interest():
    return render_template("compounding_interest.html")


@bp.get("/financial_summary")
def financial_summary_table():
    text = request.args.get("tickers", "").strip().lower()
    compare_text = request.args.get("compare", "").strip().lower()
    tickers = pages.ticker_list(text)
    page = pages.financial_summary(tickers, pages.ticker_list(compare_text))
    status = 404 if tickers and not page["summaries"] else 200
    return render_template("financial_summary.html", tickers=text, compare=compare_text, summaries=page["summaries"],
                           related_to=page["related_to"], rows=page["rows"],
                           message="; ".join(page["errors"]) or None), status
