from datetime import date

import pytest

from draupnir.models.valuation import ValuationResult


def test_upside():
    result = ValuationResult("m", "T", "2019Q3", date(2019, 9, 30), current_price=100, intrinsic_value=125)
    assert result.upside == pytest.approx(0.25)


def test_zero_value_or_price_has_no_verdict_or_upside():
    from draupnir.models.valuation import verdict

    assert verdict(0.0, 10.0) == verdict(10.0, 0.0) == "No verdict: the estimated value or the price is zero."
    assert ValuationResult("dcf", "abc", "2010Q2", date(2010, 6, 30), 0.0, 5.0).upside is None
