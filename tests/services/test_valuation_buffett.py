from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.services.returns import annual_return, growth_needed, present_value, price_assumes, projected_value
from draupnir.services.valuation import MODELS

M = 1_000_000
MODEL = MODELS["buffett"]


def _company(first=2016, last=2025, net_income=20 * M, equity=100 * M, eps=2.0, dps=1.0, overrides=None):
    """Fiscal years ending Dec 31: net income, diluted EPS, dividends per share and year-end equity (from the year
    before `first`, the first year's starting equity; 10% more at the last year's end, so today's equity earns $2.20 a
    share on 10m shares), plus one quarterly row so the period LAST Q4 exists.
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
        add("BS", "Total Stockholders' Equity", year, equity * 1.1 if year == last else equity, qtrs="0")
        add("BS", "Shares Outstanding", year, 10 * M, qtrs="0")
        add("IS", "Net Income", year, net_income / 4, fq="Q4", qtrs="0")
    return pd.DataFrame(rows)


def _price(day: date) -> float:
    """$2 EPS at a P/E of 10 in 2016 rising by one a year: P/E 10..19 over FY2016-FY2025."""
    return 2.0 * (10 + day.year - 2016)


def _value(financials, period="2025Q4", price=lambda t, d: _price(d), sic=None, **params):
    return MODEL.calculate("abc", period, financials, price, MODEL.parse_params({k: str(v) for k, v in params.items()}),
                           sic=sic)


def _steps(result):
    return {s.label: s for s in result.steps}


def test_worked_example():
    result = _value(_company(), years=2, discount=0.1)
    steps = _steps(result)
    assert steps["Return on equity"].value == 0.2          # 200m / 1,000m
    assert steps["Payout"].value == 0.5                    # 1.0 / 2.0 per share, FY2025
    assert steps["Growth rate"].value == 0.1               # 0.2 x (1 - 0.5)
    assert steps["EPS, year 1"].value == 2.2               # 0.2 x 110m (equity) / 10m shares, not FY2025's 2.0
    assert steps["EPS, year 2"].value == 2.42              # 2.2 x 1.1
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


def test_the_inputs_are_marked_for_the_page():
    def inputs(**given):
        return {s.key: s.value for s in _value(_company(), **given).steps if s.key}
    assert inputs() == {"return_on_equity": 0.2, "payout": 0.5, "growth": 0.1, "final_growth": 0.04, "first_eps": 2.2,
                        "discount": 0.12, "max_pe": 25, "sale_pe": 14.5, "years": 15}
    typed = inputs(discount=0.1, exit_pe=40, growth=0.03, payout=0.2, years=2)
    assert typed == {"return_on_equity": 0.2, "payout": 0.2, "growth": 0.03, "first_eps": 2.2, "discount": 0.1,
                     "sale_pe": 40, "years": 2}
    limited = next(s for s in _value(_company(), max_pe=12).steps if s.key == "sale_pe")
    max_pe = {sic: next(s for s in _value(_company(), sic=sic).steps if s.key == "max_pe") for sic in (None, 6021)}
    assert max_pe[None].fallback and not max_pe[6021].fallback                 # no industry known: the general limit
    assert (limited.value, limited.formula) == (12, "median past P/E, limited from 14.5")


def test_default_horizon_is_fifteen_years_and_ten_can_be_typed():
    assert len(_value(_company()).dividends) == 15
    assert len(_value(_company(), years=10).dividends) == 10


def test_typed_exit_pe_is_the_only_scenario():
    calls = []
    result = _value(_company(), price=lambda t, d: calls.append(d) or 38.0, years=2, discount=0.1, exit_pe=15)
    assert [s.label for s in result.scenarios] == ["Your exit P/E (15.0)"]
    assert result.intrinsic_value == 32.0                  # 2.0 + 2.42 x 15 / 1.21
    assert calls == [date(2025, 12, 31)]                   # no past P/E looked up


def test_the_record_starts_after_the_last_negative_equity():
    # Sirius XM: negative equity until its 2024 merger
    result = _value(_company(overrides={(y, "Total Stockholders' Equity"): -5 * M for y in range(2015, 2024)}), years=2)
    steps = _steps(result)
    assert steps["Years used"].formula == "FY2025" and steps["Return on equity"].value == 0.2
    assert "FY2016 P/E" in steps                           # a P/E does not need equity
    assert any("start of FY2024 and earlier years" in w.text for w in result.warnings)
    assert any("rests on 1 fiscal year (FY2025)" in w.text for w in result.warnings)


@pytest.mark.parametrize("now, why", [(-9 * M, "while equity is negative"), (50 * M, "once a full fiscal year")])
def test_negative_equity_at_the_start_of_the_last_year_is_refused(now, why):
    with pytest.raises(AnalysisError, match=f"start of FY2025.*{why}.*same answer until a new 10-K"):
        _value(_company(overrides={(2024, "Total Stockholders' Equity"): -5 * M, (2025, "Total Stockholders' Equity"): now}))


def test_a_start_over_twice_last_year_s_eps_is_not_used():
    # Home Depot: equity barely above zero, then rebuilt
    rows = _company(equity=10 * M, overrides={(2025, "Total Stockholders' Equity"): 60 * M})
    result = _value(rows, years=2)
    step = _steps(result)["EPS, year 1"]
    assert step.value == 2.0 and step.formula.endswith("= 12.0 is over 2 times it")          # 200% x 60m / 10m
    assert any("starts at FY2025's EPS instead" in w.text for w in result.warnings)


def test_a_one_off_low_last_year_still_starts_from_the_record():
    result = _value(_company(overrides={(2025, "EPS (Diluted)"): 0.3}), years=2)      # CVS FY2025, KO FY2017
    assert _steps(result)["EPS, year 1"].value == 2.2
    assert any("FY2025's was 0.3" in w.text for w in result.warnings)


def test_refusal_when_the_last_year_s_starting_equity_is_missing():
    eq = "Total Stockholders' Equity"
    with pytest.raises(AnalysisError, match=r"was -\$5.0 million at the start of FY2024 \(.*start of FY2025 is not reported"):
        _value(_company(overrides={(2023, eq): -5 * M, (2024, eq): None}))


def test_short_record_is_warned():
    result = _value(_company(first=2024), years=2)
    assert any("rests on 2 fiscal years (FY2024, FY2025)" in w.text for w in result.warnings)


def test_ordinary_dividends_paid_count():
    rows = _with_paid(_company(dps=None), 5 * M, range(2016, 2026)).replace("Dividends Paid", "Ordinary Dividends Paid")
    assert _steps(_value(rows, years=2))["Payout"].value == 0.25


def test_loss_years_have_no_pe():
    result = _value(_company(overrides={(2018, "EPS (Diluted)"): -1.0}), years=2, discount=0.1)
    assert "FY2018 P/E" not in _steps(result) and "FY2019 P/E" in _steps(result)


def test_payout_over_everything_earned_keeps_nothing_to_grow():
    result = _value(_company(dps=2.5), years=2)
    assert _steps(result)["Payout"].value == 1.25
    assert _steps(result)["Growth rate"].value == 0.0
    assert any("pays out 125%" in w.text for w in result.warnings)
    assert any("held to 0%" in w.text for w in result.warnings)


def test_no_dividends_means_growth_is_the_return_on_equity_held_to_twenty_percent():
    result = _value(_company(net_income=30 * M, dps=None), years=2)
    steps = _steps(result)
    assert steps["Payout"].value == 0.0 and steps["Payout"].formula == "no dividends paid"
    assert steps["Growth rate"].value == 0.2
    assert any("gives 30.00% a year; held to 20%" in w.text for w in result.warnings)
    assert result.dividends == (0.0, 0.0)


def test_dividends_paid_when_none_per_share_is_filed():
    rows = _company(dps=None)
    paid = rows[rows["tag_renamed"] == "Net Income"].query("fq == 'FY'").assign(
        stmt="CF", tag_renamed="Dividends Paid", value=-5 * M)      # filed as an outflow
    result = _value(pd.concat([rows, paid]), years=2)
    assert _steps(result)["Payout"].value == 0.25          # 5m / 20m


def _with_paid(rows, amount, years):
    paid = rows[(rows["tag_renamed"] == "Net Income") & (rows["fq"] == "FY") & rows["fy"].astype(int).isin(years)]
    return pd.concat([rows, paid.assign(stmt="CF", tag_renamed="Dividends Paid", value=amount)])


def test_payout_is_the_last_year_s_and_warned_when_far_from_the_record():
    result = _value(_company(overrides={(2025, "Dividends Per Share"): 1.6}), years=2)      # Nike FY2026
    assert _steps(result)["Payout"].value == 0.8
    assert _steps(result)["Growth rate"].value == 0.04     # 0.2 x (1 - 0.8)
    assert any("payout is 80%, against 53% over the record" in w.text for w in result.warnings)


def test_a_payout_on_a_one_off_low_eps_is_the_record_s():
    # CVS FY2025: the usual dividend on a depressed EPS; 200% of the record's earnings was never paid
    result = _value(_company(overrides={(2025, "EPS (Diluted)"): 0.5}), years=2)
    step = _steps(result)["Payout"]
    assert step.value == 0.5405 and "unusually low EPS" in step.formula                     # 10.0 / 18.5
    assert any("payout is 200% because its EPS (0.5)" in w.text for w in result.warnings)
    assert not any("first year's dividend" in w.text for w in result.warnings)                  # $1.19 against $1.00


def test_a_projected_dividend_far_from_the_one_paid_is_warned():
    result = _value(_company(overrides={(2025, "EPS (Diluted)"): 1.5}), years=2)            # Nike FY2026
    assert any("projected at $1.47 a share; the company paid $1.00 in FY2025" in w.text for w in result.warnings)


def test_a_quarter_s_dividend_filed_as_the_year_s_is_not_used():
    rows = _with_paid(_company(dps=0.25), 10 * M, range(2016, 2026))                         # Visa
    step = _steps(_value(rows, years=2))["Payout"]
    assert step.value == 0.5 and "one quarter's" in step.formula


def test_payout_after_a_loss_is_the_record_s():
    rows = _company(overrides={(2025, "EPS (Diluted)"): -1.0, (2025, "Net Income"): -10 * M})
    result = _value(rows, years=2)
    step = _steps(result)["Payout"]
    assert step.value == 0.5882 and "FY2025 has no profit" in step.formula                  # 10.0 / 17.0
    assert any("FY2025's was -1.0" in w.text and "flatters" in w.text for w in result.warnings)


def test_record_payout_when_the_dividend_lines_change():
    # per share to 2020, dividends paid from 2021, a loss last year: only the years whose dividends paid are known
    rows = _company(overrides={**{(y, "Dividends Per Share"): None for y in range(2021, 2026)},
                               (2025, "EPS (Diluted)"): -1.0, (2025, "Net Income"): -10 * M})
    step = _steps(_value(_with_paid(rows, 10 * M, range(2021, 2026)), years=2))["Payout"]
    assert step.value == 0.7143 and "FY2021-FY2025" in step.formula      # 50m / 70m


def test_typed_payout():
    steps = _steps(_value(_company(), years=2, payout=0.25))
    assert steps["Payout"].formula == "given" and steps["Growth rate"].value == 0.15
    with pytest.raises(AnalysisError, match="payout must be zero or more"):
        _value(_company(), payout=-0.1)


def test_starts_from_the_quarter_s_equity_and_diluted_shares():
    row = {"fy": "2026", "fq": "Q1", "qtrs": "0", "data_date": "20260331"}
    def quarter(diluted):
        return pd.concat([_company(), pd.DataFrame([
            {**row, "stmt": "BS", "tag_renamed": "Total Stockholders' Equity", "value": 120 * M},
            {**row, "stmt": "BS", "tag_renamed": "Shares Outstanding", "value": 10 * M},
            {**row, "stmt": "IS", "tag_renamed": "Weighted Average Shares (Diluted)", "value": diluted}])])
    assert _steps(_value(quarter(12 * M), "2026Q1", years=2))["EPS, year 1"].value == 2.0   # 0.2 x 120m / 12m
    other_class = _steps(_value(quarter(M / 150), "2026Q1", years=2))
    assert other_class["EPS, year 1"].value == 2.4 and other_class["Shares"].formula == "shares outstanding"


def _rows(year, stmt, lines, fq="FY", qtrs="4", end="1231"):
    return pd.DataFrame([{"stmt": stmt, "tag_renamed": line, "value": value, "fy": str(year), "fq": fq, "qtrs": qtrs,
                          "data_date": f"{year}{end}"} for line, value in lines.items()])


def test_a_later_fiscal_year_with_only_a_balance_sheet_is_not_the_last_year():
    # BXP's 10-Q to 2026-06-30 is marked FY in SEC's data: no dividend line there does not mean none paid
    odd = {"Total Stockholders' Equity": 120 * M, "Shares Outstanding": 10 * M}
    rows = pd.concat([_company(), _rows(2026, "BS", odd, end="0630"), _rows(2026, "BS", odd, "Q4", "0", "0630")])
    steps = _steps(_value(rows, "2026Q4", years=2))
    assert steps["Payout"].value == 0.5 and "FY2025" in steps["Payout"].formula
    assert steps["Years used"].formula == "FY2016-FY2025"


@pytest.mark.parametrize("line", [{"Preferred Dividends": 2 * M},
                                  {"Net Income Loss Available To Common Stockholders Basic": 18 * M}])
def test_preferred_dividends_are_not_the_common_shares_earnings(line):
    rows = pd.concat([_company(), *(_rows(y, "IS", line) for y in range(2016, 2026))])
    steps = _steps(_value(rows, years=2))
    assert steps["Return on equity"].value == 0.18 and "net income for common" in steps["Return on equity"].formula
    assert steps["EPS, year 1"].value == 1.98              # 18% x 110m / 10m


def test_a_restated_net_income_for_common_is_not_mixed_with_the_original():
    restated = {"Net Income Loss Available To Common Stockholders Basic": 8 * M, "Weighted Average Shares (Diluted)": 10 * M}
    rows = pd.concat([_company(), _rows(2018, "IS", restated)])           # EPS 2.0 x 10m = 20m, not 8m (Ford FY2014)
    step = _steps(_value(rows, years=2))["Return on equity"]
    assert step.value == 0.2 and "for common" not in step.formula


def test_a_small_common_dividend_beside_preferred_ones_is_not_a_quarter_s():
    rows = _with_paid(_company(dps=0.32), 9 * M, range(2016, 2026))      # 16% per share, 45% of net income paid
    assert _steps(_value(rows, years=2))["Payout"].value == 0.16


def test_payout_without_last_year_s_eps_says_so():
    step = _steps(_value(_company(overrides={(2025, "EPS (Diluted)"): None}), years=2))["Payout"]
    assert step.value == 0.5 and "FY2025 has no diluted EPS" in step.formula


def test_equity_today_is_the_line_the_record_uses():
    including = "Stockholders Equity Including Portion Attributable To Noncontrolling Interest"
    rows = _company()
    rows.loc[rows["tag_renamed"] == "Total Stockholders' Equity", "tag_renamed"] = including
    quarter = {"Total Stockholders' Equity": 90 * M, including: 120 * M, "Shares Outstanding": 10 * M}
    rows = pd.concat([rows, _rows(2026, "BS", quarter, "Q1", "0", "0331")])
    assert _steps(_value(rows, "2026Q1", years=2))["Equity"].value == 120 * M


def test_equity_and_shares_missing_at_the_period_end():
    rows = pd.concat([_company(), _rows(2026, "BS", {"Shares Outstanding": 10 * M}, "Q1", "0", "0331")])
    step = _steps(_value(rows, "2026Q1", years=2))["Equity"]
    assert step.value == pytest.approx(110 * M) and "FY2025 balance sheet" in step.formula
    with pytest.raises(AnalysisError, match="No share count reported"):
        _value(_company(overrides={(2025, "Shares Outstanding"): None}))


def test_a_year_s_diluted_shares_are_used_when_no_quarter_s_are_filed():
    rows = pd.concat([_company(), _rows(2025, "IS", {"Weighted Average Shares (Diluted)": 11 * M})])
    assert _steps(_value(rows, years=2))["EPS, year 1"].value == 2.0      # 0.2 x 110m / 11m


def test_negative_equity_today_is_refused():
    with pytest.raises(AnalysisError, match="balance sheet of 2025-12-31"):
        _value(_company(overrides={(2025, "Total Stockholders' Equity"): -5 * M}))


def test_typed_growth_and_zero_discount():
    result = _value(_company(), years=2, discount=0, growth=0.05, exit_pe=10)
    assert _steps(result)["Growth rate"].formula == "given"
    assert result.dividends == (1.1, 1.16)                 # EPS 2.2, 2.31 x 0.5
    assert result.intrinsic_value == 25.36                 # 1.1 + 1.16 + 2.31 x 10, undiscounted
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
    assert any("Return on equity is 50%" in w.text for w in result.warnings)
    assert any("starts at an EPS of 5.5" in w.text and "FY2025's was 4.0" in w.text for w in result.warnings)


def test_a_one_off_year_s_pe_is_warned():
    result = _value(_company(overrides={(2017, "EPS (Diluted)"): 0.29}), years=2)     # KO's 2017 tax charge
    assert result.scenarios[2].label == "High past P/E (25, limited from 75.86)"        # 22 / 0.29
    assert not any("times the median" in w.text for w in result.warnings)                    # the limit took care of it
    low = _value(_company(eps=4.0, overrides={(2017, "EPS (Diluted)"): 1.0}), years=2)     # P/Es 5 to 9.5, and 22
    assert low.scenarios[2].label == "High past P/E (22.0)"
    assert any("high past P/E (22.0) is over 2 times the median" in w.text for w in low.warnings)
    both = _value(_company(eps=4.0, overrides={(2017, "EPS (Diluted)"): 0.29}), years=2)   # 25 is still high
    assert any("high past P/E (75.86) is over 2 times the median" in w.text for w in both.warnings)


def test_the_sale_is_at_no_more_than_the_default_limit_without_an_industry():
    result = _value(_company(), price=lambda t, d: _price(d) + 26, years=2, discount=0.1)     # P/E 23..32
    assert [s.label for s in result.scenarios] == ["Low past P/E (23.0)", "Median past P/E (25, limited from 27.5)"]
    assert result.scenarios[1].exit_price == 60.5 and result.intrinsic_value == 52.0         # 2.42 x 25; 2 + 60.5 / 1.21
    assert any("median past P/E is 27.5; the sale is limited to 25" in w.text for w in result.warnings)
    all_high = _value(_company(), price=lambda t, d: 100.0, years=2)                         # NVDA: one scenario left
    assert [s.label for s in all_high.scenarios] == ["Median past P/E (25, limited from 50.0)"]
    assert _value(_company(), years=2, exit_pe=40).scenarios[0].label == "Your exit P/E (40.0)"    # typed: no limit


def test_the_sale_is_at_no_more_than_the_industrys_limit():
    def high(sic, **given):
        return _value(_company(), price=lambda t, d: 100.0, years=2, discount=0.1, sic=sic, **given)    # past P/Es 50
    bank, chips = high(6021), high(3674)
    assert bank.scenarios[0].label == "Median past P/E (14, limited from 50.0)"
    assert chips.projection.exit_multiple == 35 and chips.intrinsic_value > bank.intrinsic_value
    assert _steps(bank)["Highest P/E for the sale"].formula == "the limit for Bank (Money Center), SEC code 6021"
    assert any("limited to 14 times earnings (the limit for Bank (Money Center)" in w.text for w in bank.warnings)
    typed = high(6021, max_pe=30.5)
    assert typed.scenarios[0].label == "Median past P/E (30.5, limited from 50.0)"
    assert high(6021, max_pe=60).scenarios[1].label == "Median past P/E (50.0)"
    at_median = _value(_company(), years=2, max_pe=14.5)                                    # past P/Es 10..19
    assert at_median.scenarios[-1].label == "Median past P/E (14.5)" and not any("limited" in w.text for w in at_median.warnings)
    with pytest.raises(AnalysisError, match="max_pe must be positive"):
        high(6021, max_pe=-1)


def test_growth_slides_to_the_final_rate():
    steps = _steps(_value(_company(), years=5, growth_years=2, growth=0.1))
    assert [steps[f"EPS, year {y}"].formula.split("+ ")[1] for y in range(2, 6)] == ["0.1)", "0.08)", "0.06)", "0.04)"]
    assert steps["EPS, year 5"].value == 2.88              # 2.2, 2.42, 2.61, 2.77, 2.88
    assert steps["Growth rate, year 5"].value == 0.04
    flat = _steps(_value(_company(), years=10, growth_years=10))                              # the classic spreadsheet
    assert flat["EPS, year 10"].formula.endswith("(1 + 0.1)") and "Growth rate, year 10" not in flat
    slow = _steps(_value(_company(), growth=0.03))         # already at or under the final rate: never raised to it
    assert slow["EPS, year 15"].formula.endswith("(1 + 0.03)")
    for bad in ({"growth_years": -1}, {"final_growth": -1}, {"growth_years": 2.5}):
        with pytest.raises(AnalysisError, match=next(iter(bad))):
            _value(_company(), **bad)


def test_growth_needed_is_the_growth_that_gives_the_price():
    result = _value(_company(), growth_years=15)           # steady 10% growth
    assert result.projection.growth_years == 14
    assert growth_needed(result.intrinsic_value, result.projection) == pytest.approx(0.1, abs=2e-4)
    needed = growth_needed(80.0, result.projection)        # a dearer price needs more; typed back in, it gives that price
    assert _value(_company(), growth_years=15, growth=needed).intrinsic_value == pytest.approx(80.0, rel=5e-3)     # EPS in cents
    loss = _value(_company(overrides={(y, "EPS (Diluted)"): -1.0 for y in (2024, 2025)}))
    assert result.projection.past_eps_growth == 0.0 and loss.projection.past_eps_growth is None      # INTC
    assert _value(_company(), years=1).projection is None  # nothing grows
    assert growth_needed(80.0, None) is None and growth_needed(0, result.projection) is None
    assert growth_needed(1e9, result.projection) is None   # over 100% a year


def test_the_growth_a_price_assumes_agrees_with_the_verdict():
    result = _value(_company(net_income=40 * M, eps=4.0, dps=2.0))      # 20% sliding to 4%, dividends on the way
    p, value = result.projection, result.intrinsic_value
    own = growth_needed(value, p)
    assert growth_needed(value * 0.97, p) < own < growth_needed(value * 1.03, p)
    text = price_assumes(value * 1.03, value, p)
    assert "from $4.40 in year 1, against $4.00 in FY2025" in text and f"steady growth of {own:.2%}" in text
    loss = _value(_company(overrides={(2025, "EPS (Diluted)"): -2.06}))
    assert "against -$2.06 in FY2025" in loss.projection.start_from
    flat = _value(_company(), growth=0.0)
    assert "steady growth of 0.00%" in price_assumes(30.0, projected_value(flat.projection, -1e-6), flat.projection)
    assert "could shrink" in price_assumes(20.0, value, p)
    assert price_assumes(0.5, value, p).startswith("Even with EPS shrinking 50% every year")
    assert price_assumes(1e9, value, p).startswith("Even with EPS doubling every year")


def test_past_period_ignores_later_filings():
    result = _value(_company(), period="2022Q4", years=2, discount=0.1)
    steps = _steps(result)
    assert steps["Years used"].formula == "FY2016-FY2022"
    assert "FY2023 P/E" not in steps
    assert result.current_price == 32.0                    # 2022-12-31


def test_a_record_of_losses_is_refused():
    with pytest.raises(AnalysisError, match="adds up to a loss"):
        _value(_company(net_income=-20 * M, eps=-2.0))


def test_annual_return():
    assert annual_return(100, [110]) == 0.1
    assert annual_return(100, [50, 50]) == 0.0
    assert annual_return(100, [10, 10, 110]) == 0.1         # a bond at par
    assert annual_return(1, [1000]) is None                 # over 100% a year
    assert annual_return(0, [10]) is None
    assert annual_return(10, [0, 0]) is None
