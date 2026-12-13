import math
from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.graham import ListingHistory, MarginOfSafety, Outcome
from draupnir.services import graham

M = 1_000_000


def _company(years=range(1991, 2011), loss_year=None, debt=100 * M):
    """A steady company: EPS 1.0 in 1991 rising 0.2 a year, dividends every year."""
    rows = []
    for y in years:
        eps = 1.0 + 0.2 * (y - 1991)
        income = {"Total Revenue": 1000 * M, "Net Income": -5 * M if y == loss_year else eps * 100 * M,
                  "EPS (Diluted)": eps, "Dividends Per Share": 0.5}
        balance = {"Total Current Assets": 400 * M, "Total Current Liabilities": 150 * M,
                   "Total Stockholders' Equity": 1000 * M, "Goodwill": 100 * M, "Intangible Assets, Net": 50 * M,
                   "Shares Outstanding": 100 * M}
        if debt is not None:
            balance["Long-Term Debt (Non-current)"] = debt
        rows += [{"stmt": "IS", "tag_renamed": k, "value": v, "fy": str(y), "fq": "FY", "qtrs": "4",
                  "data_date": f"{y}1231"} for k, v in income.items()]
        rows += [{"stmt": "BS", "tag_renamed": k, "value": v, "fy": str(y), "fq": "FY", "qtrs": "0",
                  "data_date": f"{y}1231"} for k, v in balance.items()]
        # quarterly rows must be ignored
        rows.append({"stmt": "IS", "tag_renamed": "Net Income", "value": -1.0, "fy": str(y), "fq": "Q4", "qtrs": "0",
                     "data_date": f"{y}1231"})
    return pd.DataFrame(rows)


def _rate(financials, quote=lambda t: (30.0, date(2026, 12, 2)), sic=3571):
    return graham.rate("abc", "ABC CORP", sic, financials, quote)


def _outcomes(criteria):
    return {c.number: c.outcome for c in criteria}


def test_full_history_company_is_defensive():
    rating = _rate(_company())
    assert rating.fiscal_year == 2010
    assert (rating.current_price, rating.price_date) == (30.0, date(2026, 12, 2))   # today's quote, not FY end
    assert set(_outcomes(rating.defensive.quality).values()) == {Outcome.PASS}
    assert rating.grade == "Defensive"
    # eps3 = 4.6, book/share = 10, tangible book/share = 8.5
    assert rating.defensive.intrinsic_value == pytest.approx(math.sqrt(22.5 * 4.6 * 10))   # 32.17
    assert rating.enterprising.intrinsic_value == pytest.approx(math.sqrt(12 * 4.6 * 8.5))  # 21.66
    assert _outcomes(rating.defensive.price) == {"6": Outcome.PASS, "7": Outcome.FAIL, "6x7": Outcome.PASS}
    assert _outcomes(rating.enterprising.price) == {"-": Outcome.PASS, "5": Outcome.FAIL}
    assert rating.defensive.verdict == "Undervalued by 7.24%."             # Graham Number 32.17 at price 30
    two_a = rating.defensive.quality[1]
    assert two_a.benchmark == "at least 2 x current liabilities ($150.00M) = $300.00M"
    assert two_a.observed == "current assets $400.00M"


def test_short_history_is_undetermined_not_failed():
    rating = _rate(_company(years=range(2008, 2011)))
    d = _outcomes(rating.defensive.quality)
    assert d["3"] is d["4"] is d["5"] is Outcome.UNKNOWN
    assert d["1"] is d["2-A"] is d["2-B"] is Outcome.PASS
    assert _outcomes(rating.enterprising.quality)["2"] is Outcome.UNKNOWN
    assert rating.grade == "Undetermined"


def test_a_loss_fails_both_earnings_tests_even_with_short_history():
    rating = _rate(_company(years=range(2007, 2011), loss_year=2009))
    assert _outcomes(rating.defensive.quality)["3"] is Outcome.FAIL
    assert _outcomes(rating.enterprising.quality)["2"] is Outcome.FAIL
    assert rating.grade == "Ungraded"


def test_debt_rules_and_missing_debt_line():
    heavy = _rate(_company(debt=260 * M))       # net current assets 250
    assert _outcomes(heavy.defensive.quality)["2-B"] is Outcome.FAIL
    assert _outcomes(heavy.enterprising.quality)["1-B"] is Outcome.PASS   # 260 <= 1.1 x 250
    none = _rate(_company(debt=None))
    assert _outcomes(none.defensive.quality)["2-B"] is Outcome.PASS
    assert any("counted as zero" in n for n in none.notes)


def test_missing_price_leaves_price_tests_unknown():
    def no_price(t):
        raise AnalysisError("no price")
    rating = _rate(_company(), quote=no_price)
    assert rating.current_price is None
    assert rating.defensive.price_outcome is Outcome.UNKNOWN
    assert rating.grade == "Defensive"   # the grade does not depend on price


def test_utility_note_and_no_annual_data():
    assert any("utility" in n for n in _rate(_company(), sic=4911).notes)
    with pytest.raises(AnalysisError, match="annual"):
        _rate(_company().assign(fq="Q1"))


def test_balance_sheet_stored_as_annual_copy_is_used():
    financials = _company()
    financials.loc[financials["stmt"] == "BS", "qtrs"] = "4"   # how later loads store 10-K balance sheets
    rating = _rate(financials)
    assert _outcomes(rating.defensive.quality)["2-A"] is Outcome.PASS
    assert rating.grade == "Defensive"


def test_missing_earnings_line_is_unknown_not_a_deficit():
    financials = _company()
    financials = financials[~((financials["tag_renamed"] == "Net Income") & (financials["fy"] == "2005"))]
    rating = _rate(financials)
    assert _outcomes(rating.defensive.quality)["3"] is Outcome.UNKNOWN
    assert _outcomes(rating.enterprising.quality)["2"] is Outcome.PASS   # 2005 is outside its 5-year window


def _listing(first=date(1980, 5, 1), unpaid=(), start=1981, end=2010):
    return ListingHistory(first, {y: (0.0 if y in unpaid else 0.4) for y in range(start, end + 1)})


def _dividend_criterion(listing):
    rating = graham.rate("abc", "ABC CORP", 3571, _company(years=range(2001, 2011)), lambda t: (30.0, date(2026, 12, 2)), listing)
    return next(c for c in rating.defensive.quality if c.number == "4")


def test_twenty_year_dividend_record_from_yahoo():
    assert _dividend_criterion(_listing()).outcome is Outcome.PASS          # SEC alone has only 10 years
    failed = _dividend_criterion(_listing(unpaid=(1993, 1994, 1995, 2002)))
    assert failed.outcome is Outcome.FAIL and failed.observed == "No dividend in 1993-1995, 2002 (Yahoo Finance)"
    young = _dividend_criterion(_listing(first=date(2000, 6, 1), start=2001))
    assert young.outcome is Outcome.FAIL and "since 2000-06-01" in young.observed
    pre_1962 = _dividend_criterion(_listing(first=date(1962, 1, 2), start=1995))
    assert pre_1962.outcome is Outcome.UNKNOWN                              # Yahoo's records start too late
    sec_only = _dividend_criterion(None)
    assert sec_only.outcome is Outcome.UNKNOWN and "SEC data" in sec_only.observed


def test_unclassified_balance_sheet_is_not_applicable():
    financials = _company()
    financials = financials[~financials["tag_renamed"].isin(["Total Current Assets", "Total Current Liabilities"])]
    rating = _rate(financials)
    d, e = _outcomes(rating.defensive.quality), _outcomes(rating.enterprising.quality)
    assert d["2-A"] is d["2-B"] is e["1-A"] is e["1-B"] is Outcome.NOT_APPLICABLE
    assert "debt $100" in {c.number: c.observed for c in rating.defensive.quality}["2-B"]
    assert rating.defensive.quality_outcome is Outcome.UNKNOWN and rating.grade != "Defensive"


def test_no_graham_number_fails_the_price_test():
    # A loss year drags the 3-year average EPS below zero: no Graham Number, so no price can meet 6x7.
    rows = _company()
    rows.loc[(rows["tag_renamed"] == "EPS (Diluted)") & (rows["fy"] == "2010") & (rows["fq"] == "FY"), "value"] = -20.0
    six_seven = next(c for c in _rate(rows).defensive.price if c.number == "6x7")
    assert six_seven.outcome is Outcome.FAIL and six_seven.observed.startswith("No Graham Number")


def _with_warrants(rows, count=4.7 * M, fair_value=None, year=2010):
    """Graham's National General example (Intelligent Investor, ch. 16), scaled: 5M shares, warrants worth $94M."""
    extra = {"Warrants Outstanding": count, "Shares Outstanding": 5 * M}
    if fair_value is not None:
        extra["Warrants (Fair Value)"] = fair_value
    rows = rows[~((rows["tag_renamed"] == "Shares Outstanding") & (rows["fy"] == str(year)))]
    return pd.concat([rows, pd.DataFrame([{"stmt": "BS", "tag_renamed": k, "value": v, "fy": str(year), "fq": "FY",
                                           "qtrs": "0", "data_date": f"{year}1231"} for k, v in extra.items()])])


def _listed(price=20.0):
    return lambda t: ("ABCWW", price, date(2026, 12, 2))


def _unlisted(t):
    raise AnalysisError("No listed warrant for ABC on Yahoo Finance")


def test_warrants_add_their_market_value_to_the_price():
    adjustment = graham.warrant_adjustment("abc", _with_warrants(_company()), 24.50, _listed())
    assert adjustment.value == pytest.approx(94 * M) and adjustment.per_share == pytest.approx(18.80)
    assert adjustment.adjusted_price == pytest.approx(43.30) and "ABCWW" in adjustment.source


def test_unlisted_warrants_use_the_filed_fair_value_else_no_adjustment():
    filed = graham.warrant_adjustment("abc", _with_warrants(_company(), fair_value=94 * M), 24.50, _unlisted)
    assert filed.adjusted_price == pytest.approx(43.30) and filed.source.startswith("fair value filed for 2010-12-31")
    unknown = graham.warrant_adjustment("abc", _with_warrants(_company()), 24.50, _unlisted)
    assert unknown.adjusted_price is None and unknown.price == 24.50 and "not adjusted" in unknown.source


def test_only_the_latest_balance_sheet_counts_for_warrants():
    assert graham.warrant_adjustment("abc", _company(), 24.50, _listed()) is None
    expired = _with_warrants(_company(), year=2005)             # reported in 2005, gone by 2010
    assert graham.warrant_adjustment("abc", expired, 24.50, _listed()) is None


def test_rating_judges_price_at_the_warrant_adjusted_price():
    rows = _with_warrants(_company())
    rating = graham.rate("abc", "ABC CORP", 3571, rows, lambda t: (24.50, date(2026, 12, 2)), None, _listed())
    assert rating.current_price == 24.50 and rating.defensive.current_price == pytest.approx(43.30)
    assert rating.defensive.price[0].observed == "price 43.30"
    unadjusted = graham.rate("abc", "ABC CORP", 3571, rows, lambda t: (24.50, date(2026, 12, 2)))
    assert unadjusted.warrants is None and unadjusted.defensive.current_price == 24.50


AAA = lambda: (0.05, date(2026, 12, 4))   # noqa: E731  (Moody's Aaa at 5.00%)


def test_growth_formula_values_the_steady_company():
    rating = graham.rate("abc", "ABC CORP", 3571, _company(), lambda t: (30.0, date(2026, 12, 2)), aaa_yield=AAA)
    value = rating.growth_value
    # eps3 = 4.6 (FY2008-10), FY2001-03 average 3.2: g = (4.6 / 3.2)^(1/7) - 1 = 5.32%
    assert value.value == round(4.6 * (8.5 + 2 * 5.32) * 4.4 / 5.0, 2) == 77.48
    assert value.formula == "4.60 (3-year avg EPS) x (8.5 + 2 x 5.32 (growth, %)) x 4.4 / 5 (Moody's Aaa yield, %, 2026-12-04)"
    assert value.growth.startswith("5.32% a year = (4.60 / 3.20)^(1/7) - 1")
    assert value.verdict == "Undervalued by 158.27%."


def test_growth_formula_holds_growth_to_its_limits():
    falling = _company()
    early = falling["fy"].isin(["2001", "2002", "2003"]) & (falling["tag_renamed"] == "EPS (Diluted)")
    falling.loc[early, "value"] = 9.0                       # EPS fell from 9 to 4.6: growth held to 0
    value = graham.rate("abc", "ABC CORP", 3571, falling, lambda t: (30.0, date(2026, 12, 2)), aaa_yield=AAA).growth_value
    assert value.value == round(4.6 * 8.5 * 4.4 / 5.0, 2)
    assert "held to 0.0-0.2" in value.growth


def test_growth_formula_says_why_there_is_no_value():
    assert _rate(_company()).growth_value.formula == "No Aaa bond yield on this server."
    assert _rate(_company()).growth_value.growth                      # growth is still shown

    def down():
        raise AnalysisError("FRED is unreachable")
    unreachable = graham.rate("abc", "ABC CORP", 3571, _company(), lambda t: (30.0, date(2026, 12, 2)), aaa_yield=down)
    assert (unreachable.growth_value.value, unreachable.growth_value.formula) == (None, "FRED is unreachable")

    short = graham.rate("abc", "ABC CORP", 3571, _company(years=range(2005, 2011)), lambda t: (30.0, date(2026, 12, 2)),
                        aaa_yield=AAA).growth_value
    assert short.value is None and short.formula == "Growth needs EPS for FY2001-FY2003." and short.verdict is None

    loss = graham.rate("abc", "ABC CORP", 3571, _company(years=range(1991, 2011)).assign(
        value=lambda f: f["value"].where(f["tag_renamed"] != "EPS (Diluted)", -1.0)),
        lambda t: (30.0, date(2026, 12, 2)), aaa_yield=AAA).growth_value
    assert loss.value is None and "needs positive earnings" in loss.formula


def test_one_off_charge_does_not_move_the_growth_windows():
    """FY2001 hit by a one-off charge (EPS 0.3): the FY2001-03 median stays 3.2, so criterion 5 and the
    growth formula are as for the steady company (with averages the start would be 2.3 and g 10.2%)."""
    charged = _company()
    charged.loc[(charged["fy"] == "2001") & (charged["tag_renamed"] == "EPS (Diluted)"), "value"] = 0.3
    rating = graham.rate("abc", "ABC CORP", 3571, charged, lambda t: (30.0, date(2026, 12, 2)), aaa_yield=AAA)
    five = next(c for c in rating.defensive.quality if c.number == "5")
    assert five.observed == "median EPS 3.20 (FY2001-2003) -> 4.60 (FY2008-2010)"
    assert five.outcome is Outcome.PASS
    assert rating.growth_value.value == 77.48 and "(median EPS FY2008-2010 / FY2001-2003)" in rating.growth_value.growth


def test_criterion_five_compares_medians():
    flat = _company()
    eps = flat["tag_renamed"] == "EPS (Diluted)"
    flat.loc[eps, "value"] = 2.0
    flat.loc[eps & flat["fy"].isin(["2009"]), "value"] = 9.0       # one boom year does not pass the test
    five = next(c for c in _rate(flat).defensive.quality if c.number == "5")
    assert five.outcome is Outcome.FAIL and five.observed == "median EPS 2.00 (FY2001-2003) -> 2.00 (FY2008-2010)"


def test_margin_of_safety_is_earning_power_over_the_aaa_yield():
    # EPS FY2001-2010 = 3.0 .. 4.8, average 3.9; price 30: earnings yield 13%, Aaa 5%: 8 points, 80% over ten years.
    margin = graham.rate("abc", "ABC CORP", 3571, _company(), lambda t: (30.0, date(2026, 12, 2)),
                         aaa_yield=AAA).margin_of_safety
    assert margin.earning_power == pytest.approx(3.9) and margin.basis_text == "average EPS, FY2001-FY2010 (10 years)"
    assert margin.earnings_yield == pytest.approx(0.13) and margin.margin == pytest.approx(0.08)
    assert margin.ten_year_margin == pytest.approx(0.8) and margin.reason == ""

    dear = graham.rate("abc", "ABC CORP", 3571, _company(), lambda t: (100.0, date(2026, 12, 2)),
                       aaa_yield=AAA).margin_of_safety
    assert dear.margin == pytest.approx(0.039 - 0.05)                # bonds earn more: negative margin


def test_margin_of_safety_says_why_it_cannot_be_measured():
    short = graham.rate("abc", "ABC CORP", 3571, _company(years=range(2005, 2011)), lambda t: (30.0, date(2026, 12, 2)),
                        aaa_yield=AAA).margin_of_safety
    assert short.margin is None and "at least 7 of the fiscal years FY2001-FY2010; 6 reported" in short.reason
    seven = graham.rate("abc", "ABC CORP", 3571, _company(years=range(2004, 2011)), lambda t: (30.0, date(2026, 12, 2)),
                        aaa_yield=AAA).margin_of_safety
    assert seven.basis_text == "average EPS, FY2004-FY2010 (7 years)" and seven.margin is not None
    assert _rate(_company()).margin_of_safety.reason == "No Aaa bond yield on this server."


def test_margin_of_safety_on_five_years():
    def margin(basis, financials=None):
        return graham.rate("abc", "ABC CORP", 3571, _company() if financials is None else financials,
                           lambda t: (30.0, date(2026, 12, 2)), aaa_yield=AAA, margin_basis=basis).margin_of_safety

    five = margin(graham.PAST_5)                                      # EPS FY2006-2010 = 4.0 .. 4.8
    assert five.earning_power == pytest.approx(4.4) and five.basis_text == "average EPS, FY2006-FY2010 (5 years)"
    assert five.margin == pytest.approx(4.4 / 30 - 0.05) and five.basis == graham.PAST_5
    assert "at least 5 of the fiscal years FY2006-FY2010; 4 reported" in margin(
        graham.PAST_5, financials=_company(years=range(2007, 2011))).reason

    with pytest.raises(AnalysisError, match="basis must be one of"):
        margin("projected")


def test_target_price_leaves_grahams_margin_of_safety():
    margin = graham.rate("abc", "ABC CORP", 3571, _company(), lambda t: (30.0, date(2026, 12, 2)),
                         aaa_yield=AAA).margin_of_safety
    assert margin.target_price == pytest.approx(39.0) and margin.target_pe == pytest.approx(10.0)  # 3.9 / (5% + 5%)
    at_target = replace(margin, price=margin.target_price)
    assert at_target.margin == pytest.approx(MarginOfSafety.TARGET_MARGIN)
    assert replace(margin, earning_power=-1.0).target_price is None
    assert replace(margin, bond_yield=None).target_price is None and replace(margin, bond_yield=None).target_pe is None


def test_target_price_needs_no_price_today():
    def no_price(t):
        raise AnalysisError("no quote")

    margin = graham.rate("abc", "ABC CORP", 3571, _company(), no_price, aaa_yield=AAA).margin_of_safety
    assert margin.margin is None and margin.reason == "No price today." and margin.target_price == pytest.approx(39.0)


def test_margin_of_safety_names_both_missing_inputs():
    def no_price(t):
        raise AnalysisError("no quote")

    def no_yield():
        raise AnalysisError("FRED is unreachable.")

    margin = graham.rate("abc", "ABC CORP", 3571, _company(), no_price, aaa_yield=no_yield).margin_of_safety
    assert margin.reason == "FRED is unreachable. No price today." and margin.target_price is None
