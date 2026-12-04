"""Draupnir entry point. Every way of running the project starts here."""

import argparse
import logging

import pandas as pd

from draupnir.clients.sec import SecClient
from draupnir.config import Settings, load_settings
from draupnir.models.errors import AnalysisError
from draupnir.services import ingest, storage

log = logging.getLogger("draupnir")


def load_company(ticker: str, sec: SecClient) -> tuple[dict, pd.DataFrame]:
    """Fetch one company's filings from SEC and turn them into a company row and statement rows,
    per-share figures restated for stock splits (Yahoo Finance's split history)."""
    from draupnir.clients import yahoo

    cik = sec.cik_for(ticker)
    if cik is None:
        raise AnalysisError(f"{ticker.upper()} is not in SEC's ticker list.")
    company, financials = ingest.parse_company(sec.submissions(cik), sec.company_facts(cik), ingest.load_tag_map(),
                                               ticker, yahoo.splits(ticker))
    log.info("%s (CIK %d): %d statement rows, latest %s %s%s",
             ticker, cik, len(financials), company.get("form"), company.get("fy"), company.get("fp"))
    return company, financials


def _company_store(settings: Settings) -> storage.CompanyStore:
    sec = SecClient(settings.require_sec_user_agent())
    return storage.CompanyStore(lambda ticker: load_company(ticker, sec))


def _serve(args: argparse.Namespace) -> int:
    from draupnir.api import create_app
    from draupnir.clients import yahoo

    settings = load_settings()
    sec = SecClient(settings.require_sec_user_agent())
    app = create_app(
        storage.CompanyStore(lambda ticker: load_company(ticker, sec)),
        price=yahoo.closing_price,
        quote=yahoo.latest_price,
        listing=yahoo.listing_history,
        tickers=sec.tickers,
    )
    app.run(host="127.0.0.1", port=args.port, debug=args.debug)
    return 0


def _discord(args: argparse.Namespace) -> int:
    from draupnir import bot
    from draupnir.clients import yahoo

    settings = load_settings()
    token, users = settings.require_discord()
    sources = bot.Sources(_company_store(settings), price=yahoo.closing_price, quote=yahoo.latest_price,
                          listing=yahoo.listing_history)
    bot.create_client(sources, users).run(token, log_handler=None)   # logging is set up in main()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="draupnir", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the localhost web UI")
    serve.add_argument("--port", type=int, default=5000)
    serve.add_argument("--debug", action="store_true")
    serve.set_defaults(handler=_serve)

    discord = commands.add_parser("discord", help="run the Discord bot (!graham, !dcf, !pe, !summary, !help)")
    discord.set_defaults(handler=_discord)

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return args.handler(args)
