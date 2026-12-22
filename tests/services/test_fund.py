from datetime import date

import pytest

from draupnir.models.fund import FundHoldings, Holding
from draupnir.services import fund


def holding(name, weight, category="EC", country="US", title=None, cusip="000000001"):
    return Holding(name, title or name, cusip, None, None, 1.0, "NS", weight * 1000, weight, category, country)


def test_summary_orders_by_weight_and_mixes_by_type_and_country():
    positions = [holding(f"Co {i}", 0.05) for i in range(12)] + [
        holding("Big", 0.3, country="IE"), holding("Cash fund", 0.1, "STIV"), holding("Future", -0.00001, "DE")]
    summary = fund.summarize(FundHoldings("F", date(2026, 9, 30), 1000.0, tuple(positions), "a"), largest=3)
    assert summary.count == 15 and [h.name for h in summary.largest] == ["Big", "Cash fund", "Co 0"]
    assert summary.top_ten_weight == pytest.approx(0.3 + 0.1 + 8 * 0.05)
    assert summary.asset_mix[0] == ("Common stock", pytest.approx(0.9))
    assert [name for name, _ in summary.shown_asset_mix] == ["Common stock", "Short-term investment vehicle"]
    assert dict(summary.countries)["IE"] == pytest.approx(0.3)


def test_security_tells_share_classes_apart():
    assert holding("Alphabet Inc", 0.03, cusip="02079K305").security == "CUSIP 02079K305"
    assert holding("Alphabet Inc", 0.03, title="Alphabet Inc Class C").security == "Alphabet Inc Class C"


def test_tickers_are_filled_for_the_largest_positions_without_one():
    def position(name, cusip, isin, ticker, weight):
        return Holding(name, name, cusip, isin, ticker, 1.0, "NS", weight * 1000, weight, "EC", "US")

    holdings = FundHoldings("Example", date(2026, 9, 30), 1000.0, (
        position("Small Co", "111111111", None, None, 0.05),
        position("Apple Inc", "037833100", None, None, 0.50),
        position("Filed Co", "222222222", None, "FILD", 0.30),
        position("Foreign Co", None, "GB0000000001", None, 0.10),
        position("Unknown Co", None, None, None, 0.05),
        position("UBS Group AG", "H42097107", "CH0244767585", None, 0.20),
    ), "0000-26-1")
    asked = []

    def lookup(ids):
        asked.append(ids)
        return ["AAPL" if value == "037833100" else None if value == "GB0000000001"
                else "UBS" if value == "CH0244767585" else "SMAL" for _, value in ids]

    filled = fund.with_tickers(holdings, lookup, largest=5)
    assert asked == [[("cusip", "037833100"), ("isin", "CH0244767585"), ("isin", "GB0000000001"), ("cusip", "111111111")]]
    assert [h.ticker for h in filled.holdings] == ["SMAL", "AAPL", "FILD", None, None, "UBS"]
    only_filed = FundHoldings("Example", date(2026, 9, 30), 1000.0, holdings.holdings[2:3], "0000-26-1")
    assert fund.with_tickers(only_filed, lookup) is only_filed and len(asked) == 1     # nothing to look up


def test_kind_follows_category_then_the_majority_of_holdings():
    from draupnir.models.fund import BOND_FUND, OTHER_FUND, STOCK_FUND

    def fund_of(*positions):
        return FundHoldings("F", date(2026, 9, 30), 1000.0, positions, "a")

    stocks = fund_of(holding("A", 0.9), holding("Cash", 0.1, "STIV"))
    bills = fund_of(Holding("T-bill", "T-bill", None, None, None, 1.0, "PA", 1.0, 0.95, "STIV", "US",
                            maturity=date(2026, 11, 1), coupon=0.0))
    assert fund.kind(stocks, "Large Blend") == STOCK_FUND and fund.kind(stocks, None) == STOCK_FUND
    assert fund.kind(bills, "Ultrashort Bond") == BOND_FUND           # Treasury bills filed as short-term vehicles
    assert fund.kind(fund_of(holding("A", 0.4), holding("B", 0.6, "EP")), None) == OTHER_FUND
    assert fund.kind(bills, "Commodities Broad Basket") == OTHER_FUND
    assert fund.kind(stocks, "Trading--Leveraged Equity") == OTHER_FUND
    assert fund.kind(stocks, "Moderate Allocation") == OTHER_FUND
    assert fund.kind(None, None) == OTHER_FUND                         # a trust with no holdings report
