"""JSON API under /api: the same pages as routes.py, as data for the frontend.

Every answer is JSON. AnalysisError (unknown ticker, period not loaded, missing line item, no price) is
{"error": message} with 404 (422 for a valuation's or an upload's input); a ticker that is a fund adds
"fund_ticker", so the frontend can send the user to the fund page. Other HTTP errors under /api (400 when no
ticker is given, unknown path, wrong method, a crash) are {"error"} with their status too. Models are serialized with serializers.to_json: fields plus properties.
"""

from flask import Blueprint, Response, abort, current_app, request
from werkzeug.exceptions import HTTPException

from draupnir.api import pages, serializers
from draupnir.models.errors import AnalysisError, FundTickerError
from draupnir.services import graham, ratios
from draupnir.services.valuation import MODELS

api = Blueprint("api", __name__, url_prefix="/api")

PREFIX = "/api/"


def error(message: str, status: int, **extra) -> tuple[dict, int]:
    return {"error": message, **extra}, status


def analysis_error(exc: AnalysisError, status: int = 404) -> tuple[dict, int]:
    extra = {"fund_ticker": exc.ticker} if isinstance(exc, FundTickerError) else {}
    return error(str(exc), status, **extra)


api.register_error_handler(AnalysisError, analysis_error)


@api.app_errorhandler(HTTPException)
def http_error(exc: HTTPException):
    """{"error"} for HTTP errors under /api (unknown path, wrong method, a crash: 500); other paths keep Flask's page."""
    if not request.path.startswith(PREFIX):
        return exc
    return error(exc.description if exc.code != 500 else "Internal server error.", exc.code or 500)


def _ticker() -> str:
    return request.args.get("ticker", "").strip().lower()


def _required_ticker() -> str:
    ticker = _ticker()
    if not ticker:
        abort(400, "Give a ticker.")
    return ticker


def _period(ticker: str) -> str:
    """The requested fiscal period, else the company's latest loaded."""
    return request.args.get("period", "").strip().upper() or pages.company(ticker).latest_period


@api.get("/tickers")
def tickers():
    return serializers.to_json(current_app.config["DRAUPNIR_TICKERS"]())


@api.get("/statements")
def statements():
    """?ticker=&period= (blank period: the latest loaded)."""
    ticker = _required_ticker()
    page = pages.statements(ticker, _period(ticker))
    page["tables"] = {stmt: rows[serializers.EXPORT_COLUMNS] for stmt, rows in page["tables"].items()}
    return serializers.to_json(page)


@api.get("/statements/csv")
def statements_csv():
    ticker = _required_ticker()
    period = _period(ticker)
    _, rows = pages.period_statements(ticker, period)
    return Response(serializers.statements_csv(rows), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={ticker}_{period}.csv"})


@api.get("/valuation/<name>")
def valuation(name: str):
    """The model and its default parameters; with ?ticker= (and period, parameters) the company valued."""
    model = MODELS.get(name)
    if model is None:
        return error(f"No valuation model named {name}.", 404)
    data = {"model": {"name": model.name, "label": model.label, "params": model.default_params()}}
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


@api.get("/ratios")
def key_ratios():
    """?ticker=&standard= (modern, the default, or graham). While industry medians load, report.industry.state is
    "loading": ask again."""
    return serializers.to_json(pages.ratios(_required_ticker(), request.args.get("standard", ratios.MODERN)))


@api.get("/fund")
def fund():
    """?ticker=: the fund's kind, holdings report, summary, bonds, profile, price and beta. The full list of holdings
    is left out (thousands of bonds); summary.largest has the largest."""
    data = serializers.to_json(pages.fund(_required_ticker()))
    if data["holdings"] is not None:
        data["holdings"].pop("holdings")
    if data["summary"] is not None:
        data["summary"].pop("holdings")
    return data


@api.post("/portfolio")
def portfolio():
    """multipart/form-data with the export in field "positions"."""
    upload = request.files.get("positions")
    try:
        report = pages.portfolio(upload)
    except AnalysisError as exc:
        return analysis_error(exc, 422)
    return serializers.to_json({"filename": upload.filename, "report": report})


@api.get("/financial_summary")
def financial_summary():
    """?tickers=ko pep&compare=: one column per company; companies without figures are listed in errors. 404 when
    none has figures."""
    tickers = pages.ticker_list(request.args.get("tickers", "").strip().lower())
    if not tickers:
        abort(400, "Give at least one ticker.")
    page = pages.financial_summary(tickers, pages.ticker_list(request.args.get("compare", "").strip().lower()))
    page["rows"] = [{"label": first.label, "section": first.section, "cells": cells} for first, cells in page["rows"]]
    data = serializers.to_json(page)
    return (data, 404) if not page["summaries"] else data
