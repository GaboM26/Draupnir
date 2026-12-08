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
