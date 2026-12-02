from datetime import date

import pandas as pd

from draupnir.services import ingest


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
                _fact("2024-01-01", "2024-06-30", 99.0, q2, 2025, "Q2"),                 # comparative: dropped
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
