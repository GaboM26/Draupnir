"""Localhost web UI and HTTP API (Flask application factory)."""

from collections.abc import Callable
from datetime import date

from flask import Flask

from draupnir.models.graham import ListingHistory
from draupnir.services.storage import CompanyStore
from draupnir.services.valuation import PriceLookup

ListingLookup = Callable[[str], ListingHistory]
"""ticker -> Yahoo trading record; AnalysisError when Yahoo has none."""

QuoteLookup = Callable[[str], tuple[float, date]]
"""ticker -> (latest price, its date); AnalysisError when Yahoo has none."""

TickerList = Callable[[], list[dict]]
"""() -> every ticker SEC lists, as {"ticker", "name"} dicts."""


def create_app(companies: CompanyStore, price: PriceLookup, quote: QuoteLookup, listing: ListingLookup,
               tickers: TickerList) -> Flask:
    """`companies` holds company data in memory and fetches it from SEC on demand; `price` (close on
    a date), `quote` (latest price) and `listing` (trading record) come from Yahoo; `tickers` lists
    SEC's tickers."""
    app = Flask(__name__)
    app.config["DRAUPNIR_COMPANIES"] = companies
    app.config["DRAUPNIR_PRICE"] = price
    app.config["DRAUPNIR_QUOTE"] = quote
    app.config["DRAUPNIR_LISTING"] = listing
    app.config["DRAUPNIR_TICKERS"] = tickers

    from draupnir.api.routes import bp

    app.register_blueprint(bp)
    return app
