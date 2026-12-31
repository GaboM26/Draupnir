"""JSON API under /api: what each page of the web UI (frontend/) shows, as data.

Every answer is JSON. AnalysisError (unknown ticker, period not loaded, missing line item, no price) is
{"error": message} with 404 (422 for a valuation's or an upload's input); a ticker that is a fund adds
"fund_ticker", so the frontend can send the user to the fund page (key off it, not the status). Other HTTP errors
under /api (400 when no ticker is given, unknown path, wrong method, a crash) are {"error"} with their status too.
Inside a page, a value that may be missing for a reason (today's price, the consensus, beta) is either its data or
{"error": reason}, never a bare string. Models are serialized with serializers.to_json: fields plus properties.
"""

from dataclasses import replace

from flask import Blueprint, Response, abort, current_app, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from draupnir.api import pages, serializers
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.services import graham, ratios
from draupnir.services.valuation import MODELS

api = Blueprint("api", __name__, url_prefix="/api")

PREFIX = "/api"


def is_api(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def error(message: str, status: int, **extra) -> tuple[dict, int]:
    return {"error": message, **extra}, status


def analysis_error(exc: AnalysisError, status: int = 404) -> tuple[dict, int]:
    extra = {"fund_ticker": exc.ticker} if isinstance(exc, FundTickerError) else {}
    return error(str(exc), status, **extra)


api.register_error_handler(AnalysisError, analysis_error)


@api.app_errorhandler(HTTPException)
def http_error(exc: HTTPException):
    """{"error"} for HTTP errors under /api (unknown path, wrong method, a crash: 500); other paths keep Flask's page."""
    if not is_api(request.path):
        return exc
    headers = [("Allow", ", ".join(exc.valid_methods))] if getattr(exc, "valid_methods", None) else []
    return {"error": exc.description if exc.code != 500 else "Internal server error."}, exc.code or 500, headers


@api.app_errorhandler(RequestEntityTooLarge)
def upload_too_large(exc: RequestEntityTooLarge):
    """An upload over MAX_CONTENT_LENGTH (only the portfolio takes uploads)."""
    if not is_api(request.path):
        return exc
    return error("The file is too large for a positions export (1 MB at most).", 413)


def _reason(value):
    """A value or why there is none (a string), as data or {"error": reason}."""
    return {"error": value} if isinstance(value, str) else value


def _ticker() -> str:
    return request.args.get("ticker", "").strip().lower()


def _required_ticker() -> str:
    ticker = _ticker()
    if not ticker:
        abort(400, "Give a ticker.")
    return ticker


def _annual() -> bool:
    basis = request.args.get("basis", "annual")
    if basis not in ("annual", "quarterly"):
        abort(400, "basis is annual or quarterly.")
    return basis == "annual"


def _period(ticker: str, annual: bool) -> str:
    """The requested fiscal year or quarter, else the company's latest."""
    data = pages.company(ticker)
    return request.args.get("period", "").strip().upper() or (data.latest_year if annual else data.latest_period)


@api.get("/tickers")
def tickers():
    return serializers.to_json(current_app.config["DRAUPNIR_TICKERS"]())


@api.get("/search")
def search():
    """?q=: stocks and ETFs matching a ticker or a name, best first: [{ticker, name, kind: "stock" or "fund"}]."""
    return serializers.to_json(pages.search(request.args.get("q", "").strip()))


@api.get("/company")
def company():
    """?ticker=: the company, its latest loaded period and today's price. A fund answers with fund_ticker."""
    return serializers.to_json(pages.overview(_required_ticker()))


@api.get("/statements")
def statements():
    """?ticker=&basis=annual|quarterly&period=2025|2025Q3: five periods back from `period` (blank: the latest)."""
    ticker = _required_ticker()
    annual = _annual()
    page = pages.statements(ticker, _period(ticker, annual), annual)
    page["tables"] = {stmt: rows[serializers.EXPORT_COLUMNS] for stmt, rows in page["tables"].items()}
    return serializers.to_json(page)


@api.get("/statements/csv")
def statements_csv():
    ticker = _required_ticker()
    annual = _annual()
    period = _period(ticker, annual)
    _, _, rows = pages.statement_rows(ticker, period, annual)
    filename = f"{ticker}_{period}_{'annual' if annual else 'quarterly'}.csv"
    return Response(serializers.statements_csv(rows), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@api.get("/valuation/<name>")
def valuation(name: str):
    """The model and its default parameters; with ?ticker= (and period, parameters) the company valued."""
    model = MODELS.get(name)
    if model is None:
        return error(f"No valuation model named {name}.", 404)
    data = {"model": {"name": model.name, "label": model.label, "params": model.default_params(), "blank": model.blank}}
    form = pages.valuation_form(model, request.args)
    if form["ticker"]:
        try:
            data.update(pages.valuation(model, form))
        except AnalysisError as exc:
            return analysis_error(exc, 422)
    return serializers.to_json(data)


@api.get("/graham")
def graham_rating():
    """?ticker=&margin= (earning power basis: past10, the default, or past5)."""
    return serializers.to_json(pages.graham(_required_ticker(), request.args.get("margin", graham.PAST_10)))


@api.get("/graham/finder")
def graham_finder():
    """How far the search for companies Graham would grade is, and the last finished one's results."""
    return serializers.to_json(pages.graham_finder().status())


@api.post("/graham/finder")
def start_graham_finder():
    """Start a search (about 40 minutes; nothing when one is running); answers as the GET.
    Not for another website open in the browser."""
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        abort(403, "Start a search from Draupnir's own page.")
    finder = pages.graham_finder()
    finder.start()
    return serializers.to_json(finder.status()), 202


@api.get("/ratios")
def key_ratios():
    """?ticker=&standard= (modern, the default, or graham). Industry medians are a request of their own: /industry."""
    return serializers.to_json(pages.ratios(_required_ticker(), request.args.get("standard", ratios.MODERN)))


@api.get("/industry")
def industry():
    """?ticker=: the industry medians of the key ratios, medians[ratio name] = [median, number of peers]. The first
    request for an industry takes a minute or two (up to 20 companies from SEC); if state is still "loading", ask again."""
    return serializers.to_json(pages.industry(_required_ticker()))


@api.get("/financials")
def financials():
    """?ticker=: a financial company's measures as groups of ratios; one request per company compared."""
    return serializers.to_json(pages.financials(_required_ticker()))


@api.get("/financials/peers")
def financials_peers():
    """?ticker=: whom a financial company is compared with: {name, tickers}."""
    return serializers.to_json(pages.financials_peers(_required_ticker()))


@api.get("/fund")
def fund():
    """?ticker=: the fund's kind, holdings report, summary, bonds, profile, price and beta. The full list of holdings
    is left out (thousands of bonds); summary.largest has the largest."""
    page = pages.fund(_required_ticker())
    if page["holdings"] is not None:                # dropped before serializing: BND lists 10,000+ bonds
        page["holdings"] = replace(page["holdings"], holdings=())
    if page["summary"] is not None:
        page["summary"] = replace(page["summary"], holdings=page["holdings"])
    page["capm"] = _reason(page["capm"])
    data = serializers.to_json(page)
    for part in (data["holdings"], data["summary"]):   # the empty list; the summary's copy of data["holdings"]
        if part is not None:
            part.pop("holdings")
    return data


@api.get("/fund/breakdown")
def fund_breakdown():
    """?ticker=: a stock fund's sectors beside the S&P 500's, each with the industries of its largest holdings."""
    return serializers.to_json(pages.fund_breakdown(_required_ticker()))


@api.get("/fund/risk")
def fund_risk():
    """?ticker=: the fund's risk and return over up to 60 months, beside the S&P 500's."""
    return serializers.to_json(pages.fund_risk(_required_ticker()))


@api.get("/correlation")
def correlation():
    """?ticker=&with=: the correlation of two stocks' or funds' monthly returns over up to 60 months, and the returns."""
    ticker, other = _required_ticker(), request.args.get("with", "").strip().lower()
    if not other:
        abort(400, "Give a second ticker, as with=.")
    if ticker.replace(".", "-") == other.replace(".", "-"):     # brk.b and brk-b are one share class
        abort(400, "Give two different tickers.")
    return serializers.to_json(pages.correlation(ticker, other))


@api.post("/portfolio")
def portfolio():
    """multipart/form-data with the export in field "positions"."""
    upload = request.files.get("positions")
    try:
        report = pages.portfolio(upload)
    except AnalysisError as exc:
        return analysis_error(exc, 422)
    report = replace(report, holdings=tuple(replace(h, beta=_reason(h.beta)) for h in report.holdings))
    return serializers.to_json({"filename": upload.filename, "report": report})


@api.get("/financial_summary")
def financial_summary():
    """?tickers=ko pep&compare=: one column per company; companies without figures are listed in errors. 404 when
    none has figures. rows[i] labels the table's row i, which is summaries[j].figures[i] for each company j."""
    tickers = pages.ticker_list(request.args.get("tickers", "").strip().lower())
    if not tickers:
        abort(400, "Give at least one ticker.")
    page = pages.financial_summary(tickers, pages.ticker_list(request.args.get("compare", "").strip().lower()))
    page["rows"] = [{"key": first.key, "label": first.label, "section": first.section} for first, _ in page["rows"]]
    data = serializers.to_json(page)
    return (data, 404) if not page["summaries"] else data
