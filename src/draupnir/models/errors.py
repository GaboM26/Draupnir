"""Errors that are an expected answer to a request, not a bug."""


class AnalysisError(Exception):
    """The request cannot be answered (unknown ticker, period not loaded, missing line item,
    no price, invalid parameter). The message is shown to the user as-is."""


class FundTickerError(AnalysisError):
    """A company was asked for, but the ticker is a fund (an ETF): its page is the fund page."""

    def __init__(self, ticker: str):
        super().__init__(f"{ticker.upper()} is a fund, not an operating company: see its Fund page "
                         f"(or `!summary {ticker.lower()}` in Discord).")
        self.ticker = ticker.lower()
