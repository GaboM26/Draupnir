from datetime import date

import pytest

from draupnir.models.fund import FundHoldings, Holding
from draupnir.services import bonds

REPORT = date(2026, 9, 30)


def bond(name, value, principal, coupon, maturity, weight, category="DBT", issuer="CORP", default=False):
    return Holding(name, name, None, None, None, principal, "PA", value, weight, category, "US", issuer,
                   maturity, coupon, default)


def test_par_bond_yields_its_coupon_and_zero_coupon_bond_its_discount():
    assert bonds.yield_to_maturity(1.0, 0.05, 10.0) == pytest.approx(0.05, abs=1e-6)
    # zero-coupon, 2 years at 0.9: (1 / 0.9) ** (1 / 4) - 1 per half year
    assert bonds.yield_to_maturity(0.9, 0.0, 2.0) == pytest.approx(2 * ((1 / 0.9) ** 0.25 - 1), abs=1e-6)
    assert bonds.yield_to_maturity(0.95, 0.05, 10.0) > 0.05 > bonds.yield_to_maturity(1.05, 0.05, 10.0)


def test_modified_duration():
    assert bonds.modified_duration(0.0, 2.0, 0.04) == pytest.approx(2.0 / 1.02)      # zero: its maturity / (1 + y/2)
    # a 5% 10-year par bond: Macaulay 7.99 years, modified 7.79
    assert bonds.modified_duration(0.05, 10.0, 0.05) == pytest.approx(7.79, abs=0.01)


def test_summary_weights_yields_and_buckets_the_debt():
    positions = (
        bond("Treasury 2031", 600.0, 600.0, 0.04, date(2031, 3, 31), 0.6, issuer="UST"),            # at par: 4%
        bond("Corp 2027", 300.0, 300.0, 0.08, date(2027, 12, 31), 0.3, default=True),                # at par: 8%
        bond("Mortgage pool", 50.0, 100.0, 0.02, date(2056, 9, 1), 0.05, category="ABS-MBS", issuer="USGSE"),
        Holding("Cash fund", "Cash fund", None, None, None, 50.0, "NS", 50.0, 0.05, "STIV", "US", "RF"),
    )
    summary = bonds.summarize(FundHoldings("F", REPORT, 1000.0, positions, "a"))
    assert summary.debt_weight == pytest.approx(0.95)
    # par bonds yield their coupons (within a basis point: coupon dates count back from maturity and the first is paid whole); no pool
    assert summary.yield_to_maturity == pytest.approx(0.6 / 0.9 * 0.04 + 0.3 / 0.9 * 0.08, abs=1e-3)
    assert summary.priced_weight == pytest.approx(0.9) and summary.in_default == pytest.approx(0.3)
    assert summary.duration_source == "holdings" and 1 < summary.duration < 5
    assert dict(summary.maturities) == {"1-3 years": pytest.approx(0.3), "3-5 years": pytest.approx(0.6),
                                        "20 years or more": pytest.approx(0.05)}
    assert summary.issuers[0] == ("US Treasury", pytest.approx(0.6))
    assert bonds.expected_return(summary, 0.001) == pytest.approx(summary.yield_to_maturity - 0.001)
    assert bonds.expected_return(summary, None) is None                  # no expense ratio: costs unknown
    assert summary.average_coupon == pytest.approx((600 * 0.04 + 300 * 0.08 + 50 * 0.02) / 950)


def test_fund_dv01_gives_the_duration_whatever_its_sign():
    positions = (bond("Treasury 2031", 1000.0, 1000.0, 0.04, date(2031, 9, 30), 1.0, issuer="UST"),)
    for dv01 in (-0.45, 0.45):
        summary = bonds.summarize(FundHoldings("F", REPORT, 1000.0, positions, "a", dv01=dv01))
        assert (summary.duration, summary.duration_source) == (pytest.approx(4.5), "fund")


def test_distressed_bond_is_left_out_of_the_yield():
    positions = (bond("Treasury 2031", 900.0, 900.0, 0.04, date(2031, 3, 31), 0.9, issuer="UST"),
                 bond("Near default", 50.0, 100.0, 0.06, date(2026, 10, 15), 0.05))     # half its principal, two weeks out
    summary = bonds.summarize(FundHoldings("F", REPORT, 1000.0, positions, "a"))
    assert summary.yield_to_maturity == pytest.approx(0.04, abs=1e-3) and summary.priced_weight == pytest.approx(0.9)


def test_par_bond_yields_its_coupon_between_coupon_dates():
    # within a few basis points: accrued interest is linear, the discount compounds (street convention)
    for years in (9.75, 9.6, 0.3):
        assert bonds.yield_to_maturity(1.0, 0.05, years) == pytest.approx(0.05, abs=3e-4)
    assert bonds.yield_to_maturity(1.0, 0.05, 9.6) == pytest.approx(0.05, abs=1e-5)


def test_yield_noise_close_to_maturity_is_left_out():
    positions = (bond("Treasury 2031", 900.0, 900.0, 0.04, date(2031, 3, 31), 0.9, issuer="UST"),
                 bond("Due in days", 101.0, 100.0, 0.05, date(2026, 10, 10), 0.1))      # above par, ten days out
    assert bonds.yield_to_maturity(1.01, 0.05, 10 / 365.25) < -0.05
    summary = bonds.summarize(FundHoldings("F", REPORT, 1000.0, positions, "a"))
    assert summary.yield_to_maturity == pytest.approx(0.04, abs=1e-3) and summary.priced_weight == pytest.approx(0.9)


def test_long_zero_coupon_bond_is_priced():
    positions = (bond("Strip 2056", 196.0, 1000.0, 0.0, date(2056, 9, 30), 1.0, issuer="UST"),)   # ~5.5% for 30 years
    summary = bonds.summarize(FundHoldings("F", REPORT, 196.0, positions, "a"))
    assert summary.yield_to_maturity == pytest.approx(0.055, abs=1e-3) and summary.priced_weight == pytest.approx(1.0)
