from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services.returns import annual_return, present_value
from draupnir.services.valuation import MODELS

M = 1_000_000
MODEL = MODELS["buffett"]


def _company(first=2016, last=2025, net_income=20 * M, equity=100 * M, eps=2.0, dps=1.0, overrides=None):
    """Fiscal years ending Dec 31: net income, diluted EPS, dividends per share and year-end equity (from the year
    before `first`, the first year's starting equity), plus one quarterly row so the period LAST Q4 exists.
    `overrides` = {(year, line): value}; a value of None leaves the line out that year."""
    overrides = overrides or {}
    rows = []

    def add(stmt, line, year, value, fq="FY", qtrs="4"):
        value = overrides.get((year, line), value)
        if value is not None:
            rows.append({"stmt": stmt, "tag_renamed": line, "value": value, "fy": str(year), "fq": fq, "qtrs": qtrs,
                         "data_date": f"{year}1231"})

    add("BS", "Total Stockholders' Equity", first - 1, equity, qtrs="0")
    for year in range(first, last + 1):
        add("IS", "Net Income", year, net_income)
        add("IS", "EPS (Diluted)", year, eps)
        add("IS", "Dividends Per Share", year, dps)
        add("BS", "Total Stockholders' Equity", year, equity, qtrs="0")
        add("IS", "Net Income", year, net_income / 4, fq="Q4", qtrs="0")
    return pd.DataFrame(rows)


def _price(day: date) -> float:
    """$2 EPS at a P/E of 10 in 2016 rising by one a year: P/E 10..19 over FY2016-FY2025."""
    return 2.0 * (10 + day.year - 2016)


def _value(financials, period="2025Q4", price=lambda t, d: _price(d), **params):
    return MODEL.calculate("abc", period, financials, price, MODEL.parse_params({k: str(v) for k, v in params.items()}))


def _steps(result):
    return {s.label: s for s in result.steps}


def test_worked_example():
    result = _value(_company(), years=2, discount=0.1)
    steps = _steps(result)
    assert steps["Return on equity"].value == 0.2          # 200m / 1,000m
    assert steps["Payout"].value == 0.5                    # 10.0 / 20.0 per share, summed
    assert steps["Growth rate"].value == 0.1               # 0.2 x (1 - 0.5)
    assert steps["EPS, year 2"].value == 2.42              # 2.0 -> 2.2 -> 2.42
    assert result.dividends == (1.1, 1.21)
    assert steps["Dividends, present value"].value == 2.0  # 1.1 / 1.1 + 1.21 / 1.21
    assert [s.label for s in result.scenarios] == ["Low past P/E (10.0)", "Median past P/E (14.5)", "High past P/E (19.0)"]
    assert [s.exit_price for s in result.scenarios] == [24.2, 35.09, 45.98]
    assert [s.value for s in result.scenarios] == [22.0, 31.0, 40.0]      # 2.0 + exit / 1.21
    assert result.intrinsic_value == 31.0                  # the median P/E's
    assert result.current_price == 38.0                    # 2025-12-31
    median_return = result.scenarios[1].period_return
    assert median_return == -0.008                          # $38 for $37.40 over two years: a small loss
    assert present_value([1.1, 1.21 + 35.09], median_return) == pytest.approx(38.0, abs=0.01)
    assert result.warnings == ()


def test_default_horizon_is_fifteen_years_and_ten_can_be_typed():
    assert len(_value(_company()).dividends) == 15
    assert len(_value(_company(), years=10).dividends) == 10


def test_typed_exit_pe_is_the_only_scenario():
    calls = []
    result = _value(_company(), price=lambda t, d: calls.append(d) or 38.0, years=2, discount=0.1, exit_pe=15)
    assert [s.label for s in result.scenarios] == ["Your exit P/E (15.0)"]
    assert result.intrinsic_value == 32.0                  # 2.0 + 2.42 x 15 / 1.21
    assert calls == [date(2025, 12, 31)]                   # no past P/E looked up


def test_negative_equity_at_the_start_of_a_year_is_refused():
    with pytest.raises(AnalysisError, match="FY2021 was zero or negative"):
        _value(_company(overrides={(2020, "Total Stockholders' Equity"): -5 * M}))


def test_short_record_is_refused():
    with pytest.raises(AnalysisError, match="Fewer than 3"):
        _value(_company(first=2024))


def test_loss_years_have_no_pe():
    result = _value(_company(overrides={(2018, "EPS (Diluted)"): -1.0}), years=2, discount=0.1)
    assert "FY2018 P/E" not in _steps(result) and "FY2019 P/E" in _steps(result)


def test_payout_over_everything_earned_keeps_nothing_to_grow():
    result = _value(_company(dps=2.5), years=2)
    assert _steps(result)["Payout"].value == 1.25
    assert _steps(result)["Growth rate"].value == 0.0
    assert any("paid out 125%" in w for w in result.warnings)
    assert any("held to 0%" in w for w in result.warnings)


def test_no_dividends_means_growth_is_the_return_on_equity_held_to_twenty_percent():
    result = _value(_company(net_income=30 * M, dps=None), years=2)
    steps = _steps(result)
    assert steps["Payout"].value == 0.0 and steps["Payout"].formula == "no dividends paid"
    assert steps["Growth rate"].value == 0.2
    assert any("gives 30.00% a year; held to 20%" in w for w in result.warnings)
    assert result.dividends == (0.0, 0.0)


def test_dividends_paid_when_none_per_share_is_filed():
    rows = _company(dps=None)
    paid = rows[rows["tag_renamed"] == "Net Income"].query("fq == 'FY'").assign(
        stmt="CF", tag_renamed="Dividends Paid", value=-5 * M)      # filed as an outflow
    result = _value(pd.concat([rows, paid]), years=2)
    assert _steps(result)["Payout"].value == 0.25          # 50m / 200m


def test_payout_when_the_dividend_lines_change_over_the_record():
    rows = _company(overrides={(y, "Dividends Per Share"): None for y in range(2021, 2026)})
    paid = rows[(rows["tag_renamed"] == "Net Income") & (rows["fq"] == "FY") & (rows["fy"] >= "2021")].assign(
        stmt="CF", tag_renamed="Dividends Paid", value=10 * M)     # per share to 2020, paid from 2021
    steps = _steps(_value(pd.concat([rows, paid]), years=2))
    assert steps["Payout"].value == 0.5                    # 50m / 100m over FY2021-FY2025, not 50m / 200m
    assert "FY2021, FY2022, FY2023, FY2024, FY2025 (years with dividends paid filed)" in steps["Payout"].formula


def test_payout_per_share_skips_a_year_without_eps():
    steps = _steps(_value(_company(overrides={(2017, "EPS (Diluted)"): None}), years=2))
    assert steps["Payout"].value == 0.5                    # 9.0 / 18.0 per share, FY2017 left out
    assert steps["Payout"].formula.startswith("9.0 (dividends per share) / 18.0")
    assert "FY2016, FY2018," in steps["Payout"].formula and "(years with EPS)" in steps["Payout"].formula


def test_typed_growth_and_zero_discount():
    result = _value(_company(), years=2, discount=0, growth=0.05, exit_pe=10)
    assert _steps(result)["Growth rate"].formula == "given"
    assert result.dividends == (1.05, 1.1)                 # EPS 2.1, 2.21 (2.205 rounded) x 0.5
    assert result.intrinsic_value == 24.25                 # 1.05 + 1.1 + 2.21 x 10, undiscounted
    with pytest.raises(AnalysisError, match="growth must be above -1"):
        _value(_company(), growth=-2)


def test_a_year_without_a_price_has_no_pe():
    def price(ticker, day):
        if day.year == 2019:
            raise AnalysisError("no price")
        return _price(day)

    steps = _steps(_value(_company(), price=price, years=2))
    assert "FY2019 P/E" not in steps and "FY2020 P/E" in steps


def test_high_return_on_equity_and_one_off_year_are_warned():
    result = _value(_company(net_income=50 * M, overrides={(2025, "EPS (Diluted)"): 4.0}), years=2)
    assert any("Return on equity is 50%" in w for w in result.warnings)
    assert any("FY2025 EPS (4.0) is more than 25% off" in w for w in result.warnings)


def test_a_one_off_year_s_pe_is_warned():
    result = _value(_company(overrides={(2017, "EPS (Diluted)"): 0.29}), years=2)     # KO's 2017 tax charge
    assert result.scenarios[2].label == "High past P/E (75.86)"                         # 22 / 0.29
    assert any("high past P/E (75.86) is over 2 times the median" in w for w in result.warnings)


def test_past_period_ignores_later_filings():
    result = _value(_company(), period="2022Q4", years=2, discount=0.1)
    steps = _steps(result)
    assert steps["Years used"].formula == "FY2016-FY2022"
    assert "FY2023 P/E" not in steps
    assert result.current_price == 32.0                    # 2022-12-31


def test_a_loss_last_year_is_refused():
    with pytest.raises(AnalysisError, match="projects from a profit"):
        _value(_company(overrides={(2025, "EPS (Diluted)"): -0.5}))


def test_annual_return():
    assert annual_return(100, [110]) == 0.1
    assert annual_return(100, [50, 50]) == 0.0
    assert annual_return(100, [10, 10, 110]) == 0.1         # a bond at par
    assert annual_return(1, [1000]) is None                 # over 100% a year
    assert annual_return(0, [10]) is None
    assert annual_return(10, [0, 0]) is None
