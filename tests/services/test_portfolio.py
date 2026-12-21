import math
import statistics
from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.fund import FundProfile
from draupnir.services import portfolio

EXPORT = "﻿" + """Account number,Account name,Symbol,Description,Quantity,Last price,Last price change,Current value,Today's gain/loss dollar,Today's gain/loss percent,Total gain/loss dollar,Total gain/loss percent,Percent of account,Cost basis total,Average cost basis,Type
X1,Main,SPAXX**,HELD IN MONEY MARKET,,,,$500.00,,,,,5.00%,,,Cash,
X1,Main,BRKB,BERKSHIRE HATHAWAY INC COM USD0.0033 CLASS B,4,$500.00,+$7.49,$2000.00,+$29.96,+1.30%,+$200.00,+10.00%,20.00%,$1800.00,$450.00,Cash,
X1,Main,AAA,AAA CORP,10,$300.00,-$0.81,$3000.00,-$12.96,-0.23%,-$100.00,-3.23%,30.00%,$3100.00,$310.00,Cash,
X2,IRA,AAA,AAA CORP,10,$300.00,-$0.81,$3000.00,-$12.96,-0.23%,+$500.00,+20.00%,30.00%,$2500.00,$250.00,Cash,
X2,IRA,Pending activity,,,,,$1500.00,,,,,,,,,

"The data and information in this spreadsheet is provided to you solely for your use."

"Date downloaded Dec-06-2026 12:23 p.m ET"
"""


LISTED = {"BRK.B", "AAA", "BBB", "GOOGL", "META", "MA", "UAA", "UA"}.__contains__


def test_parse_positions_sums_accounts_and_reads_cash_and_classes():
    found = portfolio.parse_positions(EXPORT, LISTED)
    assert found.as_of == date(2026, 12, 6)
    assert found.value == 10_000
    by_symbol = {p.symbol: p for p in found.positions}
    assert set(by_symbol) == {"AAA", "BRK.B", None}
    assert by_symbol["AAA"].quantity == 20 and by_symbol["AAA"].value == 6000 and by_symbol["AAA"].cost_basis == 5600
    assert by_symbol["BRK.B"].gain == 200 and by_symbol["BRK.B"].gain_rate == pytest.approx(200 / 1800)
    assert by_symbol[None].value == 2000 and by_symbol[None].cost_basis is None   # money market + pending activity
    assert found.positions[0].symbol == "AAA"     # largest first
    assert found.cost_basis == 7400 and found.gain == 600 and found.gain_rate == pytest.approx(600 / 7400)


def test_parse_positions_rejects_other_files_and_sets_options_aside():
    with pytest.raises(AnalysisError, match="not a positions export"):
        portfolio.parse_positions("a,b\n1,2\n")
    option = EXPORT.replace("X1,Main,AAA,AAA CORP", "X1,Main, -AAA270115C300,AAA JAN 15 2027 $300 CALL", 1)
    found = portfolio.parse_positions(option)
    assert [p.symbol for p in found.skipped] == ["-AAA270115C300"] and found.skipped[0].value == 3000
    assert found.value == 7000 and "-AAA270115C300" not in {p.symbol for p in found.positions}


def test_plain_ticker_ending_in_a_letter_is_not_a_share_class():
    for symbol, description in (("GOOGL", "ALPHABET INC CAP STK CL A"),
                                ("META", "META PLATFORMS INC CLASS A COMMON STOCK"),   # not MET.A (a preferred)
                                ("MA", "MASTERCARD INCORPORATED CL A"), ("UAA", "UNDER ARMOUR INC CL A")):
        text = EXPORT.replace("BRKB,BERKSHIRE HATHAWAY INC COM USD0.0033 CLASS B", f"{symbol},{description}")
        assert symbol in {p.symbol for p in portfolio.parse_positions(text, LISTED).positions}, symbol
    assert "BRKB" in {p.symbol for p in portfolio.parse_positions(EXPORT).positions}     # no ticker list: as written


def test_security_without_a_quantity_is_not_cash():
    text = EXPORT.replace("X1,Main,AAA,AAA CORP,10,", "X1,Main,AAA,AAA CORP,,")
    found = {p.symbol: p for p in portfolio.parse_positions(text, LISTED).positions}
    assert found["AAA"].value == 6000 and found[None].value == 2000


def test_parse_positions_caps_the_securities():
    header, *_ = EXPORT.split("\n", 1)
    symbols = [f"S{a}{b}" for a in "ABCDEFGHIJ" for b in "ABCDEFGHIJK"][:portfolio.MAX_POSITIONS + 1]
    rows = "\n".join(f"X1,Main,{s},CORP,1,$1.00,,$1.00,,,,,,$1.00,,Cash," for s in symbols)
    with pytest.raises(AnalysisError, match="more than 100 securities"):
        portfolio.parse_positions(f"{header}\n{rows}\n")


def _daily(monthly: list[float]) -> pd.Series:
    """Month-end closes (plus a starting close) as a daily series that monthly_returns turns back into `monthly`."""
    ends = pd.date_range("2021-12-31", periods=len(monthly) + 1, freq="ME")
    closes = [100.0]
    for r in monthly:
        closes.append(closes[-1] * (1 + r))
    return pd.Series(closes, index=[d.date() for d in ends])


MONTHS = 48
MARKET = [0.02 if i % 3 else -0.03 for i in range(MONTHS)]
STOCK_A = [2 * r for r in MARKET]                                    # beta 2
STOCK_B = [0.01 if i % 2 else -0.01 for i in range(MONTHS)]          # its own swings
T_BILL = 3.6                                                         # percent a year: 0.3% a month


def _closes(symbol, start, end):
    if symbol == portfolio.RISK_FREE:
        index = pd.date_range("2021-12-01", periods=MONTHS + 1, freq="MS").date
        return pd.Series(T_BILL, index=index)
    return _daily({"SPY": MARKET, "AAA": STOCK_A, "BBB": STOCK_B}[symbol])


def test_metrics_worked_example():
    market = pd.Series(MARKET, index=pd.period_range("2022-01", periods=MONTHS, freq="M"))
    rf = pd.Series(0.003, index=market.index)
    result = portfolio.metrics("aaa", market * 2, market, rf)
    excess = [2 * r - 0.003 for r in MARKET]
    assert result.beta.raw == 2.0
    assert result.sharpe == pytest.approx(statistics.mean(excess) * 12 / (statistics.stdev(excess) * math.sqrt(12)))
    downside = math.sqrt(sum(min(x, 0) ** 2 for x in excess) / MONTHS) * math.sqrt(12)
    assert result.sortino == pytest.approx(statistics.mean(excess) * 12 / downside)
    market_excess = statistics.mean(MARKET) * 12 - 0.036
    assert result.alpha == pytest.approx(statistics.mean(excess) * 12 - 2 * market_excess)
    assert result.correlation == pytest.approx(1.0)
    assert result.max_drawdown == pytest.approx(0.06)          # one -6% month, recovered by the next two
    itself = portfolio.metrics("spy", market, market, rf)
    assert itself.tracking_error is None and itself.information_ratio is None and itself.alpha == pytest.approx(0)


def test_analyze_weights_cash_and_risk_shares():
    held = portfolio.Portfolio((
        portfolio.Position("AAA", "AAA CORP", 10, 50.0, 500.0, 400.0),
        portfolio.Position("BBB", "BBB CORP", 10, 30.0, 300.0, 300.0),
        portfolio.Position(None, "Cash and money market", None, None, 200.0, None),
    ), None)
    report = portfolio.analyze(held, date(2025, 12, 31), _closes, is_fund=lambda symbol: symbol == "BBB")
    assert report.backtest.months == MONTHS and report.cash_weight == pytest.approx(0.2) and report.breakdown is None
    assert report.backtest.risk_free == pytest.approx(0.036) and report.backtest.excluded == ()
    assert report.herfindahl == pytest.approx((5 / 8) ** 2 + (3 / 8) ** 2)
    shares = [h.risk_share for h in report.holdings if h.risk_share is not None]
    assert sum(shares) == pytest.approx(1.0, abs=1e-3)          # cash adds almost nothing (a constant rate)
    expected = [0.5 * a + 0.3 * b + 0.2 * 0.003 for a, b in zip(STOCK_A, STOCK_B)]
    assert report.backtest.portfolio_metrics.beta.raw == pytest.approx(
        pd.Series(expected).cov(pd.Series(MARKET)) / pd.Series(MARKET).var(), abs=0.01)
    texts = " ".join(w.text for w in report.warnings)
    assert "AAA is 50.0%" in texts and "BBB is" not in texts     # a fund is not one company
    assert "effective positions" in texts and "Funds count as one position" in texts
    classified = portfolio.analyze(held, date(2025, 12, 31), _closes, is_fund=lambda symbol: symbol == "BBB",
                                   classify=lambda s: portfolio.Classification("Energy", "OIL"),
                                   fund_profile=lambda s: FundProfile(sectors=(("Energy", 1.0),)))
    assert {s.name: s.weight for s in classified.breakdown.sectors} == pytest.approx({"Energy": 0.8, "Cash": 0.2})


def test_holding_without_enough_prices_is_left_out_of_the_backtest():
    held = portfolio.Portfolio((
        portfolio.Position("AAA", "AAA CORP", 10, 50.0, 600.0, 400.0),
        portfolio.Position("BBB", "BBB CORP", 10, 30.0, 200.0, 300.0),
        portfolio.Position("CCC", "CCC CORP", 10, 30.0, 200.0, 300.0),
    ), None)

    def patchy(symbol, start, end):
        if symbol == "CCC":
            raise AnalysisError("Yahoo Finance has no prices for CCC")
        series = _closes(symbol, start, end)
        return series.tail(20) if symbol == "BBB" else series          # 19 months: too few

    report = portfolio.analyze(held, date(2025, 12, 31), patchy)
    assert [symbol for symbol, _ in report.backtest.excluded] == ["BBB", "CCC"]
    assert report.backtest.portfolio_metrics.beta.raw == pytest.approx(2.0, abs=0.01)   # AAA alone, scaled to 100%
    by_symbol = {h.position.symbol: h for h in report.holdings}
    assert by_symbol["AAA"].risk_share == pytest.approx(1.0) and by_symbol["CCC"].risk_share is None
    assert "no prices for CCC" in by_symbol["CCC"].beta and "AAA is 60.0%" in " ".join(w.text for w in report.warnings)


def test_no_backtest_without_market_prices_but_holdings_shown():
    held = portfolio.Portfolio((portfolio.Position("AAA", "AAA CORP", 1, 1.0, 1.0, 1.0),), None)

    def no_market(symbol, start, end):
        if symbol == "SPY":
            raise AnalysisError("Yahoo Finance is rate limiting")
        return _closes(symbol, start, end)

    report = portfolio.analyze(held, date(2025, 12, 31), no_market)
    assert report.backtest is None and "rate limiting" in report.backtest_note
    assert report.holdings[0].weight == 1.0 and report.holdings[0].beta == report.backtest_note
    assert report.effective_positions == pytest.approx(1.0)


def test_value_at_risk_is_not_negative():
    from draupnir.services import market

    calm = market.monthly_returns(_daily([0.01, 0.02] * 24))
    spy = market.monthly_returns(_daily(MARKET))
    assert portfolio.metrics("calm", calm, spy, spy * 0).var_95 == 0.0


def test_short_position_gain_is_proceeds_less_cost_to_buy_back():
    short = portfolio.Position("AAA", "AAA CORP", -12, 352.27, -4227.24, 4269.08)
    assert short.is_short and short.gain == pytest.approx(41.84) and short.gain_rate == pytest.approx(41.84 / 4269.08)


def test_breakdown_by_sector_with_industries_funds_cash_and_missing_data():
    from draupnir.models.portfolio import Classification, Holding, Position

    def held(symbol, weight, fund=False):
        position = Position(symbol, symbol or "cash", 1.0 if symbol else None, None, weight * 100, None)
        return Holding(position, weight, fund, None, None)

    classes = {"AAPL": Classification("Information Technology", "ELECTRONIC COMPUTERS"),
               "MSFT": Classification("Information Technology", "SERVICES-PREPACKAGED SOFTWARE"),
               "KO": Classification("Consumer Staples", "BOTTLED & CANNED SOFT DRINKS"),
               "XYZ": Classification(None, "BLANK CHECKS")}

    def classify(symbol):
        if symbol not in classes:
            raise AnalysisError(f"{symbol} is not in SEC's ticker list.")
        return classes[symbol]

    profiles = {"SPY": FundProfile(sectors=(("Information Technology", 0.75), ("Consumer Staples", 0.25)),
                                   stock_share=0.9995),     # the rest is rounding: no part of its own
                "AOR": FundProfile(sectors=(("Financials", 1.0),), stock_share=0.6, bond_share=0.35, cash_share=0.04,
                                   other_share=0.01)}

    def fund_profile(symbol):
        if symbol not in profiles:
            raise AnalysisError("no profile")
        return profiles[symbol]

    holdings = [held("AAPL", 0.2), held("MSFT", 0.1), held("KO", 0.1), held("XYZ", 0.05), held("ZZZ", 0.05),
                held("SPY", 0.2, fund=True), held("AOR", 0.1, fund=True), held("VEU", 0.1, fund=True), held(None, 0.1)]
    result = portfolio.breakdown(holdings, classify, fund_profile)

    weights = {s.name: s.weight for s in result.sectors}
    assert weights == pytest.approx({"Information Technology": 0.3 + 0.2 * 0.75 * 0.9995,
                                     "Consumer Staples": 0.1 + 0.2 * 0.25 * 0.9995, "Financials": 0.06, "Bonds": 0.035,
                                     "Cash": 0.104, "Other assets": 0.001, "No sector data": 0.2})
    tech = result.sectors[0]
    assert tech.name == "Information Technology" and [(p.name, p.holdings) for p in tech.industries] == [
        ("ELECTRONIC COMPUTERS", (("AAPL", 0.2),)), ("SERVICES-PREPACKAGED SOFTWARE", (("MSFT", 0.1),))]
    assert tech.funds == (("SPY", pytest.approx(0.149925)),)
    unknown = next(s for s in result.sectors if s.name == "No sector data")
    assert {p.name: p.holdings for p in unknown.industries} == {
        "BLANK CHECKS": (("XYZ", 0.05),), "No SEC industry": (("ZZZ", 0.05),)}
    assert unknown.funds == (("VEU", 0.1),)                                  # Yahoo has no profile
    cash = next(s for s in result.sectors if s.name == "Cash")
    assert [(p.name, p.weight) for p in cash.industries] == [("Cash and money market", 0.1)]
    assert cash.funds == (("AOR", pytest.approx(0.004)),)
    assert dict(result.market) == pytest.approx({"Information Technology": 0.75, "Consumer Staples": 0.25})
    assert (result.stocks, result.funds, result.cash) == pytest.approx((0.5, 0.4, 0.1))


def test_a_fund_that_borrows_counts_for_its_weight():
    from draupnir.models.portfolio import Holding, Position

    leveraged = FundProfile(sectors=(("Utilities", 1.0),), stock_share=0.0, bond_share=1.56, cash_share=-0.5601,
                            other_share=0.0001)
    holdings = [Holding(Position("PIMIX", "PIMCO INCOME", 1.0, None, 50.0, None), 0.5, True, None, None),
                Holding(Position(None, "cash", None, None, 50.0, None), 0.5, False, None, None)]
    result = portfolio.breakdown(holdings, lambda symbol: None, lambda symbol: leveraged)
    weights = {s.name: s.weight for s in result.sectors}
    assert set(weights) == {"Bonds", "Cash"}                   # nothing for the zero stocks and the rounding
    assert weights["Bonds"] == pytest.approx(0.78) and weights["Cash"] == pytest.approx(0.5 - 0.28005)
    assert sum(weights.values()) == pytest.approx(1, abs=0.001)


def test_fund_breakdown_opens_sectors_onto_the_largest_holdings():
    from draupnir.models.fund import FundHoldings, Holding
    from draupnir.services import fund

    def stock(ticker, weight, category="EC"):
        return Holding(ticker or "Unknown", "", None, None, ticker, 1.0, "NS", weight * 100, weight, category, "US")

    summary = fund.summarize(FundHoldings("Example", date(2026, 9, 30), 100.0, (
        stock("AAPL", 0.2), stock("MSFT", 0.1), stock("KO", 0.12), stock(None, 0.05), stock("ODD", 0.03),
        stock("FUT", 0.02, "DE")), "1"))
    classes = {"AAPL": ("Information Technology", "Consumer Electronics"), "MSFT": ("Information Technology", "Software"),
               "KO": ("Consumer Staples", "Beverages"), "FUT": ("Energy", "Oil")}
    profiles = {"ETF": FundProfile(sectors=(("Information Technology", 0.5), ("Consumer Staples", 0.1), ("Energy", 0.4)),
                                   stock_share=0.98, cash_share=0.02),
                "SPY": FundProfile(sectors=(("Energy", 0.03),))}

    def classify(ticker):
        if ticker not in classes:
            raise AnalysisError("no sector")
        return portfolio.Classification(*classes[ticker])

    result = portfolio.fund_breakdown("ETF", summary, classify, profiles.__getitem__)
    assert [(s.name, pytest.approx(s.weight)) for s in result.sectors] == [
        ("Information Technology", 0.49), ("Energy", 0.392), ("Consumer Staples", 0.098), ("Cash", 0.02)]
    tech, energy, staples, _ = result.sectors
    assert [(p.name, pytest.approx(p.weight), p.holdings) for p in tech.industries] == [
        ("Consumer Electronics", 0.2, (("AAPL", 0.2),)), ("Software", 0.1, (("MSFT", 0.1),)), ("Other holdings", 0.19, ())]
    assert energy.industries == ()                                  # a derivative is not a stock of the sector
    assert [p.name for p in staples.industries] == ["Beverages"]    # filed at more than Yahoo's weight: no remainder
    assert result.market == (("Energy", 0.03),) and result.largest == 5      # the derivative is no stock
    assert result.largest_weight == pytest.approx(0.50) and result.placed_weight == pytest.approx(0.42)
    with pytest.raises(AnalysisError, match="no sector weights for ETF"):
        portfolio.fund_breakdown("ETF", summary, classify, lambda ticker: FundProfile())


def test_fund_backtest_is_the_fund_alone_or_says_why_not():
    result = portfolio.fund_backtest("aaa", date(2025, 12, 31), _closes)
    assert result.months == MONTHS and result.portfolio_metrics.beta.raw == pytest.approx(
        pd.Series(STOCK_A).cov(pd.Series(MARKET)) / pd.Series(MARKET).var(), abs=0.01)

    def unpriced(symbol, start, end):
        if symbol == "NEW":
            raise AnalysisError("Yahoo Finance has no prices for NEW.")
        return _closes(symbol, start, end)

    with pytest.raises(AnalysisError, match="No risk measures for NEW: Yahoo Finance has no prices"):
        portfolio.fund_backtest("new", date(2025, 12, 31), unpriced)
