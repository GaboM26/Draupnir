from datetime import date

import pandas as pd
import pytest

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.models.valuation import Beta, CapmInputs
from draupnir.services import ratios

QUARTERS = (("2009", "Q3", "20090930"), ("2009", "Q4", "20091231"), ("2010", "Q1", "20100331"), ("2010", "Q2", "20100630"))
PER_QUARTER = [("IS", "Total Revenue", 100.0), ("IS", "Gross Profit", 40.0), ("IS", "Operating Income", 20.0),
               ("IS", "Net Income", 10.0), ("IS", "EPS (Diluted)", 0.5), ("IS", "Interest Expense", 2.0),
               ("IS", "Dividends Per Share", 0.25), ("CF", "Depreciation And Amortization", 5.0),
               ("CF", "Cash From Operating Activities", 15.0), ("CF", "Capital Expenditures", 5.0)]
BALANCE = [("Cash And Cash Equivalents", 50.0), ("Long-Term Debt (Non-current)", 100.0), ("Long-Term Debt (Current)", 20.0),
           ("Total Current Assets", 200.0), ("Total Current Liabilities", 100.0), ("Total Assets", 1000.0),
           ("Total Stockholders' Equity", 400.0), ("Goodwill", 50.0), ("Intangible Assets, Net", 30.0),
           ("Shares Outstanding", 20.0)]


def financials(per_quarter=PER_QUARTER, quarters=QUARTERS, balance=BALANCE):
    rows = [{"stmt": s, "tag_renamed": n, "value": v, "fy": fy, "fq": fq, "qtrs": "0", "data_date": d}
            for fy, fq, d in quarters for s, n, v in per_quarter]
    fy, fq, d = quarters[-1]
    rows += [{"stmt": "BS", "tag_renamed": n, "value": v, "fy": fy, "fq": fq, "qtrs": "0", "data_date": d} for n, v in balance]
    return pd.DataFrame(rows).reindex(columns=list(FINANCIAL_COLUMNS))


def values(report) -> dict[str, float | None]:
    return {r.name: r.value for g in report.groups for r in g.ratios}


def test_worked_example():
    # TTM: revenue 400, gross 160, operating 80, net 40, EPS 2.0, interest 8, DPS 1.0, D&A 20, CFO 60, capex 20.
    # Market cap 40 x 20 = 800; debt 100 + 20 = 120; EV = 800 + 120 - 50 = 870; EBITDA 80 + 20 = 100.
    report = ratios.compute("abc", "2010Q2", financials(), 40.0, date(2026, 11, 30))
    assert report.fiscal_period == "2010Q2" and report.period_end == date(2010, 6, 30)
    found = values(report)
    assert found.pop("PEG") is None            # no 10-K EPS, so no growth rate (see test_peg_on_past_eps_growth)
    assert found == pytest.approx({            # modern standard: no Graham-only lines
        "P/E (TTM)": 20.0, "P/B": 2.0, "Book value (NAV) / share": 20.0, "P/tangible book": 2.5,   # tangible (400-80)/20 = 16
        "EV/EBITDA": 8.7, "P/S": 2.0, "EV/Sales": 2.175, "FCF yield": 0.05, "Dividend yield": 0.025, "Payout ratio": 0.5,
        "Gross margin": 0.4, "Operating margin": 0.2, "Net / sales": 0.1, "ROE": 0.1, "ROA": 0.04,
        "Current ratio": 2.0, "Debt / equity": 0.3, "Net debt / EBITDA": 0.7, "Interest coverage": 10.0,
    })


def test_capital_expenditures_filed_in_parts():
    parts = [("CF", "Payments For Flight Equipment", 4.0), ("CF", "Payments To Acquire Other Property Plant And Equipment", 1.0)]
    rows = [r for r in PER_QUARTER if r[1] != "Capital Expenditures"]
    report = ratios.compute("abc", "2010Q2", financials(rows + parts), 40.0, date(2026, 11, 30))
    assert values(report)["FCF yield"] == pytest.approx(0.05)       # (60 - 20) / 800, as with the whole line


def test_loss_and_missing_lines_give_reasons_not_numbers():
    loss = [(s, n, -v if n in ("Net Income", "EPS (Diluted)") else v) for s, n, v in PER_QUARTER]
    no_debt = [(n, v) for n, v in BALANCE if "Debt" not in n]
    report = ratios.compute("abc", "2010Q2", financials(loss, balance=no_debt), 40.0, date(2026, 11, 30))
    by_name = {r.name: r for g in report.groups for r in g.ratios}
    assert by_name["P/E (TTM)"].value is None and by_name["P/E (TTM)"].missing == "EPS is negative"
    assert by_name["Net / sales"].value == pytest.approx(-0.1)
    assert by_name["Debt / equity"].value == 0.0 and "counted as zero debt" in report.notes[0]


def test_trailing_sums_need_four_consecutive_quarters():
    report = ratios.compute("abc", "2010Q2", financials(quarters=QUARTERS[1:]), 40.0, date(2026, 11, 30))
    by_name = {r.name: r for g in report.groups for r in g.ratios}
    assert by_name["P/E (TTM)"].value is None and by_name["P/E (TTM)"].missing == "EPS not reported"
    assert by_name["P/B"].value == 2.0   # balance sheet ratios still work


SALES_FILED = {                # Southwest Gas: Centuri is in the first two quarters of 2025 and in no later figure
    ("2025", "Q1", "20250331", "0"): 1296.0, ("2025", "Q2", "20250630", "0"): 1120.0, ("2025", "Q3", "20250930", "0"): 317.0,
    ("2025", "Q4", "20251231", "0"): 480.0, ("2025", "FY", "20251231", "4"): 1940.0,
    ("2026", "Q1", "20260331", "0"): 585.0, ("2026", "Q1", "20250331", "1"): 746.0,
}


def _trailing_sales(filed: dict, end: str) -> float | None:
    rows = pd.DataFrame([{"stmt": "IS", "tag_renamed": "Total Revenue", "value": v, "fy": fy, "fq": fq, "qtrs": qtrs, "data_date": d,
                          "uom": "USD"} for (fy, fq, d, qtrs), v in filed.items()]).reindex(columns=list(FINANCIAL_COLUMNS))
    return ratios._Trailing(rows, end).value(ratios.REVENUE, "IS", ranked=True)


def test_a_year_restated_midway_is_not_mixed_with_its_old_quarters():
    assert _trailing_sales(SALES_FILED, "20260331") == 1940 + 585 - 746
    assert _trailing_sales(SALES_FILED, "20251231") == 1940                 # the year as filed, not its quarters' sum


def test_a_business_left_out_this_year_is_not_in_the_year_to_date():
    earlier = {("2024", "Q4", "20241231", "0"): 1400.0, ("2024", "FY", "20241231", "4"): 5100.0, ("2024", "Q1", "20240331", "0"): 1580.0,
               ("2024", "Q2", "20240630", "0"): 1180.0, ("2024", "Q3", "20240930", "0"): 940.0, ("2025", "Q3", "20250930", "3"): 1460.0}
    assert _trailing_sales({**SALES_FILED, **earlier}, "20250930") == 1400 + 1460


def test_quarters_within_five_percent_of_the_year_add_up_and_per_share_lines_are_only_summed():
    ends = ("20250331", "20250630", "20250930", "20251231")
    def trailing(quarter: float, unit: str) -> float | None:
        rows = [("0", f"Q{i + 1}", end, quarter) for i, end in enumerate(ends)] + [("4", "FY", ends[-1], 100.0)]
        frame = pd.DataFrame([{"stmt": "IS", "tag_renamed": "Line", "fy": "2025", "fq": fq, "data_date": d, "qtrs": q, "value": v,
                               "uom": unit} for q, fq, d, v in rows]).reindex(columns=list(FINANCIAL_COLUMNS))
        return ratios._Trailing(frame, ends[-1]).value(("Line",), "IS")
    assert trailing(24.0, "USD") == 96.0
    assert trailing(23.0, "USD") == 100.0
    assert trailing(23.0, "USD/shares") == 92.0


def test_the_year_and_the_months_come_from_one_line_when_one_gives_both():
    # Xylem 2013: a stray "Revenues" for the half year beside its net sales
    rows = [("Net Sales", "2012", "FY", "20121231", "4", 3791.0), ("Net Sales", "2013", "Q2", "20130630", "2", 1839.0),
            ("Net Sales", "2013", "Q2", "20120630", "2", 1891.0), ("Net Sales", "2013", "Q2", "20130630", "0", 960.0),
            ("Total Revenue", "2012", "FY", "20121231", "4", 2.0), ("Total Revenue", "2013", "Q2", "20130630", "2", 1.0)]
    frame = pd.DataFrame([{"stmt": "IS", "tag_renamed": n, "fy": fy, "fq": fq, "data_date": d, "qtrs": q, "value": v, "uom": "USD"}
                          for n, fy, fq, d, q, v in rows]).reindex(columns=list(FINANCIAL_COLUMNS))
    assert ratios._Trailing(frame, "20130630").value(ratios.REVENUE, "IS", ranked=True) == 3791 + 1839 - 1891


def test_a_part_under_another_name_is_not_taken_for_a_restated_year():
    rows = [("Depreciation And Amortization", "2026", "FY", "20260131", "4", 1200.0)]        # Salesforce, fiscal 2026
    whole = "Depreciation And Amortization (Without Depletion)"
    rows += [(whole, "2026", "FY", "20260131", "4", 3600.0), (whole, "2027", "Q1", "20260430", "1", 985.0),
             (whole, "2027", "Q1", "20250430", "1", 900.0), (whole, "2027", "Q1", "20260430", "0", 985.0)]
    rows += [(whole, "2026", fq, end, "0", 900.0)
             for fq, end in (("Q1", "20250430"), ("Q2", "20250731"), ("Q3", "20251031"), ("Q4", "20260131"))]
    frame = pd.DataFrame([{"stmt": "CF", "tag_renamed": n, "fy": fy, "fq": fq, "data_date": d, "qtrs": q, "value": v, "uom": "USD"}
                          for n, fy, fq, d, q, v in rows]).reindex(columns=list(FINANCIAL_COLUMNS))
    assert ratios._Trailing(frame, "20260131").value(ratios.DEPRECIATION, "CF") == 3600
    assert ratios._Trailing(frame, "20260430").value(ratios.DEPRECIATION, "CF") == 3685


def test_a_missing_quarter_is_covered_by_the_year_to_date():
    gap = {k: v for k, v in SALES_FILED.items() if k[:2] not in {("2025", "Q1"), ("2025", "Q2")}}     # IDACORP, MGE
    assert _trailing_sales(gap, "20260331") == 1940 + 585 - 746
    no_comparative = {k: v for k, v in gap.items() if k[2] != "20250331"}
    assert _trailing_sales(no_comparative, "20260331") is None


THREE_YEARS = tuple((str(y), f"Q{q + 1}", f"{y}{('0331', '0630', '0930', '1231')[q]}") for y in (2008, 2009, 2010) for q in range(4))


def test_graham_lines_and_benchmarks():
    # Three years of quarterly EPS 0.5: average annual EPS 2.0, so P/E 40 / 2 = 20; P/B 40 / 20 = 2.
    report = ratios.compute("abc", "2010Q4", financials(quarters=THREE_YEARS), 40.0, date(2026, 11, 30), "graham")
    by_name = {r.name: r for g in report.groups for r in g.ratios}
    assert report.standard == "graham"
    assert by_name["P/E (3-year avg EPS)"].value == 20.0
    assert by_name["P/E x P/B"].value == 40.0
    pe3 = by_name["P/E (3-year avg EPS)"]
    assert (pe3.benchmark, pe3.meets) == ("at most 15x", False) and "Intelligent Investor" in pe3.literature
    assert by_name["Current ratio"].meets is True                  # 2.0, Graham's floor
    assert by_name["EV/EBITDA"].meets is None and "Not a Graham measure" in by_name["EV/EBITDA"].literature
    assert by_name["Book value (NAV) / share"].benchmark == ""


def test_modern_benchmarks_are_the_default():
    report = ratios.compute("abc", "2010Q4", financials(quarters=THREE_YEARS), 40.0, date(2026, 11, 30))
    by_name = {r.name: r for g in report.groups for r in g.ratios}
    assert report.standard == "modern" and "P/E (3-year avg EPS)" not in by_name
    assert (by_name["P/E (TTM)"].benchmark, by_name["P/E (TTM)"].meets) == ("about 20x or less", True)          # 40 / 2.0
    assert (by_name["Current ratio"].benchmark, by_name["Current ratio"].meets) == ("at least 1.0x", True)
    assert by_name["P/B"].meets is None and by_name["P/B"].literature                               # reference only
    with pytest.raises(AnalysisError, match="Unknown standard"):
        ratios.compute("abc", "2010Q4", financials(), 40.0, date(2026, 11, 30), "lynch")


def _with_annual_eps(eps_by_year):
    """THREE_YEARS of quarterly figures plus 10-K diluted EPS rows for `eps_by_year`."""
    annual = pd.DataFrame([{"stmt": "IS", "tag_renamed": "EPS (Diluted)", "value": v, "fy": str(y), "fq": "FY",
                            "qtrs": "4", "data_date": f"{y}1231"} for y, v in eps_by_year.items()])
    return pd.concat([financials(quarters=THREE_YEARS), annual.reindex(columns=list(FINANCIAL_COLUMNS))],
                     ignore_index=True)


def test_peg_on_past_eps_growth():
    # 10-K EPS averages 1.0 (FY2001-2003) -> 2.0 (FY2008-2010): (2 / 1)^(1/7) - 1 = 10.41% a year.
    # TTM EPS 2.0 at price 40: P/E 20, PEG 20 / 10.41 = 1.92.
    rising = {y: (1.0 if y <= 2003 else 2.0) for y in range(2001, 2011)}
    report = ratios.compute("abc", "2010Q4", _with_annual_eps(rising), 40.0, date(2026, 11, 30))
    peg = {r.name: r for g in report.groups for r in g.ratios}["PEG"]
    assert peg.value == pytest.approx(20 / 10.41)
    assert (peg.benchmark, peg.meets) == ("at most 1.0", False) and "Lynch" in peg.literature
    falling = {y: (2.0 if y <= 2003 else 1.0) for y in range(2001, 2011)}
    report = ratios.compute("abc", "2010Q4", _with_annual_eps(falling), 40.0, date(2026, 11, 30))
    peg = {r.name: r for g in report.groups for r in g.ratios}["PEG"]
    assert peg.value is None and peg.missing.startswith("EPS did not grow")
    report = ratios.compute("abc", "2010Q4", financials(quarters=THREE_YEARS), 40.0, date(2026, 11, 30))
    peg = {r.name: r for g in report.groups for r in g.ratios}["PEG"]
    assert peg.missing == "EPS growth not measurable: no 10-K EPS loaded"


def test_graham_view_prices_in_warrants():
    # 4 warrants at $5 = $20 over 20 shares: $1 a share, so the Graham view prices the stock at $41.
    rows = financials(quarters=THREE_YEARS, balance=[*BALANCE, ("Warrants Outstanding", 4.0)])
    listed = lambda t: ("ABCW", 5.0, date(2026, 12, 2))
    graham_view = ratios.compute("abc", "2010Q4", rows, 40.0, date(2026, 11, 30), "graham", listed)
    assert graham_view.price == 40.0 and graham_view.warrants.adjusted_price == 41.0
    assert values(graham_view)["P/E (3-year avg EPS)"] == 20.5
    modern = ratios.compute("abc", "2010Q4", rows, 40.0, date(2026, 11, 30), "modern", listed)
    assert modern.warrants is None and values(modern)["P/B"] == 2.0


def test_debt_due_within_a_year_is_the_filed_total_or_its_parts_whichever_is_larger():
    def debt(lines: dict[str, float]) -> float:
        return ratios.total_debt(lambda names: next((lines[n] for n in names if n in lines), None), [])

    noncurrent = {"Long-Term Debt (Non-current)": 68.7}
    assert debt({**noncurrent, "Debt (Current)": 5.6}) == pytest.approx(74.3)                     # UNH files only the total
    assert debt({**noncurrent, "Debt (Current)": 2.3, "Commercial Paper": 0.5}) == pytest.approx(71.0)  # CI: total takes in the paper
    assert debt({**noncurrent, "Debt (Current)": 6.9, "Long-Term Debt (Current)": 1.6,
                 "Short-Term Borrowings": 9.2}) == pytest.approx(79.5)                             # parts larger: borrowings shown apart
    assert debt({**noncurrent, "Long Term Debt And Capital Lease Obligations (Current)": 4.9}) == pytest.approx(73.6)  # KO, HD


def test_ebitda_uses_depreciation_without_depletion_only_when_dda_is_not_filed():
    assert ratios.DEPRECIATION.index("Depreciation And Amortization") < ratios.DEPRECIATION.index(
        "Depreciation And Amortization (Without Depletion)")


def test_market_risk_group():
    capm = CapmInputs(Beta(1.3, 1.2, 60, date(2021, 12, 31), date(2026, 11, 30), "SPY"), 0.045, date(2026, 11, 30))
    report = ratios.compute("abc", "2010Q2", financials(), 40.0, date(2026, 11, 30), capm=capm)
    group = report.groups[-1]
    assert group.name == "Market risk"
    assert {r.name: r.value for r in group.ratios} == {"Beta": 1.3, "Adjusted beta": 1.2, "Cost of equity (CAPM)": 0.105}
    assert "60 monthly total returns vs SPY" in group.ratios[0].formula
    missing = ratios.compute("abc", "2010Q2", financials(), 40.0, date(2026, 11, 30), capm="no prices").groups[-1]
    assert [r.missing for r in missing.ratios] == ["no prices"] * 3
    assert "Market risk" not in [g.name for g in ratios.compute("abc", "2010Q2", financials(), 40.0, date(2026, 11, 30)).groups]
    graham = ratios.compute("abc", "2010Q2", financials(), 40.0, date(2026, 11, 30), ratios.GRAHAM, capm=capm).groups[-1]
    assert all("Not a Graham measure" in r.literature for r in graham.ratios)


def test_financials_group_only_for_the_financials_sector():
    # TTM provision 4 x 2 = 8; loans 400; assets 1000 / equity 400 = 2.5; net income 40: ROA 4%, ROE 10% = 4% x 2.5.
    rows = financials([*PER_QUARTER, ("IS", "Provision For Loan Losses", 2.0)], balance=[*BALANCE, ("Loans, Net Of Allowance", 400.0)])

    def report(sector, standard="modern", rows=rows):
        return ratios.compute("abc", "2010Q2", rows, 40.0, date(2026, 11, 30), standard, sector=sector)

    bank = report("Financials")
    assert [g.name for g in bank.groups] == ["Valuation", "Financials", "Profitability", "Financial health"]
    group = {r.name: r for r in bank.groups[1].ratios}
    assert {name: r.value for name, r in group.items()} == pytest.approx(
        {"Leverage": 2.5, "ROA": 0.04, "ROE": 0.1, "Loan loss provision": 8.0, "Provision / loans": 0.02})
    assert (group["ROA"].benchmark, group["ROE"].benchmark) == ("at least 1%", "at least 10%")
    assert not {"ROA", "ROE"} & {r.name for r in bank.groups[2].ratios}              # moved, not repeated
    assert all(r.literature for r in report("Financials", "graham").groups[1].ratios)

    for sector in ("Information Technology", None):
        other = report(sector)
        assert "Financials" not in [g.name for g in other.groups] and "Leverage" not in values(other)
        assert {r.name: r for g in other.groups for r in g.ratios}["ROA"].benchmark == "at least 5%"

    insurer = {r.name: r for r in report("Financials", rows=financials()).groups[1].ratios}
    assert insurer["Leverage"].value == 2.5
    assert insurer["Loan loss provision"].missing == insurer["Provision / loans"].missing \
        == "four quarters of loan loss provision not reported"


def test_a_release_of_loan_loss_reserves_is_a_negative_provision():
    rows = financials([*PER_QUARTER, ("IS", "Provision For Credit Losses", -2.0)], balance=[*BALANCE, ("Notes Receivable Net", 400.0)])
    found = values(ratios.compute("abc", "2010Q2", rows, 40.0, date(2026, 11, 30), sector="Financials"))
    assert (found["Loan loss provision"], found["Provision / loans"]) == (-8.0, -0.02)


def test_the_provision_is_the_filed_total_or_loans_plus_unfunded_commitments():
    def provision(*lines, rows=None):
        rows = financials([*PER_QUARTER, *(("IS", n, v) for n, v in lines)]) if rows is None else rows
        report = ratios.compute("abc", "2010Q2", rows, 40.0, date(2026, 11, 30), sector="Financials")
        return next(r for r in report.groups[1].ratios if r.name == "Loan loss provision")

    loans, commitments = ("Provision For Credit Losses (Loans Only)", 2.0), ("Provision For Unfunded Commitments", -0.5)
    assert provision(("Provision For Credit Losses", 3.0), loans, commitments).value == 12.0      # the total wins
    assert provision(loans, commitments).value == 6.0
    alone = provision(loans)
    assert alone.value == 8.0 and "no separate provision for unfunded commitments" in alone.formula

    rows = financials([*PER_QUARTER, ("IS", "Provision For Credit Losses", 3.0), ("IS", *loans)])
    dropped = rows[~((rows["tag_renamed"] == "Provision For Credit Losses") & (rows["data_date"] == "20100331"))]
    assert provision(rows=dropped).value == 8.0      # the total lacks a quarter: the loans' alone, not a mix


def test_provision_over_gross_loans_when_net_loans_are_not_filed():
    rows = financials([*PER_QUARTER, ("IS", "Provision For Credit Losses", 2.0)], balance=[*BALANCE, ("Loans, Before Allowance", 800.0)])
    ratio = ratios.compute("abc", "2010Q2", rows, 40.0, date(2026, 11, 30), sector="Financials").groups[1].ratios[-1]
    assert ratio.value == 0.01 and "before allowance" in ratio.formula
