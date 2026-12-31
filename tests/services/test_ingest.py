from datetime import date

import pandas as pd
import pytest

from draupnir.services import figures, ingest


def _row(stmt, tag, fq, qtrs, value, fy="2010", cik="1"):
    return {"tag_sec": tag, "label_sec": tag, "report": "1", "line": "1", "stmt": stmt, "data_date": "20100630",
            "fy": fy, "fq": fq, "qtrs": qtrs, "uom": "USD", "tag_renamed": tag, "value": value,
            "line_item": None, "url": "u", "cik_id": cik}


def test_to_quarterly_derives_q2_cash_flow_from_prior_cumulative():
    final = pd.DataFrame([_row("CF", "Capex", "Q2", "2", 30.0), _row("BS", "Cash", "Q2", "0", 5.0)])
    history = pd.DataFrame([_row("CF", "Capex", "Q1", "1", 10.0)])
    out = ingest.to_quarterly(final, history)
    capex = out[out["tag_sec"] == "Capex"].set_index("qtrs")["value"]
    assert capex.to_dict() == {"0": 20.0, "2": 30.0}


def test_to_quarterly_splits_fiscal_year_and_derives_q4_income():
    final = pd.DataFrame([_row("IS", "Revenue", "FY", "4", 100.0)])
    history = pd.DataFrame([_row("IS", "Revenue", "Q3", "3", 70.0)])
    out = ingest.to_quarterly(final, history)
    got = sorted(zip(out["fq"], out["qtrs"], out["value"]))
    assert got == [("FY", "4", 100.0), ("Q4", "0", 30.0), ("Q4", "4", 100.0)]


def test_to_quarterly_derives_q4_income_when_the_cash_flow_statement_repeats_the_tag():
    # Net income is on both statements under one tag; the cash flow copy (derived first) must not
    # make the income statement's full-year value look like an already single-quarter Q4.
    final = pd.DataFrame([_row("CF", "Net Income", "FY", "4", 100.0), _row("IS", "Net Income", "FY", "4", 100.0)])
    history = pd.DataFrame([_row("CF", "Net Income", "Q3", "3", 70.0), _row("IS", "Net Income", "Q3", "3", 70.0)])
    out = ingest.to_quarterly(final, history)
    q4 = out[(out["fq"] == "Q4") & (out["qtrs"] == "0")]
    assert sorted(q4["stmt"]) == ["CF", "IS"] and set(q4["value"]) == {30.0}


def _fact(start, end, val, accn, fy, fp, form="10-Q", filed="2026-01-01"):
    entry = {"end": end, "val": val, "accn": accn, "fy": fy, "fp": fp, "form": form, "filed": filed}
    if start:
        entry["start"] = start
    return entry


def test_parse_company_keeps_current_period_values_and_derives_quarters():
    q1, q2, q3, k = "0001-26-000001", "0001-26-000002", "0001-26-000004", "0001-26-000003"
    facts = {"cik": 1, "facts": {
        "us-gaap": {
            "NetCashProvidedByUsedInOperatingActivities": {"label": "Operating cash", "units": {"USD": [
                _fact("2025-01-01", "2025-03-31", 10.0, q1, 2025, "Q1"),
                _fact("2025-01-01", "2025-06-30", 25.0, q2, 2025, "Q2"),
                _fact("2024-01-01", "2024-06-30", 99.0, q2, 2025, "Q2"),                 # comparative: kept apart
                _fact("2025-01-01", "2025-09-30", 40.0, q3, 2025, "Q3"),
                _fact("2025-01-01", "2025-12-31", 60.0, k, 2025, "FY", "10-K"),
                _fact("2025-01-01", "2025-12-31", 60.0, "0001-26-000009", 2025, "FY", "8-K"),  # not 10-K/10-Q
            ]}},
            "CashAndCashEquivalentsAtCarryingValue": {"label": "Cash", "units": {"USD": [
                _fact(None, "2025-06-30", 5.0, q2, 2025, "Q2"),
                _fact(None, "2024-12-31", 4.0, q2, 2025, "Q2"),                          # prior year end: dropped
            ]}},
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
            _fact(None, "2025-07-20", 7.0, q2, 2025, "Q2"),
            _fact(None, "2025-07-20", 3.0, q2, 2025, "Q2"),                              # second class: summed
        ]}}},
    }}
    submissions = {"cik": "0000000001", "name": "ABC CORP", "sic": "3571", "sicDescription": "ELECTRONIC COMPUTERS", "ein": "12",
                   "addresses": {"business": {"street1": "1 Main St", "city": "Town", "stateOrCountry": "NY"}}}
    company, rows = ingest.parse_company(
        submissions, facts, ingest.load_tag_map(), "abc"
    )

    assert (company["cik_id"], company["ticker"], company["sic"], company["countryba"]) == (1, "abc", 3571, "US")
    assert (company["sector"], company["sic_description"]) == ("Information Technology", "ELECTRONIC COMPUTERS")
    assert (company["form"], company["fy"], company["fp"], company["adsh"], company["period"]) == (
        "10-K", 2025, "FY", k, 20251231)
    ocf = rows[rows["tag_renamed"] == "Cash From Operating Activities"]
    earlier = ocf[ocf["data_date"] == "20240630"]
    assert list(zip(earlier["fq"], earlier["qtrs"], earlier["value"])) == [("Q2", "2", 99.0)]
    ocf = ocf.drop(index=earlier.index)
    assert sorted(zip(ocf["fq"], ocf["qtrs"], ocf["value"])) == [
        ("FY", "4", 60.0), ("Q1", "0", 10.0), ("Q1", "1", 10.0), ("Q2", "0", 15.0), ("Q2", "2", 25.0),
        ("Q3", "0", 15.0), ("Q3", "3", 40.0), ("Q4", "0", 20.0), ("Q4", "4", 60.0)]
    q2_balance = rows[(rows["stmt"] == "BS") & (rows["fq"] == "Q2")].set_index("tag_renamed")["value"]
    assert q2_balance.to_dict() == {"Cash And Cash Equivalents": 5.0, "Shares Outstanding": 10.0}
    assert set(rows["cik_id"]) == {"1"}
    assert rows["url"].str.startswith("https://www.sec.gov/Archives/edgar/data/1/").all()


def test_shares_fall_back_to_balance_sheet_count_without_cover_page_value():
    accn = "0002-26-000001"
    facts = {"cik": 2, "facts": {"us-gaap": {
        "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [_fact(None, "2026-09-30", 5.0, accn, 2026, "Q3")]}},
        "CommonStockSharesOutstanding": {"units": {"shares": [
            _fact(None, "2025-12-31", 11.0, accn, 2026, "Q3"),     # prior year end: ignored
            _fact(None, "2026-09-30", 12.0, accn, 2026, "Q3"),
        ]}},
    }}}
    _, rows = ingest.parse_company({"cik": "2"}, facts, ingest.load_tag_map(), "two")
    assert rows.loc[rows["tag_renamed"] == "Shares Outstanding", "value"].tolist() == [12.0]


def test_parse_company_without_facts():
    company, rows = ingest.parse_company(
        {"cik": "5", "name": "NO XBRL"}, {"cik": 5, "facts": {}}, ingest.load_tag_map(), "nox"
    )
    assert rows.empty and company.get("fy") is None


def test_per_share_figures_are_restated_for_splits_after_the_filing():
    # A 4-for-1 split on 2025-08-31: the Q3 10-Q (filed before) reports 9-month EPS on the old basis,
    # the 10-K (filed after) the full year on the new one. Q4 must come out on the new basis.
    q3, k = "0003-25-000003", "0003-26-000001"
    facts = {"cik": 3, "facts": {
        "us-gaap": {
            "EarningsPerShareDiluted": {"units": {"USD/shares": [
                _fact("2025-01-01", "2025-09-30", 12.0, q3, 2025, "Q3", filed="2025-08-01"),
                _fact("2025-01-01", "2025-12-31", 4.0, k, 2025, "FY", "10-K", filed="2026-02-01"),
            ]}},
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
            _fact(None, "2025-07-25", 100.0, q3, 2025, "Q3", filed="2025-08-01"),
            _fact(None, "2026-01-25", 400.0, k, 2025, "FY", "10-K", filed="2026-02-01"),
        ]}}},
    }}
    _, rows = ingest.parse_company({"cik": "3"}, facts, ingest.load_tag_map(), "three",
                                   splits=[(date(2025, 8, 31), 4.0)])
    eps = rows[rows["tag_renamed"] == "EPS (Diluted)"].set_index(["fq", "qtrs"])["value"]
    assert eps[("Q3", "3")] == 3.0                     # 12 / 4
    assert eps[("Q4", "0")] == 1.0                     # 4 - 3, not 4 - 12
    shares = rows[rows["tag_renamed"] == "Shares Outstanding"].set_index("fq")["value"]
    assert set(shares) == {400.0}                    # 100 x 4 before the split; 400 after


def test_value_missing_from_its_filing_comes_from_a_later_comparative():
    # FY2016's 10-K has no full-year EPS (tagged per co-registrant only); FY2017's 10-K repeats it.
    k16, k17 = "0004-17-000001", "0004-18-000001"
    facts = {"cik": 4, "facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [
            _fact("2016-01-01", "2016-12-31", 50.0, k16, 2016, "FY", "10-K", filed="2017-02-20"),
            _fact("2016-01-01", "2016-12-31", 51.0, k17, 2017, "FY", "10-K", filed="2018-02-20"),  # own value wins
            _fact("2017-01-01", "2017-12-31", 60.0, k17, 2017, "FY", "10-K", filed="2018-02-20"),
        ]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [
            _fact("2016-01-01", "2016-12-31", 6.25, k17, 2017, "FY", "10-K", filed="2018-02-20"),
            _fact("2017-01-01", "2017-12-31", 11.38, k17, 2017, "FY", "10-K", filed="2018-02-20"),
        ]}},
    }}}
    _, rows = ingest.parse_company({"cik": "4"}, facts, ingest.load_tag_map(), "four")
    annual = rows[(rows["fq"] == "FY") & (rows["qtrs"] == "4") & (rows["stmt"] == "IS")].set_index(["fy", "tag_renamed"])["value"]
    assert annual[("2016", "EPS (Diluted)")] == 6.25
    assert annual[("2016", "Net Income")] == 50.0
    assert annual[("2017", "EPS (Diluted)")] == 11.38


def test_an_event_dated_after_the_period_end_does_not_move_it():
    # JNJ's FY2020 10-K (year to 2021-01-03) reports a dividend declared on 2021-01-04
    k = "0005-21-000001"
    facts = {"cik": 5, "facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [_fact("2019-12-30", "2021-01-03", 14.0, k, 2020, "FY", "10-K", "2021-02-22")]}},
        "StockholdersEquity": {"units": {"USD": [_fact(None, "2021-01-03", 63.0, k, 2020, "FY", "10-K", "2021-02-22")]}},
        "PaymentsForRepurchaseOfCommonStock": {"units": {"USD": [                 # CAT's January buyback
            _fact("2021-01-04", "2021-01-31", 1.7, k, 2020, "FY", "10-K", "2021-02-22")]}},
        "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": [
            _fact("2019-12-30", "2021-01-03", 3.98, k, 2020, "FY", "10-K", "2021-02-22"),
            _fact(None, "2021-01-04", 1.01, k, 2020, "FY", "10-K", "2021-02-22"),
            _fact("2021-01-04", "2021-01-31", 1.01, k, 2020, "FY", "10-K", "2021-02-22"),
            _fact("2021-01-04", "2021-04-04", 1.01, k, 2020, "FY", "10-K", "2021-02-22")]}},     # SPG files the next quarter's so
    }}}
    _, rows = ingest.parse_company({"cik": "5"}, facts, ingest.load_tag_map(), "five")
    annual = rows[(rows["fq"] == "FY") & (rows["fy"] == "2020")]
    assert set(annual["data_date"]) == {"20210103"}
    assert {(name, value) for name, value in zip(annual["tag_renamed"], annual["value"])} == {
        ("Net Income", 14.0), ("Total Stockholders' Equity", 63.0), ("Dividends Per Share", 3.98)}


def test_a_year_split_by_a_restart_is_dated_on_its_own_end():
    # IHRT's 2019Q3 10-Q: accounts restarted on 2019-05-02, only the comparative covers nine months
    q = "0006-19-000001"
    facts = {"cik": 6, "facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [
            _fact("2018-01-01", "2018-09-30", -416.8, q, 2019, "Q3", filed="2019-11-07"),
            _fact("2019-07-01", "2019-09-30", 12.0, q, 2019, "Q3", filed="2019-11-07")]}},
        "Assets": {"units": {"USD": [_fact(None, "2019-09-30", 900.0, q, 2019, "Q3", filed="2019-11-07")]}},
    }}}
    entries, _ = ingest._current_period_entries(facts, ingest.load_tag_map())
    assert set(entries["end"]) == {"2019-09-30"} and set(entries["val"]) == {12.0, 900.0}


def test_share_classes_come_from_cover_pages_and_eps_is_restated_for_the_tickers_class():
    # Berkshire-like: two classes, class A worth 1,500 B; EPS filed per class A share.
    q3, k = "0006-26-000003", "0006-26-000004"
    facts = {"cik": 6, "facts": {
        "us-gaap": {
            "NetIncomeLoss": {"units": {"USD": [
                _fact("2026-01-01", "2026-09-30", 30e9, q3, 2026, "Q3", filed="2026-11-01"),
                _fact("2026-01-01", "2026-12-31", 40e9, k, 2026, "FY", "10-K", filed="2027-02-01"),
            ]}},
            "EarningsPerShareBasic": {"units": {"USD/shares": [
                _fact("2026-01-01", "2026-09-30", 20_000.0, q3, 2026, "Q3", filed="2026-11-01"),
            ]}},
        },
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
            _fact(None, "2026-10-20", 1.0, q3, 2026, "Q3", filed="2026-11-01"),            # stale partial value: unused
        ]}}},
    }}
    pages = {
        k: '<table><tr><th>Cover - shares</th></tr>'
           '<tr class="rh"><td>Common Class A [Member]</td></tr>'
           '<tr><td><a onclick="defref_dei_EntityCommonStockSharesOutstanding">Shares</a></td><td class="nump">400,000</td></tr>'
           '<tr><td><a onclick="defref_dei_TradingSymbol">Trading Symbol</a></td><td class="text">BRK.A</td></tr>'
           '<tr class="rh"><td>Common Class B [Member]</td></tr>'
           '<tr><td><a onclick="defref_dei_EntityCommonStockSharesOutstanding">Shares</a></td><td class="nump">1,400,000,000</td></tr>'
           '<tr><td><a onclick="defref_dei_TradingSymbol">Trading Symbol</a></td><td class="text">BRK.B</td></tr></table>',
        q3: '<table><tr><th>Cover - shares</th></tr>'
            '<tr><td><a onclick="defref_dei_EntityCommonStockSharesOutstanding">Shares</a></td>'
            '<td class="nump">400,000</td><td class="nump">1,400,000,000</td></tr></table>',  # unnamed classes
    }
    prices = {"brk.b": 500.0, "BRK.A": 750_000.0}
    _, rows = ingest.parse_company({"cik": "6"}, facts, ingest.load_tag_map(), "brk.b",
                                   filing_file=lambda a, name: pages.get(a) if name == "R1.htm" else None,
                                   class_price=prices.__getitem__)
    shares = rows[rows["tag_renamed"] == "Shares Outstanding"].set_index("fq")["value"]
    assert shares.to_dict() == {"FY": 2e9, "Q4": 2e9}                     # 400,000 x 1,500 + 1.4 billion; Q3 unnamed: none
    eps = rows[rows["tag_renamed"].isin(["EPS (Diluted)", "EPS (Basic)"])].set_index(["fq", "qtrs"])["value"]
    assert eps.to_dict() == {("FY", "4"): 20.0, ("Q4", "4"): 20.0}        # 40 billion / 2 billion; filed per-A EPS dropped


def test_single_class_company_keeps_companyfacts_counts():
    accn = "0007-26-000001"
    facts = {"cik": 7, "facts": {
        "us-gaap": {"CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [_fact(None, "2026-09-30", 5.0, accn, 2026, "Q3")]}}},
        "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [_fact(None, "2026-10-20", 9.0, accn, 2026, "Q3")]}}},
    }}
    page = ('<table><tr><th>Cover</th></tr><tr><td><a onclick="defref_dei_EntityCommonStockSharesOutstanding">S</a></td>'
            '<td class="nump">9</td></tr></table>')
    _, rows = ingest.parse_company({"cik": "7"}, facts, ingest.load_tag_map(), "one",
                                   filing_file=lambda a, name: page if name == "R1.htm" else None)
    assert rows.loc[rows["tag_renamed"] == "Shares Outstanding", "value"].tolist() == [9.0]


BRK_BALANCE_SHEET = (   # Berkshire's 2026 10-Q: notes payable stated only per segment, in millions
    '<table class="report"><tr><th class="tl"><strong>Consolidated Balance Sheets - USD ($)<br> $ in Millions</strong></th>'
    '<th class="th"><div>Sep. 30, 2026</div></th><th class="th"><div>Dec. 31, 2025</div></th></tr>'
    '<tr class="rh"><td class="pl"><a onclick="defref_srt_ProductOrServiceAxis=brka_InsuranceAndOtherMember">Insurance and Other [Member]</a></td>'
    '<td class="th"></td><td class="text"></td><td class="text"></td></tr>'
    '<tr class="re"><td class="pl"><a onclick="defref_us-gaap_DebtAndCapitalLeaseObligations">Notes payable and other borrowings</a></td>'
    '<td class="th"><sup></sup></td><td class="nump">45,767</td><td class="nump">45,763</td></tr>'
    '<tr class="rh"><td class="pl"><a onclick="defref_srt_ProductOrServiceAxis=brka_RailroadUtilitiesAndEnergyMember">Railroad, Utilities and Energy [Member]</a></td>'
    '<td class="th"></td><td class="text"></td><td class="text"></td></tr>'
    '<tr class="re"><td class="pl"><a onclick="defref_us-gaap_DebtAndCapitalLeaseObligations">Notes payable and other borrowings</a></td>'
    '<td class="th"><sup></sup></td><td class="nump">85,016</td><td class="nump">83,318</td></tr></table>'
)
FILING_SUMMARY = ('<FilingSummary><MyReports>'
                  '<Report><HtmlFileName>R1.htm</HtmlFileName><ShortName>Cover</ShortName></Report>'
                  '<Report><HtmlFileName>R2.htm</HtmlFileName><ShortName>Consolidated Statements of Earnings</ShortName></Report>'
                  '<Report><HtmlFileName>R3.htm</HtmlFileName><ShortName>Consolidated Balance Sheets</ShortName></Report>'
                  '<Report><HtmlFileName>R4.htm</HtmlFileName><ShortName>Consolidated Balance Sheets (Parenthetical)</ShortName></Report>'
                  '</MyReports></FilingSummary>')


def test_debt_stated_only_per_segment_is_summed_from_the_rendered_balance_sheet():
    accn = "0006-26-000003"
    facts = {"cik": 6, "facts": {"us-gaap": {"CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [
        _fact(None, "2026-09-30", 5.0, accn, 2026, "Q3")]}}}}}
    files = {"FilingSummary.xml": FILING_SUMMARY, "R3.htm": BRK_BALANCE_SHEET,           # balance sheet not at R2
             "R2.htm": BRK_BALANCE_SHEET.replace("Consolidated Balance Sheets", "Consolidated Statements of Earnings")}
    asked = []
    def filing_file(a, name):
        asked.append(name)
        return files.get(name)
    _, rows = ingest.parse_company({"cik": "6"}, facts, ingest.load_tag_map(), "brk.b", filing_file=filing_file)
    debt = rows[rows["tag_renamed"] == "Debt And Capital Lease Obligations"]
    assert debt["value"].tolist() == [130_783e6] and debt["qtrs"].tolist() == ["0"]   # 45,767 + 85,016 million
    assert asked[:3] == ["R2.htm", "FilingSummary.xml", "R3.htm"]
    files["R2.htm"] = BRK_BALANCE_SHEET                                                   # the usual place: one request
    asked.clear()
    ingest.parse_company({"cik": "6"}, facts, ingest.load_tag_map(), "brk.b", filing_file=filing_file)
    assert asked[:2] == ["R2.htm", "R4.htm"]                    # then the income statement: this company states no sales


def _income_statement_row(tag: str, *values: str) -> str:
    cells = "".join(f'<td class="nump">{value}<span></span></td>' for value in values)
    return f'<tr class="re"><td class="pl"><a onclick="Show.showAR( this, \'defref_{tag}\', window );">x</a></td>{cells}</tr>'


def _member_row(member: str) -> str:
    return ('<tr class="rh"><td class="pl"><a onclick="Show.showAR( this, '
            f'\'defref_srt_ProductOrServiceAxis={member}\', window );">{member}</a></td><td class="text"></td></tr>')


_REVENUE = "us-gaap_RevenueFromContractWithCustomerExcludingAssessedTax"
MTH_INCOME_STATEMENT = (    # Meritage's 10-Q of October 2026: sales only per product, homebuilding being homes + land
    '<table class="report"><tr><th class="tl" colspan="1" rowspan="2"><strong>UNAUDITED CONSOLIDATED INCOME STATEMENTS - USD ($)'
    '<br> shares in Thousands, $ in Thousands</strong></th><th class="th" colspan="2">3 Months Ended</th>'
    '<th class="th" colspan="2">9 Months Ended</th></tr>'
    '<tr><th class="th">Sep. 30, 2026</th><th class="th">Sep. 30, 2025</th>'
    '<th class="th">Sep. 30, 2026</th><th class="th">Sep. 30, 2025</th></tr>'
    + _income_statement_row("us-gaap_SellingAndMarketingExpense", "$ (82,441)", "$ (99,722)", "$ (253,718)", "$ (303,272)")
    + _member_row("us-gaap_RealEstateMember")
    + _income_statement_row(_REVENUE, "$ 1,168,433", "$ 1,415,403", "$ 3,686,247", "$ 4,396,914")
    + _member_row("us-gaap_HomeBuildingMember") + _income_statement_row(_REVENUE, "1,162,352", "1,399,335", "3,658,085", "4,357,148")
    + _member_row("us-gaap_LandMember") + _income_statement_row(_REVENUE, "6,081", "16,068", "28,162", "39,766")
    + _member_row("us-gaap_FinancialServiceMember") + _income_statement_row(_REVENUE, "7,497", "8,460", "21,566", "24,967")
    + '</table>')


def _sales_stated_per_product(page: str, sic: str = "1531") -> list[tuple[str, float]]:
    facts = {"cik": 8, "facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
        _fact("2026-07-01", "2026-09-30", 67.8e6, "0008-26-000001", 2026, "Q3"),
        _fact("2026-01-01", "2026-09-30", 213.7e6, "0008-26-000001", 2026, "Q3")]}}}}}
    _, rows = ingest.parse_company({"cik": "8", "sic": sic}, facts, ingest.load_tag_map(), "mth",
                                   filing_file=lambda accn, name: page if name == "R4.htm" else None)
    sales = rows[rows["tag_renamed"] == "Revenue From Contract With Customer Excluding Assessed Tax"]
    return sorted(zip(sales["qtrs"], sales["value"]))


def test_sales_stated_only_per_product_are_summed_from_the_rendered_income_statement():
    assert _sales_stated_per_product(MTH_INCOME_STATEMENT) == [("0", 1_175_930e3), ("3", 3_707_813e3)]


def test_fourth_quarter_sales_come_from_the_split_year_less_the_split_nine_months():
    nine_months = MTH_INCOME_STATEMENT
    year = (nine_months.replace("9 Months Ended", "12 Months Ended").replace("Sep. 30, ", "Dec. 31, ")
            .replace("3,658,085", "4,658,085").replace("3,686,247", "4,686,247"))           # homes sold: 1bn more
    facts = {"cik": 8, "facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
        _fact("2026-01-01", "2026-09-30", 213.7e6, "0008-26-000001", 2026, "Q3"),
        _fact("2026-01-01", "2026-12-31", 300e6, "0008-27-000001", 2026, "FY", form="10-K", filed="2027-02-10")]}}}}}
    pages = {("0008-26-000001", "R4.htm"): nine_months, ("0008-27-000001", "R4.htm"): year}
    _, rows = ingest.parse_company({"cik": "8", "sic": "1531"}, facts, ingest.load_tag_map(), "mth",
                                   filing_file=lambda accn, name: pages.get((accn, name)))
    sales = rows[rows["tag_renamed"] == "Revenue From Contract With Customer Excluding Assessed Tax"]
    by_period = {(fq, qtrs): value for fq, qtrs, value in zip(sales["fq"], sales["qtrs"], sales["value"])}
    assert by_period[("FY", "4")] == 4_707_813e3 and by_period[("Q4", "0")] == 1_000_000e3


def test_split_sales_are_not_taken_for_the_total_when_they_may_be_a_part():
    total = MTH_INCOME_STATEMENT.replace("us-gaap_SellingAndMarketingExpense", "duk_OperatingRevenue")
    assert _sales_stated_per_product(total) == []                           # a total under a tag we do not load
    assert _sales_stated_per_product(MTH_INCOME_STATEMENT, sic="6021") == []    # a bank's fees


INCLUDING_TAX = "RevenueFromContractWithCustomerIncludingAssessedTax"


def _sales(facts: dict, sic: str = "3571", filing_file=None) -> dict[tuple[str, str, str], float]:
    """(fiscal quarter, duration, line) -> value of a company's sales lines."""
    _, rows = ingest.parse_company({"cik": "9", "sic": sic}, {"cik": 9, "facts": {"us-gaap": {
        tag: {"units": {"USD": values}} for tag, values in facts.items()}}}, ingest.load_tag_map(), "abc", filing_file=filing_file)
    rows = rows[rows["tag_renamed"].isin(figures.SALES)]
    return {(r.fq, r.qtrs, r.tag_renamed): r.value for r in rows.itertuples()}


def _quarter(value: float) -> list[dict]:
    return [_fact("2026-01-01", "2026-03-31", value, "0009-26-000001", 2026, "Q1")]


def test_a_banks_sales_are_net_interest_income_plus_noninterest_income():
    bank = {"Deposits": [], INCLUDING_TAX: _quarter(3e6), "RevenueFromContractWithCustomerExcludingAssessedTax": _quarter(3e6),
            "Revenues": _quarter(3e6), "InterestIncomeExpenseNet": _quarter(7e6), "NoninterestIncome": _quarter(4e6)}
    net = "Revenues Net Of Interest Expense"
    assert _sales(bank, "6022") == {("Q1", "0", net): 11e6}      # not its service fees
    assert _sales({**bank, "Revenues": _quarter(11.1e6)}, "6022") == {("Q1", "0", net): 11.1e6}
    fees = {INCLUDING_TAX: _quarter(3e6)}
    exchange = "Revenue From Contract With Customer Including Assessed Tax"
    assert _sales(fees, "6200")["Q1", "0", exchange] == 3e6                              # takes no deposits (Cboe)
    assert _sales({**fees, "Deposits": []}, "5651")["Q1", "0", exchange] == 3e6          # a store's customer deposits
    assert _sales({**fees, "Deposits": []}, "6282")["Q1", "0", exchange] == 3e6          # Franklin Resources once had some


def test_a_banks_total_counts_as_stated_unless_it_is_before_interest_expense():
    bank = {"Deposits": [], "InterestIncomeExpenseNet": _quarter(7e6), "NoninterestIncome": _quarter(4e6),
            "InterestAndDividendIncomeOperating": _quarter(10e6)}
    net = "Revenues Net Of Interest Expense"
    assert _sales({**bank, "Revenues": _quarter(10.8e6)}, "6022") == {("Q1", "0", net): 10.8e6}  # State Street
    assert _sales({**bank, "Revenues": _quarter(14e6)}, "6022") == {("Q1", "0", net): 11e6}      # Park National: before it
    assert _sales({**bank, "Revenues": _quarter(17e6)}, "6022") == {("Q1", "0", net): 17e6}      # other income too
    after_loan_losses = {**bank, "RevenuesNetOfInterestExpense": _quarter(3e6)}                 # First Horizon 2020
    assert _sales(after_loan_losses, "6022") == {("Q1", "0", net): 11e6}
    unread = lambda accn, name: _statement(INCLUDING_TAX) if name == "R4.htm" else None
    assert _sales(bank, "6022", unread) == {("Q1", "0", net): 11e6}                      # our sum is on no statement


def test_revenue_net_of_interest_expense_counts_only_when_interest_was_taken_out():
    def used(revenues: float, net: float, interest: float) -> float:
        sales = _sales({"Revenues": _quarter(revenues), "RevenuesNetOfInterestExpense": _quarter(net),
                        "InterestExpenseOperating": _quarter(interest)}, "6211")
        return next(sales["Q1", "0", name] for name in figures.SALES if ("Q1", "0", name) in sales)
    assert used(17_539e6, 15_791e6, 1_748e6) == 15_791e6    # Raymond James
    assert used(2_180e6, 633e6, 363e6) == 2_180e6           # Atlanticus: after loan losses too
    assert used(573e6, 10e6, 3.5e6) == 573e6                # Purple Innovation: an amount in a note
    assert _sales({"RevenuesNetOfInterestExpense": _quarter(5e6)}, "6211") == {("Q1", "0", "Revenues Net Of Interest Expense"): 5e6}


def test_a_broker_stays_on_the_net_basis_in_periods_without_its_interest():
    # and the interest of the other is from a later filing (Interactive Brokers)
    earlier = lambda value: _fact("2025-01-01", "2025-03-31", value, "0009-25-000001", 2025, "Q1", filed="2025-04-30")
    _, rows = ingest.parse_company({"cik": "9", "sic": "6211"}, {"cik": 9, "facts": {"us-gaap": {
        tag: {"units": {"USD": values}} for tag, values in {
            "Revenues": [earlier(8e6), *_quarter(10e6)], "RevenuesNetOfInterestExpense": [earlier(7e6), *_quarter(9e6)],
            "InterestExpense": [{**_quarter(1e6)[0], "accn": "0009-27-000001"}]}.items()}}}, ingest.load_tag_map(), "abc")
    net = rows[rows["tag_renamed"] == "Revenues Net Of Interest Expense"]
    assert set(net["value"]) == {7e6, 9e6}


def test_equal_revenues_and_no_interest_do_not_make_a_broker():
    quarter = lambda first, second: [_fact("2025-01-01", "2025-03-31", first, "0009-25-000001", 2025, "Q1", filed="2025-04-30"),
                                     *_quarter(second)]
    _, rows = ingest.parse_company({"cik": "9", "sic": "3674"}, {"cik": 9, "facts": {"us-gaap": {
        tag: {"units": {"USD": values}} for tag, values in {
            "Revenues": quarter(5e6, 145e6), "RevenuesNetOfInterestExpense": quarter(5e6, 0.6e6),
            "InterestExpense": quarter(0.0, 3e6)}.items()}}}, ingest.load_tag_map(), "abc")
    assert "Revenues Net Of Interest Expense" not in set(rows["tag_renamed"])


def test_a_years_sales_dated_as_its_last_quarter_are_the_years():
    # L3Harris's 10-K for 2025
    def filed(fourth: float) -> dict:
        return _sales({INCLUDING_TAX: [_fact("2025-01-04", "2025-10-03", 16.2e9, "0009-25-000003", 2025, "Q3", filed="2025-10-30"),
                                       _fact("2025-10-04", "2026-01-02", fourth, "0009-26-000001", 2025, "FY", "10-K", "2026-02-12")]})
    name = "Revenue From Contract With Customer Including Assessed Tax"
    year = filed(21.9e9)
    assert year["FY", "4", name] == 21.9e9 and year["Q4", "0", name] == pytest.approx(5.7e9)
    assert ("FY", "4", name) not in filed(5.7e9)                                         # a quarter, as it says


def test_a_fourth_quarters_income_above_the_nine_months_before_is_not_the_years():
    # Edison's 10-K for 2020
    _, rows = ingest.parse_company({"cik": "9", "sic": "4911"}, {"cik": 9, "facts": {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
        _fact("2020-01-01", "2020-09-30", 213e6, "0009-20-000003", 2020, "Q3", filed="2020-10-27"),
        _fact("2020-10-01", "2020-12-31", 526e6, "0009-21-000001", 2020, "FY", "10-K", "2021-02-25")]}}}}},
        ingest.load_tag_map(), "eix")
    assert 526e6 not in set(rows.loc[rows["qtrs"] == "4", "value"])


def _statement(*tags: str) -> str:
    lines = "".join(f'<tr><td class="pl"><a onclick="defref_us-gaap_{tag}">Net sales</a></td><td class="nump">$ 780</td></tr>' for tag in tags)
    return ('<table><tr><th class="tl">CONSOLIDATED STATEMENTS OF INCOME - USD ($)</th><th class="th">Mar. 31, 2026</th></tr>'
            f'{lines}</table>')


def test_of_several_sales_tags_the_one_on_the_income_statement_counts():
    page = _statement(INCLUDING_TAX)
    facts = {"Revenues": _quarter(52.0), INCLUDING_TAX: _quarter(780.0)}                 # EnerSys: a product line in a note
    asked = []
    def filing_file(accn, name):
        asked.append(name)
        return page if name == "R4.htm" else None
    name = "Revenue From Contract With Customer Including Assessed Tax"
    assert {line for *_, line in _sales(facts, filing_file=filing_file)} == {name}
    assert {line for *_, line in _sales(facts, filing_file=lambda accn, name: None)} == {"Total Revenue", name}   # not readable
    assert {line for *_, line in _sales({**facts, "Revenues": _quarter(0.0)})} == {name}     # nothing to read for that
    asked.clear()
    _sales({"Revenues": _quarter(780.0), INCLUDING_TAX: _quarter(780.0)}, filing_file=filing_file)
    assert "R4.htm" not in asked                                                         # they agree: nothing to settle
    def unavailable(accn, name):
        if name == "R4.htm":
            raise ConnectionError("502")
    assert {line for *_, line in _sales(facts, filing_file=unavailable)} == {"Total Revenue", name}      # still loads


def test_the_total_of_the_sales_on_the_statement_counts_too():
    # Charles River, third quarter of 2014
    facts = {"Revenues": _quarter(328.0), "SalesRevenueGoodsNet": _quarter(148.0), "SalesRevenueServicesNet": _quarter(180.0)}
    page = _statement("SalesRevenueGoodsNet", "SalesRevenueServicesNet")
    assert _sales(facts, filing_file=lambda accn, name: page if name == "R4.htm" else None)["Q1", "0", "Total Revenue"] == 328.0


def test_sales_filled_in_later_do_not_replace_the_filings_own_when_they_are_a_part():
    def filled(value: float, *next_year: dict) -> float | None:
        """The total for early 2025 when it is first given a year on, as a comparative, in a filing with `next_year` too."""
        facts = {"Revenues": [_fact("2025-01-01", "2025-03-31", value, "0009-26-000001", 2026, "Q1", filed="2026-04-30"), *next_year],
                 INCLUDING_TAX: [_fact("2025-01-01", "2025-03-31", 780.0, "0009-25-000001", 2025, "Q1", filed="2025-04-30"),
                                 _fact("2026-01-01", "2026-03-31", 800.0, "0009-26-000001", 2026, "Q1", filed="2026-04-30")]}
        def filing_file(accn, name):
            return page if name == "R4.htm" else None
        _, rows = ingest.parse_company({"cik": "9", "sic": "3571"}, {"cik": 9, "facts": {"us-gaap": {
            tag: {"units": {"USD": values}} for tag, values in facts.items()}}}, ingest.load_tag_map(), "abc", filing_file=filing_file)
        found = rows[(rows["tag_renamed"] == "Total Revenue") & (rows["fy"] == "2025") & (rows["fq"] == "Q1") & (rows["qtrs"] == "0")]
        return None if found.empty else found["value"].iloc[0]
    its_own = _fact("2026-01-01", "2026-03-31", 600.0, "0009-26-000001", 2026, "Q1", filed="2026-04-30")
    page = _statement(INCLUDING_TAX)
    assert filled(52.0) is None                                             # only as a comparative, in a note
    assert filled(52.0, its_own) is None                                    # Procter & Gamble: not on its income statement
    assert filled(790.0) == 790.0
    page = _statement("Revenues", INCLUDING_TAX)
    assert filled(590.0, its_own) == 590.0                                  # Brown-Forman: net of excise tax, beside the gross


def test_fees_filled_in_later_do_not_replace_the_rents():
    # UDR's 2017, as its filings for 2018 give it: fees under the contract tag, on the same statement as its total
    fees = "RevenueFromContractWithCustomerExcludingAssessedTax"
    def early(year: int, value: float, filed: int) -> dict:
        return _fact(f"{year}-01-01", f"{year}-03-31", value, f"0009-{filed - 2000}-000001", filed, "Q1", filed=f"{filed}-04-30")
    sales = _sales({"RealEstateRevenueNet": [early(2017, 240.0, 2017)], "Revenues": [early(2018, 250.0, 2018)],
                    fees: [early(2017, 3.0, 2018), early(2018, 3.5, 2018)]},
                   filing_file=lambda accn, name: _statement("Revenues", fees) if name == "R4.htm" else None)
    assert 3.0 not in {value for (_, qtrs, _), value in sales.items() if qtrs == "0"} and 240.0 in sales.values()


def test_statements_between_two_that_differ_are_read_until_each_change_is_found():
    # Ten yearly first quarters; the income statement moves from "Revenues" to the other tag in 2020.
    quarters = {year: f"0009-{year - 2000}-000001" for year in range(2014, 2024)}
    def values(amount: float) -> list[dict]:
        return [_fact(f"{y}-01-01", f"{y}-03-31", amount, accn, y, "Q1", filed=f"{y}-04-30") for y, accn in quarters.items()]
    before = [_fact(f"{y - 1}-01-01", f"{y - 1}-03-31", 40.0, accn, y, "Q1", filed=f"{y}-04-30") for y, accn in quarters.items()]
    facts = {"Revenues": values(52.0) + before, INCLUDING_TAX: values(780.0)}
    read = []
    def filing_file(accn, name):
        if name != "R4.htm":
            return None
        read.append(accn)
        return _statement("Revenues" if accn < quarters[2020] else INCLUDING_TAX)
    _, rows = ingest.parse_company({"cik": "9", "sic": "3571"}, {"cik": 9, "facts": {"us-gaap": {
        tag: {"units": {"USD": v}} for tag, v in facts.items()}}}, ingest.load_tag_map(), "abc", filing_file=filing_file)
    total = rows[rows["tag_renamed"] == "Total Revenue"]
    assert set(total.loc[total["qtrs"] == "0", "fy"]) == {str(y) for y in range(2014, 2020)}
    assert set(total.loc[total["qtrs"] == "1", "fy"]) == {str(y) for y in range(2014, 2020)}     # the year-earlier rows too
    assert len(read) < len(quarters)


def test_a_filing_whose_largest_sales_would_be_left_out_is_read():
    # Occidental: only its second quarter of 2019 gives the total on the statement, beside the contract revenue
    quarters = {year: f"0009-{year - 2000}-000001" for year in range(2016, 2021)}
    facts = {tag: [_fact(f"{y}-01-01", f"{y}-03-31", 900.0 if tag == "Revenues" and y == 2017 else amount, accn, y, "Q1",
                         filed=f"{y}-04-30") for y, accn in quarters.items()]
             for tag, amount in (("Revenues", 52.0), (INCLUDING_TAX, 780.0))}
    def filing_file(accn, name):
        tags = ("Revenues", INCLUDING_TAX) if accn == quarters[2017] else (INCLUDING_TAX,)
        return _statement(*tags) if name == "R4.htm" else None
    _, rows = ingest.parse_company({"cik": "9", "sic": "3571"}, {"cik": 9, "facts": {"us-gaap": {
        tag: {"units": {"USD": v}} for tag, v in facts.items()}}}, ingest.load_tag_map(), "abc", filing_file=filing_file)
    total = rows[(rows["tag_renamed"] == "Total Revenue") & (rows["qtrs"] == "0")]
    assert list(zip(total["fy"], total["value"])) == [("2017", 900.0)]


def test_filing_with_a_debt_line_reads_no_balance_sheet_page():
    accn = "0007-26-000001"
    facts = {"cik": 7, "facts": {"us-gaap": {"LongTermDebtNoncurrent": {"units": {"USD": [
        _fact(None, "2026-09-30", 5.0, accn, 2026, "Q3")]}}}}}
    asked = []
    ingest.parse_company({"cik": "7"}, facts, ingest.load_tag_map(), "one",
                         filing_file=lambda a, name: asked.append(name))
    assert "R2.htm" not in asked


def test_amounts_in_other_currencies_are_not_loaded():
    accn = "0006-26-000003"
    facts = {"cik": 6, "facts": {"us-gaap": {"DebtAndCapitalLeaseObligations": {"units": {
        "EUR": [_fact(None, "2026-09-30", 6.85e9, accn, 2026, "Q3")],
        "USD": [_fact(None, "2026-09-30", 9e9, accn, 2026, "Q3")]}}}}}
    _, rows = ingest.parse_company({"cik": "6"}, facts, ingest.load_tag_map(), "brk.b")
    assert rows.loc[rows["tag_renamed"] == "Debt And Capital Lease Obligations", "value"].tolist() == [9e9]


def test_a_mislabeled_fiscal_year_replaces_no_other_report_and_q4_comes_from_its_own_year():
    # Salesforce's diluted EPS: the 10-K for the year to January 2026 states fiscal 2025, as the one before it.
    periods = [
        ("2024-02-01", "2024-10-31", 4.60, 2025, "Q3", "10-Q", "2024-12-04"),
        ("2024-02-01", "2025-01-31", 6.36, 2025, "FY", "10-K", "2025-03-05"),
        ("2025-02-01", "2025-10-31", 5.73, 2026, "Q3", "10-Q", "2025-12-04"),
        ("2025-02-01", "2026-01-31", 7.80, 2025, "FY", "10-K", "2026-03-02"),
        ("2026-02-01", "2026-04-30", 2.42, 2027, "Q1", "10-Q", "2026-05-28"),
    ]
    facts = {"facts": {"us-gaap": {"EarningsPerShareDiluted": {"label": "EPS", "units": {"USD/shares": [
        _fact(start, end, val, f"0003-26-{i:06d}", fy, fp, form, filed)
        for i, (start, end, val, fy, fp, form, filed) in enumerate(periods)]}}}}}
    _, rows = ingest.parse_company({"cik": "3", "name": "CRM"}, facts, ingest.load_tag_map(), "crm")
    years = rows[rows["fq"] == "FY"].set_index("fy")["value"]
    assert years.to_dict() == {"2025": 6.36, "2026": 7.80}
    q4 = rows[(rows["fq"] == "Q4") & (rows["qtrs"] == "0")].set_index("fy")["value"]
    assert q4.round(2).to_dict() == {"2025": 1.76, "2026": 2.07}


def _filings(*filings):
    """(fiscal year, fiscal period, period end) of each filing, numbered from 0."""
    return pd.DataFrame([{"accn": str(i), "fy": fy, "fp": fp, "period_end": end}
                         for i, (fy, fp, end) in enumerate(filings)])


def test_fiscal_years_follow_the_numbering_of_the_latest_filings():
    old = [(str(year - 1), "FY", f"{year}-01-31") for year in range(2005, 2015)]
    new = [(str(year), "FY", f"{year}-01-31") for year in range(2015, 2023)]
    years = ingest._fiscal_years(_filings(*old, *new))
    assert list(years.values()) == [str(year) for year in range(2005, 2023)]


def test_fiscal_years_stay_as_filed_on_a_52_53_week_calendar_and_after_a_changed_year_end():
    weeks = _filings(("2019", "FY", "2019-12-29"), ("2020", "Q1", "2020-03-29"), ("2020", "Q2", "2020-06-28"),
                     ("2020", "Q3", "2020-09-27"), ("2020", "FY", "2021-01-03"), ("2021", "Q1", "2021-04-04"))
    changed = _filings(("2018", "FY", "2018-06-30"), ("2019", "FY", "2019-06-30"),
                       ("2020", "FY", "2020-12-31"), ("2021", "FY", "2021-12-31"))
    for filings in (weeks, changed):
        assert list(ingest._fiscal_years(filings).values()) == list(filings["fy"])
