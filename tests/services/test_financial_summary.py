from datetime import date

import pandas as pd
import pytest

from draupnir.models.graham import ListingHistory
from draupnir.services import financial_summary, ingest

M = 1_000_000
TODAY = date(2026, 12, 2)


def _company(extra_balance=None):
    """FY2010 10-K figures plus EPS back to FY2000, as Graham's chapter 18 tables need."""
    rows = [("IS", "EPS (Diluted)", 1.0 + 0.2 * (y - 1991), y) for y in range(2000, 2011)]
    rows += [("IS", "Total Revenue", 1000 * M, 2010), ("IS", "Net Income", 120 * M, 2010),
             ("IS", "Dividends Per Share", 0.5, 2010), ("IS", "Interest Expense", 10 * M, 2010),
             ("IS", "Income Before Taxes", 150 * M, 2010)]
    balance = {"Total Current Assets": 400 * M, "Total Current Liabilities": 150 * M,
               "Total Stockholders' Equity": 1000 * M, "Shares Outstanding": 100 * M,
               "Long-Term Debt (Non-current)": 100 * M, **(extra_balance or {})}
    rows += [("BS", name, value, 2010) for name, value in balance.items()]
    return pd.DataFrame([{"stmt": s, "tag_renamed": n, "value": v, "fy": str(y), "fq": "FY",
                          "qtrs": "0" if s == "BS" else "4", "data_date": f"{y}1231"} for s, n, v, y in rows])


def _figures(summary):
    return {f.key: f for f in summary.figures}


def test_graham_chapter_18_table():
    listing = ListingHistory(date(1980, 1, 2), {**{y: 0.4 for y in range(1981, 2027)}, 1990: 0.0})
    summary = financial_summary.summarize("abc", "ABC CORP", _company(), 30.0, TODAY, listing)
    f = _figures(summary)
    assert summary.fiscal_year == 2010
    assert f["market_value"].value == 3000 * M and f["debt"].value == 100 * M
    assert f["capitalization"].value == 3100 * M and f["book_per_share"].value == 10.0
    assert [f[k].value for k in ("eps_0", "eps_5", "eps_10")] == pytest.approx([4.8, 3.8, 2.8])
    assert f["dividends_since"].value == 1991                     # the run after the 1990 gap
    assert (f["pe"].value, f["pe"].note) == (pytest.approx(30 / 4.8), "FY2010") and f["pb"].value == pytest.approx(3.0)
    assert f["yield"].value == pytest.approx(0.5 / 30) and f["net_sales"].value == pytest.approx(0.12)
    assert f["earnings_book"].value == pytest.approx(0.12) and f["current_ratio"].value == pytest.approx(400 / 150)
    assert f["working_capital_debt"].value == pytest.approx(2.5)
    assert f["ps"].value == pytest.approx(3000 * M / f["sales"].value)
    assert f["interest_earned"].value == pytest.approx(16.0)       # (150 + 10) / 10
    assert f["growth_5"].value == pytest.approx(4.8 / 3.8 - 1) and f["growth_5"].label == "FY2010 versus FY2005"
    # Preferred and warrant rows are always there, saying when nothing is reported.
    assert (f["preferred"].value, f["preferred"].note) == (None, "none reported")
    assert (f["warrants"].value, f["warrants"].note) == (None, "none reported")
    assert f["net_for_common"].value == 120 * M
    assert len(financial_summary.rows([summary, summary])[0][1]) == 2


def _sales(**lines):
    """The summary's sales for a company whose 10-K states these revenue tags, in millions."""
    names = ingest.load_tag_map().set_index("tag")["name"]
    company = _company()
    other = company[company["tag_renamed"] != "Total Revenue"]
    revenue = pd.DataFrame([{"stmt": "IS", "tag_renamed": names[tag], "value": value * M, "fy": "2010", "fq": "FY",
                             "qtrs": "4", "data_date": "20101231"} for tag, value in lines.items()])
    summary = financial_summary.summarize("abc", "ABC CORP", pd.concat([other, revenue]), 30.0, TODAY)
    return _figures(summary)["sales"].value / M


def test_sales_are_the_company_total_whichever_tag_states_it():
    excluding, including = (f"RevenueFromContractWithCustomer{x}AssessedTax" for x in ("Excluding", "Including"))
    assert _sales(**{including: 60372}) == 60372                                               # TJX: the only one
    assert _sales(**{including: 9756, excluding: 9139}) == 9139                                # Constellation: excise tax
    assert _sales(**{including: 31741, "RegulatedAndUnregulatedOperatingRevenue": 32237}) == 32237       # Duke
    assert _sales(**{excluding: 1351, "RegulatedAndUnregulatedOperatingRevenue": 2036}) == 2036          # New Jersey Resources
    assert _sales(**{"Revenues": 4362, "RegulatedAndUnregulatedOperatingRevenue": 140}) == 4362          # Alliant


@pytest.mark.parametrize("eps, note", [(-1.0, "FY2010, deficit"), (None, "FY2010, EPS not reported")])
def test_no_price_earnings_says_why(eps, note):
    rows = _company()
    latest = (rows["tag_renamed"] == "EPS (Diluted)") & (rows["fy"] == "2010")
    rows = rows[~latest] if eps is None else rows.assign(value=rows["value"].mask(latest, eps))
    pe = _figures(financial_summary.summarize("abc", "ABC CORP", rows, 30.0, TODAY))["pe"]
    assert (pe.value, pe.note) == (None, note)


def test_warrants_and_preferred_as_in_table_18_7():
    rows = _company({"Warrants Outstanding": 10 * M, "Preferred Stock": 50 * M})
    summary = financial_summary.summarize("abc", "ABC CORP", rows, 30.0, TODAY, None,
                                          lambda t: ("ABCW", 5.0, TODAY))
    f = _figures(summary)
    assert f["warrants"].value == 50 * M and f["common_and_warrants"].value == 3050 * M
    assert f["capitalization"].value == 3050 * M + 100 * M + 50 * M
    assert f["adjusted_price"].value == pytest.approx(30.5)
    assert f["pe"].value == pytest.approx(30.5 / 4.8) and f["pe"].note == "FY2010, on the price adjusted for warrants"
    assert f["yield"].value == pytest.approx(0.5 / 30)            # on the quoted price, as Graham
    # No Yahoo record: SEC's fiscal years, where the fixture files a dividend line only for FY2010.
    assert (f["dividends_since"].value, f["dividends_since"].note) == (2010, "SEC fiscal years, from 2009")
    assert any("ABCW" in note for note in summary.notes)


def test_no_debt_and_falling_earnings():
    rows = _company()
    rows = rows[rows["tag_renamed"] != "Long-Term Debt (Non-current)"]
    rows.loc[(rows["tag_renamed"] == "EPS (Diluted)") & (rows["fy"] == "2010"), "value"] = 1.0
    f = _figures(financial_summary.summarize("abc", "ABC CORP", rows, 30.0, TODAY))
    assert f["debt"].value == 0.0 and f["working_capital_debt"].value is None
    assert f["working_capital_debt"].note == "no debt"
    assert f["growth_5"].value < 0                                # shown as "decrease"


def test_preferred_stock_as_in_tables_18_1b_and_18_8a():
    rows = pd.concat([_company({"Preferred Stock": 200 * M}),
                      pd.DataFrame([{"stmt": "IS", "tag_renamed": "Preferred Dividends", "value": 20 * M, "fy": "2010",
                                     "fq": "FY", "qtrs": "4", "data_date": "20101231"}])])
    f = _figures(financial_summary.summarize("abc", "ABC CORP", rows, 30.0, TODAY))
    assert f["preferred"].value == 200 * M and f["capitalization"].value == (3000 + 100 + 200) * M
    assert f["preferred_dividends"].value == 20 * M and f["net_for_common"].value == 100 * M   # 120 - 20
    assert f["book_per_share"].value == 8.0                       # (1000 - 200) / 100
    assert f["earnings_book"].value == pytest.approx(100 / 800)
    assert f["shares_converted"].value is None


def test_convertible_preferred_counted_as_common_as_in_table_18_2():
    rows = pd.concat([_company({"Preferred Stock": 200 * M}),
                      pd.DataFrame([{"stmt": "IS", "tag_renamed": n, "value": v, "fy": "2010", "fq": "FY", "qtrs": "4",
                                     "data_date": "20101231"}
                                    for n, v in (("Shares From Conversion Of Preferred", 25 * M),
                                                 ("Preferred Dividends", 20 * M))])])
    f = _figures(financial_summary.summarize("abc", "ABC CORP", rows, 30.0, TODAY))
    assert f["shares_converted"].value == 125 * M and f["market_value"].value == 30.0 * 125 * M
    assert f["preferred"].value is None and f["preferred"].note == "assumed converted into common"
    assert f["capitalization"].value == 30.0 * 125 * M + 100 * M   # the preferred is in the common now
    assert f["book_per_share"].value == 8.0                       # 1000 / 125
    assert f["net_for_common"].value == 120 * M


def test_related_company_is_the_closest_in_size():
    beverages = [("ko", 0.526), ("pep", 0.249), ("mnst", 0.111), ("kdp", 0.065)]
    assert financial_summary.related_companies("KO", beverages) == ["pep", "mnst", "kdp"]
    assert financial_summary.related_companies("pep", beverages)[0] == "ko"   # 2.1x apart, MNST 2.25x
    assert financial_summary.related_companies("zzz", beverages) == []
