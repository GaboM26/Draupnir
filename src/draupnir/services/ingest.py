"""SEC companyfacts JSON -> normalized company and financial rows. Pure: no network, no database.

  parse_company   one company's submissions + companyfacts JSON -> company row and statement rows
  to_quarterly    single-quarter values from cumulative ones

companyfacts holds every value a company tagged in its 10-K/10-Q filings, consolidated figures only
(segment and co-registrant values are not in it; debt and sales stated only per segment are read from the
filing's rendered statements, `_segment_sums`). Each value carries the filing it came from (`accn`)
and that filing's fiscal year and period (`fy`, `fp`). For every filing we keep the values for the
period the filing covers, mirroring how a single filing's statements read, then derive
single-quarter values across filings. Choice: a value a filing does not report for its own period
(e.g. tagged only per co-registrant, which companyfacts leaves out) is taken from the earliest later
filing that reports the same period as a comparative; other comparatives are dropped. A filing whose
fiscal year is a whole year off the company's own numbering is relabeled (`_fiscal_years`).

Per-share figures and share counts are restated to today's share basis: each filing's values are
adjusted for every stock split after the filing date (a filing already reflects splits before it,
ASC 260). This happens before quarterly derivation, so Q4 = year - nine months stays consistent
across a split, and the figures match split-adjusted market prices.

Statements are built from data/tag_map.csv: only mapped tags are loaded, each on its mapped
statement, in map order. Text columns such as `qtrs` use string semantics ("0" = single quarter /
instant).
"""

import logging
import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from statistics import median_low
from typing import TypeVar

import pandas as pd

from draupnir.models.financial import FINANCIAL_COLUMNS
from draupnir.services import figures, industry, rendered_reports, share_classes
from draupnir.utils.helpers import data_file

log = logging.getLogger(__name__)

FORMS = ("10-K", "10-Q")
FILE_WORKERS = 8        # filing files fetched at once (cover pages, statements)
T = TypeVar("T")
SHARES_TAG = "EntityCommonStockSharesOutstanding"   # dei cover-page fact
BALANCE_SHEET_SHARES_TAG = "CommonStockSharesOutstanding"   # us-gaap fallback, all classes together
CONTRACT_SALES_TAGS = ("RevenueFromContractWithCustomerExcludingAssessedTax",
                       "RevenueFromContractWithCustomerIncludingAssessedTax")
DEPOSITS_TAG = "Deposits"
BANK_SALES_TAG = "RevenuesNetOfInterestExpense"
BANK_SALES_PARTS = ("InterestIncomeExpenseNet", "NoninterestIncome")
GROSS_INTEREST_TAG = "InterestAndDividendIncomeOperating"
INTEREST_EXPENSE_PREFIX = "InterestExpense"     # how the tags of interest expense, whole or in part, begin
_SAME_SALES = 0.005             # relative: two tags this close state the same sales, rounded
_BANK_TOTAL_BELOW = 0.1         # relative: a bank's stated total may be this far below its two parts (State Street has a third)
_SAME_GROSS = 0.05              # relative: a total this close to a bank's income before interest expense is that
_SAME_INTEREST = 0.05           # relative: revenue is stated net of interest expense when it is this close to what was taken out
SHARES_TAG_SEC = "Entity Common Stock Shares Outstanding"
SHARES_NAME = "Shares Outstanding"
NON_ADDITIVE_IS_TAGS = (  # Q4 values of these are never derived by subtracting Q3
    "Weighted Average Number Of Shares Outstanding Basic",
    "Weighted Average Number Of Diluted Shares Outstanding",
)
# A unit in another currency ("EUR", "JPY/shares"): an amount from the notes (Berkshire's euro notes
# payable), never a statement total in dollars.
_FOREIGN_CURRENCY = re.compile(r"(?!USD)[A-Z]{3}(/|$)")
_CAMEL = re.compile(r"([a-z])([A-Z])")
_DAYS_PER_QUARTER = 91.3
_FP_ORDER = {"Q1": 1, "Q2": 2, "Q3": 3, "FY": 4}
_NUMBERING_FILINGS = 12         # latest filings (three years) that show how a company numbers its fiscal years now
_YEAR_EARLIER_DAYS = (350, 380) # a year before the period end, in 52/53-week calendars too
_WHOLE_YEAR_TOLERANCE = 0.1     # years: 52/53-week calendars and uneven quarters move a period end by days


def load_tag_map() -> pd.DataFrame:
    """Our SEC tag -> statement and display name map (data/tag_map.csv)."""
    with data_file("tag_map.csv").open(encoding="utf-8") as f:
        return pd.read_csv(f, dtype=str, keep_default_na=False)


# --- companyfacts --------------------------------------------------------------------------


def parse_company(submissions: dict, facts: dict, tag_map: pd.DataFrame, ticker: str,
                  splits: Sequence[tuple[date, float]] = (),
                  filing_file: Callable[[str, str], str | None] | None = None,
                  class_price: Callable[[str], float] | None = None) -> tuple[dict, pd.DataFrame]:
    """(company row, statement rows) for one company.

    `submissions` and `facts` are SEC's JSON for the company (data.sec.gov submissions and
    companyfacts); `splits` its stock splits as (date, ratio), e.g. (2020-08-31, 4.0). The company
    row's form/period/fy/fp describe the latest 10-K or 10-Q that has statement values.
    `filing_file` gives a file of a filing's folder (accession number, file name; None when SEC has
    none), `class_price` today's price of a ticker. With them, a company with several classes of
    common stock gets its share counts from each filing's cover page, in units of `ticker`'s class
    (services/share_classes.py), and debt and sales stated only per segment come from the rendered statements.
    """
    cik = int(submissions["cik"])
    sector = industry.classification(submissions).sector
    if sector == industry.FINANCIALS:
        facts = _with_bank_sales(facts)
    facts = _without_other_net_sales(facts)
    entries, year_earlier = (_without_zero_sales(found, tag_map) for found in _current_period_entries(facts, tag_map))
    if filing_file:
        entries, year_earlier = _without_side_sales(entries, year_earlier, tag_map, filing_file)
    entries = _without_smaller_fills(entries, tag_map)
    if filing_file:
        filled = [_segment_debt(entries, tag_map, filing_file)]
        if sector != industry.FINANCIALS:     # a bank's split fees are not its sales
            filled.append(_segment_sales(entries, tag_map, filing_file))
        entries = pd.concat([entries, *filled], ignore_index=True)
    shares = _shares(facts, entries)
    classes = _share_classes(entries, filing_file) if filing_file else None
    weights: dict[str, float] = {}
    if classes:
        weights = share_classes.class_weights(classes[_latest_accn(entries)], ticker, class_price) if class_price else {}
        shares = _class_shares(classes, weights)
    earlier_rows = _financial_rows(year_earlier, {}, cik)[list(FINANCIAL_COLUMNS)]
    rows = _financial_rows(entries, shares, cik)
    if classes:
        rows = _derive_eps(rows, shares, tag_map, replace_filed=bool(weights))
    rows = _restate_for_splits(rows, splits)
    financials = _quarterly(rows.drop(columns="_filed", errors="ignore"))
    if not earlier_rows.empty:
        financials = pd.concat([financials, earlier_rows], ignore_index=True)
    company = _company_row(submissions, ticker, entries)
    return company, financials


def _with_bank_sales(facts: dict) -> dict:
    """`facts` with a bank's revenue net of interest expense, all under one tag: as the filing states it, else net interest
    income + noninterest income. A bank is a financial company that takes deposits and splits off its noninterest income;
    others are returned as they are (Franklin Resources once held deposits). Its contract revenue is left out, being
    service fees only, and so is a stated total that is a part of that sum, or before interest expense."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    interest_tag, other_tag = BANK_SALES_PARTS
    if DEPOSITS_TAG not in gaap or other_tag not in gaap:
        return facts
    interest, gross_interest, other = (_usd_values(gaap, tag) for tag in (interest_tag, GROSS_INTEREST_TAG, other_tag))
    sums = {period: {**interest[period], "val": interest[period]["val"] + other[period]["val"]}
            for period in interest.keys() & other.keys()}
    def is_total(period: tuple, value: float) -> bool:
        if period not in sums:
            return True
        net = sums[period]["val"]
        if period in gross_interest:
            gross = gross_interest[period]["val"] + other[period]["val"]
            if abs(value - gross) <= min(_SAME_GROSS * abs(gross), abs(value - net)):
                return False
        return value >= net - _BANK_TOTAL_BELOW * abs(net)
    totals = dict(sums)
    for tag in ("Revenues", BANK_SALES_TAG):
        totals.update({period: v for period, v in _usd_values(gaap, tag).items() if is_total(period, v["val"])})
    gaap = {tag: fact for tag, fact in gaap.items() if tag not in (*CONTRACT_SALES_TAGS, "Revenues")}
    if totals:
        gaap[BANK_SALES_TAG] = {"label": None, "units": {"USD": list(totals.values())}}
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}


def _without_other_net_sales(facts: dict) -> dict:
    """`facts` without a "net of interest expense" that is something else, where the filing also states "Revenues": what is
    left after loan losses (Atlanticus) or the cost of goods (StoneX), or an amount in a note (Purple Innovation). It is
    what it says for a company whose two figures are apart by its interest expense in some period (Raymond James); not
    in each, as the interest is not always under a tag of its own."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    revenues, net = _usd_values(gaap, "Revenues"), _usd_values(gaap, BANK_SALES_TAG)
    taken_out = {period: revenues[period]["val"] - net[period]["val"] for period in revenues.keys() & net.keys()}
    interest: dict[tuple, set[float]] = {}          # by dates: another filing may be the one that gives it (Interactive Brokers)
    for tag in gaap:
        if tag.startswith(INTEREST_EXPENSE_PREFIX):
            for (_, *dates), value in _usd_values(gaap, tag).items():
                interest.setdefault(tuple(dates), set()).add(value["val"])
    if any(0 < amount and abs(amount - paid) <= _SAME_INTEREST * amount for (_, *dates), amount in taken_out.items()
           for paid in interest.get(tuple(dates), ())):
        return facts
    if not taken_out:
        return facts
    others = [value for period, value in net.items() if period not in taken_out]
    gaap = {**gaap, BANK_SALES_TAG: {**gaap[BANK_SALES_TAG], "units": {"USD": others}}}
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}


def _usd_values(gaap: dict, tag: str) -> dict[tuple, dict]:
    """(filing, start, end) -> a tag's value in dollars."""
    values = gaap.get(tag, {}).get("units", {}).get("USD", [])
    return {(v.get("accn"), v.get("start"), v["end"]): v for v in values}


def _current_period_entries(facts: dict, tag_map: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(entries, year-earlier entries): mapped 10-K/10-Q values dated on their filing's period end, one filing per fiscal
    period, and what those 10-Qs give for the year to the same date a year earlier (income statement and cash flow)."""
    gaap = facts.get("facts", {}).get("us-gaap", {})
    records = []
    for line, mapped in enumerate(tag_map.itertuples(index=False)):
        fact = gaap.get(mapped.tag)
        if fact is None:
            continue
        for uom, values in fact.get("units", {}).items():
            if _FOREIGN_CURRENCY.match(uom):
                continue
            for value in values:
                if value.get("form") in FORMS and value.get("fy") and value.get("fp") in _FP_ORDER:
                    records.append({
                        "accn": value["accn"], "form": value["form"], "filed": value["filed"],
                        "fy": str(value["fy"]), "fp": value["fp"],
                        "start": value.get("start"), "end": value["end"], "val": value["val"], "uom": uom,
                        "tag": mapped.tag, "label": fact.get("label") or mapped.name, "stmt": mapped.stmt,
                        "name": mapped.name, "line_item": mapped.line_item, "line": f"{line:03d}",
                    })
    entries = pd.DataFrame(records)
    if entries.empty:
        return entries, entries
    entries["qtrs"] = [_quarters(start, end) for start, end in zip(entries["start"], entries["end"])]
    entries["value_filed"] = entries["filed"]   # when, and in which filing, the value itself was filed (differs for comparatives)
    entries["value_accn"] = entries["accn"]

    # A filing covers the period ending on the latest date that has both a balance sheet and figures over a period
    # (income, cash flow) running to it; other dates are comparatives, or events after the period end: a dividend
    # declared the day after (JNJ FY2020) or for the next quarter (SPG), a buyback in January (CAT FY2013). The year
    # may be split in two (a restart after bankruptcy: IHRT 2019), so the figures need not cover it. Without such a
    # date, the latest its figures over a period run to by the day it was filed, else its latest instant.
    def latest_end(rows: pd.Series) -> pd.Series:
        return entries["end"].where(rows).groupby(entries["accn"]).transform("max")

    dated = entries["accn"] + " " + entries["end"]
    over_period = entries["start"].notna()
    balance_sheets = set(dated[(entries["stmt"] == "BS") & ~over_period])
    period_end = (latest_end(over_period & dated.isin(balance_sheets))
                  .fillna(latest_end(over_period & (entries["end"] <= entries["filed"])))
                  .fillna(latest_end(entries["end"].notna())))
    entries["fy"] = entries["accn"].map(_fiscal_years(entries.assign(period_end=period_end).drop_duplicates("accn")))
    is_current = entries["end"] == period_end
    current, comparatives = entries[is_current], entries[~is_current]
    # One filing per fiscal period: an amended or re-filed report replaces the earlier one.
    latest_accn = current.sort_values("filed", kind="stable").groupby(["fy", "fp"])["accn"].last()
    current = _with_misdated_years(current[current["accn"].isin(set(latest_accn))], _sales_tags(tag_map))
    before = (pd.to_datetime(period_end) - pd.to_datetime(entries["end"])).dt.days
    year_earlier = entries[before.between(*_YEAR_EARLIER_DAYS) & entries["accn"].isin(set(latest_accn)) & (entries["fp"] != "FY")
                           & entries["stmt"].isin(["IS", "CF"]) & (entries["qtrs"] == entries["fp"].map(_year_to_date))]

    # Values a filing lacks, from later filings' comparatives for the same period (earliest first).
    filings = current.drop_duplicates("accn")[["accn", "form", "filed", "fy", "fp", "end"]]
    fills = comparatives.drop(columns=["accn", "form", "filed", "fy", "fp"]).merge(filings, on="end")
    fills = fills[fills["value_filed"] > fills["filed"]].sort_values("value_filed", kind="stable")
    entries = pd.concat([current, fills], ignore_index=True)
    entries = entries[[_kept(stmt, fp, qtrs) for stmt, fp, qtrs in zip(entries["stmt"], entries["fp"], entries["qtrs"])]]
    key = ["accn", "stmt", "tag", "qtrs"]
    return entries.drop_duplicates(key), year_earlier.drop_duplicates(key)


def _with_misdated_years(current: pd.DataFrame, sales_tags: Sequence[str]) -> pd.DataFrame:
    """A 10-K's sales dated as one quarter that are the year's (L3Harris for 2025): the filing gives none for the year,
    and the amount is larger than the nine months before. Only sales: a quarter's income may well be larger (Edison 2020)."""
    income = current[(current["stmt"] == "IS") & current["tag"].isin(sales_tags)]
    nine_months = income[(income["fp"] == "Q3") & (income["qtrs"] == "3")].drop_duplicates(["fy", "tag"]).set_index(["fy", "tag"])["val"]
    years = income[(income["fp"] == "FY")]
    given = set(zip(*(years.loc[years["qtrs"] == "4", column] for column in ("accn", "tag"))))
    misdated = [row.Index for row in years[years["qtrs"] == "1"].itertuples()
                if (row.accn, row.tag) not in given and 0 < nine_months.get((row.fy, row.tag), float("inf")) < row.val]
    return current.assign(qtrs=current["qtrs"].where(~current.index.isin(misdated), "4"))


def _fiscal_years(filings: pd.DataFrame) -> dict[str, str]:
    """accn -> fiscal year, for one company's filings (accn, fy, fp, period_end).

    Filers sometimes state the wrong fiscal year (Salesforce's 10-K for the year to January 2026 says 2025, as the one
    before it), which would replace another year's report and derive Q4 from the wrong nine months. The date alone does
    not give the year: a year ending in January is named after either calendar year. So each filing is held against the
    company's usual distance between the year it states and the date its fiscal year ends; one a whole year or more off
    is moved to the year that distance gives. Other distances (a changed fiscal year end) are left as filed. Choice: the
    usual distance is that of the latest filings, so a company that changed its numbering (TJX) has every year numbered
    as it does now. The years are consistent, not always the company's own: they follow the majority of those filings
    (URBN's 10-Qs outvote its 10-Ks, a year higher), so a new numbering takes over only once most of them use it.
    """
    distances = {}
    for filing in filings.itertuples(index=False):
        end = pd.Timestamp(filing.period_end)
        year_end = end.year + end.day_of_year / 365.25 + (_FP_ORDER["FY"] - _FP_ORDER[filing.fp]) / 4
        distances[filing.accn] = int(filing.fy) - year_end
    latest = filings.sort_values("period_end", kind="stable")["accn"].tail(_NUMBERING_FILINGS)
    usual = median_low(distances[accn] for accn in latest)
    years = {}
    for accn, stated in zip(filings["accn"], filings["fy"]):
        off = distances[accn] - usual
        whole = round(off) if abs(off - round(off)) <= _WHOLE_YEAR_TOLERANCE else 0
        years[accn] = str(int(stated) - whole)
    return years


def _quarters(start: str | None, end: str) -> str | None:
    """Duration in quarters as text: "0" for an instant, "1".."4" for 3..12 months, else None."""
    if not isinstance(start, str):
        return "0"
    quarters = round((pd.Timestamp(end) - pd.Timestamp(start)).days / _DAYS_PER_QUARTER)
    return str(quarters) if 1 <= quarters <= 4 else None


def _year_to_date(fp: str) -> str:
    """The quarters a filing's fiscal period has run: "4" for FY, "3" for Q3."""
    return "4" if fp == "FY" else fp[1]


def _kept(stmt: str, fp: str, qtrs: str | None) -> bool:
    """The durations a filing's statement keeps: balance sheet instants; income statement for the
    quarter and year to date; cash flow year to date (plus instants such as ending cash)."""
    if qtrs is None:
        return False
    if stmt == "BS":
        return qtrs == "0"
    year_to_date = _year_to_date(fp)
    if stmt == "IS":
        return qtrs == year_to_date or (fp != "FY" and qtrs == "1")
    return qtrs in (year_to_date, "0")


def _shares(facts: dict, entries: pd.DataFrame) -> dict[str, float]:
    """Shares outstanding from each kept filing's cover page: accn -> shares.

    The cover page gives the count on a date shortly after the period end. Choice: when a filing
    lists several values on its latest cover date, they are summed. Choice: a filing whose cover
    count is not in companyfacts (companies with several share classes report one per class, and
    companyfacts keeps only undivided totals) falls back to the balance sheet's
    CommonStockSharesOutstanding on the period end date.
    """
    if entries.empty:
        return {}
    period_end = entries.drop_duplicates("accn").set_index("accn")["end"]
    units = facts.get("facts", {})
    cover = units.get("dei", {}).get(SHARES_TAG, {}).get("units", {}).get("shares", [])
    values = pd.DataFrame([v for v in cover if v.get("accn") in period_end.index])
    shares = {}
    if not values.empty:
        values = values[values["end"] == values.groupby("accn")["end"].transform("max")]
        shares = values.drop_duplicates(["accn", "val"]).groupby("accn")["val"].sum().astype(float).to_dict()
    balance = units.get("us-gaap", {}).get(BALANCE_SHEET_SHARES_TAG, {}).get("units", {}).get("shares", [])
    for value in balance:
        accn = value.get("accn")
        if accn in period_end.index and accn not in shares and value.get("end") == period_end[accn]:
            shares[accn] = float(value["val"])
    return shares


def _latest_accn(entries: pd.DataFrame) -> str:
    return entries.sort_values("filed", kind="stable")["accn"].iloc[-1]


def _share_classes(entries: pd.DataFrame,
                   filing_file: Callable[[str, str], str | None]) -> dict[str, tuple[share_classes.ShareClass, ...]] | None:
    """accn -> the classes on that filing's cover page, for a company whose latest cover page lists
    several classes; None for a company with one class (its counts stay companyfacts')."""
    if entries.empty:
        return None
    latest = _latest_accn(entries)
    page = filing_file(latest, rendered_reports.COVER_PAGE)
    latest_classes = share_classes.parse_cover_page(page) if page else ()
    if len(latest_classes) < 2:
        return None
    others = [accn for accn in entries["accn"].drop_duplicates() if accn != latest]
    def read(accn: str) -> tuple[share_classes.ShareClass, ...]:
        page = filing_file(accn, rendered_reports.COVER_PAGE)
        return share_classes.parse_cover_page(page) if page else ()
    return {latest: latest_classes, **dict(zip(others, _each_filing(read, others)))}


STATEMENT_NAMES = {"BS": "balance sheet", "IS": "income statement"}

# Balance-sheet debt tags; a filing with none of them in companyfacts may state its debt per segment.
DEBT_TAGS = (
    "LongTermDebtCurrent", "ShortTermBorrowings", "CommercialPaper", "DebtCurrent",
    "LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtNoncurrent", "LongTermDebt",
    "UnsecuredLongTermDebt", "LongTermDebtAndCapitalLeaseObligations", "SeniorNotes",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "DebtAndCapitalLeaseObligations",
)


def _segment_debt(entries: pd.DataFrame, tag_map: pd.DataFrame,
                  filing_file: Callable[[str, str], str | None]) -> pd.DataFrame:
    """Debt that filings state only per segment (Berkshire: notes payable for Insurance and Other and
    for Railroad, Utilities and Energy, no total)."""
    def read(accn: str, fp: str, end: str) -> dict[tuple[str, str], float]:
        page = _rendered_statement(filing_file, accn, rendered_reports.BALANCE_SHEET)
        totals = rendered_reports.segment_totals(page, _concepts(debt_tags), end) if page else {}
        return {(concept, "0"): value for concept, value in totals.items()}
    debt_tags = [t for t in DEBT_TAGS if t in set(tag_map["tag"])]
    return _segment_sums(entries, tag_map, "BS", debt_tags, read)


def _sales_tags(tag_map: pd.DataFrame) -> list[str]:
    return list(tag_map.loc[(tag_map["stmt"] == "IS") & tag_map["name"].isin(figures.SALES), "tag"])


def _without_zero_sales(entries: pd.DataFrame, tag_map: pd.DataFrame) -> pd.DataFrame:
    """`entries` without the sales of $0 under one tag for a period that has some under another (Cooper-Standard's
    "Revenues", in a note)."""
    if entries.empty:
        return entries
    sales = entries[(entries["stmt"] == "IS") & entries["tag"].isin(_sales_tags(tag_map))]
    some = sales.groupby(["accn", "qtrs"])["val"].transform("max") > 0
    return entries.drop(index=sales.index[some & (sales["val"] == 0)])


def _without_smaller_fills(entries: pd.DataFrame, tag_map: pd.DataFrame) -> pd.DataFrame:
    """`entries` without the sales filled in from a later filing that are below what the filing itself states for the same
    period and are a part of them (Procter & Gamble's "Revenues" for fiscal 2012 to 2014, in a note; UDR's fees): that tag
    is not the one the later filing's own sales come from (`figures.SALES`, after `_without_side_sales`). Others stay:
    Brown-Forman's sales net of excise tax were first given a year later."""
    if entries.empty:
        return entries
    sales = entries[(entries["stmt"] == "IS") & entries["tag"].isin(_sales_tags(tag_map))]
    own = sales["value_accn"] == sales["accn"]
    stated = sales["val"].where(own).groupby([sales["accn"], sales["qtrs"]]).transform("max")
    rank = sales["name"].map(figures.SALES.index)
    used = rank[own].groupby(sales["accn"]).min()
    a_part = rank != sales["value_accn"].map(used)
    return entries.drop(index=sales.index[~own & a_part & (sales["val"] < stated)])


def _without_side_sales(entries: pd.DataFrame, year_earlier: pd.DataFrame, tag_map: pd.DataFrame,
                        filing_file: Callable[[str, str], str | None]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`entries` and `year_earlier` without the sales a filing states only in its notes. When it gives different amounts
    under several sales tags, those on its income statement count: EnerSys's "Revenues" is one product line, Hasbro's the
    total before sales between its segments are taken out. So does the sum of those on the statement (Charles River, which
    lists products and services). A filing whose statement cannot be read, or has none of the tags, keeps all.
    Only what the filing itself states is judged, not what later filings filled in (`_without_smaller_fills`), and not a
    bank's total, which may be our own sum.
    Choice: between two filings whose statements use the same tags, those of the filings in between are taken to be the
    same and not read: a company may have dozens of such filings, and seldom changes its tags. One in between is read
    after all when that would leave out its largest amount (Occidental's second quarter of 2019)."""
    if entries.empty:
        return entries, year_earlier
    tags = [tag for tag in _sales_tags(tag_map) if tag != BANK_SALES_TAG]
    own = entries[(entries["stmt"] == "IS") & entries["tag"].isin(tags) & (entries["value_accn"] == entries["accn"])]
    amounts = own.groupby(["accn", "qtrs"])["val"].agg(["min", "max"])
    unclear = set(amounts[amounts["max"] - amounts["min"] > _SAME_SALES * amounts["max"].abs()].reset_index()["accn"])
    accessions = list(own[own["accn"].isin(unclear)].sort_values("end", kind="stable")["accn"].drop_duplicates())
    concepts = _concepts(tags)
    def read(accn: str) -> frozenset[str]:
        page = _income_statement(filing_file, accn)
        return frozenset(rendered_reports.undivided(page, concepts)) if page else frozenset()
    stated: dict[str, frozenset[str]] = {}
    seen: set[str] = set()
    def on_statements() -> pd.Series:
        return pd.Series([f"us-gaap_{tag}" in stated.get(accn, ()) for accn, tag in zip(own["accn"], own["tag"])],
                         index=own.index, dtype=bool)
    spans = [(0, len(accessions) - 1)] if accessions else []
    while spans:
        wanted = [accn for accn in dict.fromkeys(accessions[i] for span in spans for i in span) if accn not in stated]
        stated.update(zip(wanted, _each_filing(read, wanted)))
        seen.update(wanted)
        halves = []
        for first, last in spans:
            if stated[accessions[first]] == stated[accessions[last]]:
                stated.update(dict.fromkeys(accessions[first:last + 1], stated[accessions[first]]))
            elif last - first > 1:
                middle = (first + last) // 2
                halves += [(first, middle), (middle, last)]
        spans = halves
    period = [own["accn"], own["qtrs"]]
    largest_kept = own["val"].where(on_statements()).groupby(period).transform("max")
    doubtful = [accn for accn in own.loc[own["val"] > largest_kept * (1 + _SAME_SALES), "accn"].unique() if accn not in seen]
    stated.update(zip(doubtful, _each_filing(read, doubtful)))
    on_statement = on_statements()
    found = on_statement.groupby(own["accn"]).transform("any")
    parts = own["val"].where(on_statement).groupby(period)
    is_their_sum = (parts.transform("count") > 1) & ((own["val"] - parts.transform("sum")).abs() <= _SAME_SALES * own["val"].abs())
    totals = set(zip(own.loc[is_their_sum, "accn"], own.loc[is_their_sum, "tag"]))
    is_total = pd.Series([key in totals for key in zip(own["accn"], own["tag"])], index=own.index, dtype=bool)
    side = own[found & ~on_statement & ~is_total]
    left_out = set(zip(side["accn"], side["tag"]))
    earlier = [(accn, tag) in left_out for accn, tag in zip(year_earlier["accn"], year_earlier["tag"])]
    return entries.drop(index=side.index), year_earlier.drop(index=year_earlier.index[earlier])


def _segment_sales(entries: pd.DataFrame, tag_map: pd.DataFrame,
                   filing_file: Callable[[str, str], str | None]) -> pd.DataFrame:
    """Sales that filings state only per product or segment (Meritage since 2018: homebuilding and financial services,
    no total), for the year to date and, in a 10-Q, the quarter. Choice: only when a single tag is split and no revenue
    line covers the whole company, or none much larger (`states_sales_by_part_only`); otherwise the parts are not all of
    its sales. A filing that states a total for homebuilding alone (Meritage's 10-Q for June 2022) keeps it, 0.4% short."""
    def read(accn: str, fp: str, end: str) -> dict[tuple[str, str], float]:
        page = _income_statement(filing_file, accn)
        if not page or not rendered_reports.states_sales_by_part_only(page):
            return {}
        found = {}
        for qtrs in sorted({"1", _year_to_date(fp)} if fp != "FY" else {_year_to_date(fp)}):
            totals = rendered_reports.segment_totals(page, _concepts(sales_tags), end, months=3 * int(qtrs))
            found.update({(concept, qtrs): value for concept, value in totals.items()})
        return found
    sales_tags = _sales_tags(tag_map)
    return _segment_sums(entries, tag_map, "IS", sales_tags, read)


def _concepts(tags: Sequence[str]) -> set[str]:
    return {f"us-gaap_{tag}" for tag in tags}


def _segment_sums(entries: pd.DataFrame, tag_map: pd.DataFrame, stmt: str, tags: Sequence[str],
                  read: Callable[[str, str, str], dict[tuple[str, str], float]]) -> pd.DataFrame:
    """What companyfacts leaves out because filings state it only per segment: the members' sums from each filing's
    rendered statement, as entries for the period the filing covers. `read` gives them for a filing (accession number,
    fiscal period, period end), by concept and duration in quarters.
    Like share classes, the latest filing decides: only when its statement yields such a sum are the other filings
    without any of the `tags` read too (one request each; two or three when the statement is not on its usual page)."""
    if entries.empty:
        return entries.iloc[0:0]
    stated = set(entries.loc[(entries["stmt"] == stmt) & entries["tag"].isin(tags), "accn"])
    filings = entries.sort_values("filed", ascending=False, kind="stable").drop_duplicates("accn")
    filings = filings[~filings["accn"].isin(stated)]
    period_end = entries.groupby("accn")["end"].max()
    mapped = tag_map.reset_index().set_index("tag")
    latest = _latest_accn(entries)
    if filings.empty or filings["accn"].iloc[0] != latest:
        return entries.iloc[0:0]                # the latest filing reports it: nothing to fill
    fiscal_period = filings.set_index("accn")["fp"]
    def read_filing(accn: str) -> dict[tuple[str, str], float]:
        return read(accn, fiscal_period[accn], period_end[accn])
    latest_sums = read_filing(latest)
    if not latest_sums:
        return entries.iloc[0:0]
    sums_by_filing = [latest_sums, *_each_filing(read_filing, list(filings["accn"].iloc[1:]))]
    records = []
    for filing, sums in zip(filings.itertuples(index=False), sums_by_filing):
        for (concept, qtrs), value in sums.items():
            tag = concept.removeprefix("us-gaap_")
            line = mapped.loc[tag]
            records.append({
                "accn": filing.accn, "form": filing.form, "filed": filing.filed, "fy": filing.fy, "fp": filing.fp,
                "start": None, "end": period_end[filing.accn], "val": value, "uom": "USD",
                "tag": tag, "label": f"{line['name']} (sum of segments, rendered {STATEMENT_NAMES[stmt]})",
                "stmt": stmt, "name": line["name"], "line_item": line["line_item"], "line": f"{line['index']:03d}",
                "qtrs": qtrs, "value_filed": filing.filed, "value_accn": filing.accn,
            })
    return pd.DataFrame(records, columns=entries.columns)


def _each_filing(read: Callable[[str], T], accessions: list[str]) -> list[T]:
    """`read` applied to each filing, FILE_WORKERS at a time: SEC answers each request in about half
    a second but allows ten a second (the client keeps to that), so a company with sixty filings loads
    in seconds rather than a minute."""
    with ThreadPoolExecutor(max_workers=FILE_WORKERS) as pool:
        return list(pool.map(read, accessions))


def _rendered_statement(filing_file: Callable[[str, str], str | None], accn: str,
                        statement: rendered_reports.Statement) -> str | None:
    page = filing_file(accn, statement.usual_file)
    if page and rendered_reports.is_statement(page, statement):
        return page
    summary = filing_file(accn, rendered_reports.FILING_SUMMARY)
    name = rendered_reports.statement_file(summary, statement) if summary else None
    return (page if name == statement.usual_file else filing_file(accn, name)) if name else None


def _income_statement(filing_file: Callable[[str, str], str | None], accn: str) -> str | None:
    """A filing's rendered income statement; None also when SEC fails to serve it. It only settles which sales count, so
    the company still loads, with the sales as tagged."""
    try:
        return _rendered_statement(filing_file, accn, rendered_reports.INCOME_STATEMENT)
    except OSError as exc:      # what a failed request raises (requests.RequestException)
        log.warning("income statement of %s unavailable (%s); its sales stay as tagged", accn, exc)
        return None


def _class_shares(classes: dict[str, tuple[share_classes.ShareClass, ...]],
                  weights: dict[str, float]) -> dict[str, float]:
    """accn -> shares in units of the ticker's class. Choice: when some class is worth more than one
    share (BRK.A = 1,500 BRK.B), a filing whose cover page does not name its classes gets no count:
    its classes cannot be told apart. Filings with no readable cover page get none either; a stale or
    partial companyfacts count is not used for such a company."""
    shares = {}
    for accn, filing_classes in classes.items():
        if weights and any(not c.label for c in filing_classes):
            continue
        count = share_classes.equivalent_shares(filing_classes, weights)
        if count:
            shares[accn] = count
    return shares


EPS_NAMES = ("EPS (Diluted)", "EPS (Basic)")


def _derive_eps(rows: pd.DataFrame, shares: dict[str, float], tag_map: pd.DataFrame,
                replace_filed: bool) -> pd.DataFrame:
    """For a company with several share classes: EPS = net income / shares outstanding (cover page, in
    units of the ticker's class) for each filing that files no EPS, or for every filing when the filed
    EPS is per share of another class (`replace_filed`; e.g. Berkshire's per Class A share).
    Choice: period-end shares stand in for the weighted average, which such filings report per class."""
    if replace_filed:
        rows = rows[~rows["tag_renamed"].isin(EPS_NAMES)]
    with_eps = set(rows.loc[rows["tag_renamed"].isin(EPS_NAMES), "_accn"])
    income = rows[(rows["stmt"] == "IS") & (rows["tag_renamed"] == "Net Income")
                  & rows["_accn"].isin(set(shares) - with_eps)]
    if income.empty:
        return rows
    line = f"{tag_map.index[tag_map['name'] == EPS_NAMES[0]][0]:03d}"
    eps = income.assign(
        tag_sec="Derived Earnings Per Share", label_sec="Net income / shares outstanding (derived)", line=line,
        uom="USD/shares", tag_renamed=EPS_NAMES[0], line_item="no",
        value=income["value"] / income["_accn"].map(shares))
    return pd.concat([rows, eps], ignore_index=True)


def _financial_rows(entries: pd.DataFrame, shares: dict[str, float], cik: int) -> pd.DataFrame:
    if entries.empty:
        return pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/"
    rows = pd.DataFrame({
        "tag_sec": entries["tag"].str.replace(_CAMEL, r"\1 \2", regex=True),
        "label_sec": entries["label"],
        "report": None,
        "line": entries["line"],
        "stmt": entries["stmt"],
        "data_date": entries["end"].str.replace("-", "", regex=False),
        "fy": entries["fy"],
        "fq": entries["fp"],
        "qtrs": entries["qtrs"],
        "uom": entries["uom"],
        "tag_renamed": entries["name"],
        "value": entries["val"].astype(float),
        "line_item": entries["line_item"],
        "url": folder + entries["accn"].str.replace("-", "", regex=False),
        "cik_id": str(cik),
        "_accn": entries["accn"],
        "_filed": entries["value_filed"],
    })
    share_rows = []
    for accn, filing in rows.groupby("_accn", sort=False):
        if accn in shares:
            first = filing.iloc[0]
            share_rows.append({
                **first.to_dict(), "tag_sec": SHARES_TAG_SEC, "label_sec": "Entity Common Stock, Shares Outstanding",
                "line": "999", "stmt": "BS", "qtrs": "0", "uom": "shares", "tag_renamed": SHARES_NAME,
                "value": shares[accn], "line_item": "no",
            })
    return pd.concat([rows, pd.DataFrame(share_rows)], ignore_index=True)


def _restate_for_splits(rows: pd.DataFrame, splits: Sequence[tuple[date, float]]) -> pd.DataFrame:
    """Per-share values divided, share counts multiplied, by the splits after the date each value was filed."""
    if rows.empty or not splits:
        return rows
    filed = pd.to_datetime(rows["_filed"]).dt.date
    factor = pd.Series(1.0, index=rows.index)
    for day, ratio in splits:
        factor[filed < day] *= ratio
    per_share = rows["uom"].str.endswith("/shares")
    shares = rows["uom"] == "shares"
    rows = rows.copy()
    rows.loc[per_share, "value"] = rows.loc[per_share, "value"] / factor[per_share]
    rows.loc[shares, "value"] = rows.loc[shares, "value"] * factor[shares]
    return rows


def _quarterly(rows: pd.DataFrame) -> pd.DataFrame:
    """Run `to_quarterly` filing by filing in fiscal order, each with the filings before it as history."""
    if rows.empty:
        return rows.reindex(columns=list(FINANCIAL_COLUMNS))
    order = rows["fy"].astype(int) * 10 + rows["fq"].map(_FP_ORDER)
    done = []
    history = pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    for _, filing in rows.assign(_order=order).sort_values("_order", kind="stable").groupby("_accn", sort=False):
        quarterly = to_quarterly(filing[list(FINANCIAL_COLUMNS)], history)
        done.append(quarterly)
        history = pd.concat([history, quarterly], ignore_index=True)
    return pd.concat(done, ignore_index=True) if done else pd.DataFrame(columns=list(FINANCIAL_COLUMNS))


def _company_row(submissions: dict, ticker: str, entries: pd.DataFrame) -> dict:
    addresses = submissions.get("addresses", {})
    business, mailing = addresses.get("business") or {}, addresses.get("mailing") or {}
    sic = int(submissions["sic"]) if submissions.get("sic") else None
    cik = int(submissions["cik"])
    company = {
        "cik_id": cik, "ticker": ticker, "name": submissions.get("name"),
        "ein": submissions.get("ein"), "sic": sic, "fye": submissions.get("fiscalYearEnd"),
        "sic_description": submissions.get("sicDescription") or None, "sector": industry.sector(sic, cik),
        "bas1": business.get("street1"), "bas2": business.get("street2"), "cityba": business.get("city"),
        "stprba": business.get("stateOrCountry"), "zipba": business.get("zipCode"),
        "countryba": business.get("country") or ("US" if business.get("stateOrCountry") else None),
        "baph": submissions.get("phone"),
        "mas1": mailing.get("street1"), "mas2": mailing.get("street2"), "cityma": mailing.get("city"),
        "stprma": mailing.get("stateOrCountry"), "zipma": mailing.get("zipCode"), "countryma": mailing.get("country"),
        "stprinc": submissions.get("stateOfIncorporation"),
    }
    if not entries.empty:
        latest = entries.assign(_order=entries["fy"].astype(int) * 10 + entries["fp"].map(_FP_ORDER))
        latest = latest.sort_values(["_order", "filed"], kind="stable").iloc[-1]
        company.update(form=latest["form"], adsh=latest["accn"], period=int(latest["end"].replace("-", "")),
                       fy=int(latest["fy"]), fp=latest["fp"], filed=latest["filed"])
    return company


# --- quarterly values ----------------------------------------------------------------------


def to_quarterly(final: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """Add single-quarter rows (qtrs "0") derived from cumulative figures.

    `history` holds earlier loads' financial rows (fiscal years >= this year - 2). Cash flow
    Q2/Q3 values are reported year-to-date and income statement Q4 only as the full year, so
    the prior quarter's cumulative value is subtracted. Fiscal-year filings are split into a
    "Q4" copy and an "FY" copy.
    """
    history = history[~history["qtrs"].isin(["0", "4"])]
    staged = []
    for _, rows in final.groupby("cik_id", sort=False):
        staged.extend(_stage_company(rows))
    if not staged:
        return pd.DataFrame(columns=list(FINANCIAL_COLUMNS))
    staged_df = pd.concat(staged, ignore_index=True)

    history_by_cik = {cik: rows for cik, rows in history.groupby("cik_id", sort=False)}
    adjusted = []
    for cik, rows in staged_df.groupby("cik_id", sort=False):
        derived = _derive_single_quarters(rows, history_by_cik.get(cik))
        if derived is not None:
            adjusted.append(derived)

    out = pd.concat([staged_df, *adjusted], ignore_index=True)
    out = out.drop_duplicates(["stmt", "cik_id", "tag_sec", "tag_renamed", "fy", "fq", "qtrs", "value"])
    for column in ("tag_sec", "label_sec", "tag_renamed"):
        out[column] = out[column].str.lstrip(" ")
    cf_q1 = out[(out["stmt"] == "CF") & (out["fq"] == "Q1") & (out["qtrs"] == "1")].assign(qtrs="0")
    out = pd.concat([out, cf_q1], ignore_index=True)
    return out.sort_values(["cik_id", "stmt", "fq", "line"], kind="stable").reset_index(drop=True)


def _stage_company(rows: pd.DataFrame) -> list[pd.DataFrame]:
    rows = rows[rows["tag_sec"].notna()].copy()
    if rows.empty:
        return []
    fq = rows["fq"].iloc[0]
    quarter = rows["qtrs"].max()
    if fq not in ("Q1", "Q2", "Q3", "FY"):
        return []
    if fq != "FY" and fq.replace("Q", "", 1) != quarter and quarter != "0":
        return []
    is_rows = rows.loc[rows["stmt"] == "IS", "qtrs"]
    cf_rows = rows.loc[rows["stmt"] == "CF", "qtrs"]
    is_quarter = is_rows.max() if len(is_rows) else None
    cf_quarter = cf_rows.max() if len(cf_rows) else None
    if quarter > "4":
        return []
    if is_quarter is not None and cf_quarter is not None and is_quarter != cf_quarter and cf_quarter != "0":
        return []
    if quarter == "4" and fq != "FY":
        return []
    fiscal_year = None
    if (quarter == "4" and fq == "FY") or (quarter == "0" and fq == "FY" and is_quarter is None):
        fiscal_year = rows[rows["qtrs"].isin(["0", "4"])].assign(fq="FY", qtrs="4")
        rows["fq"] = "Q4"
    rows.loc[(rows["stmt"] == "IS") & (rows["qtrs"] == "1"), "qtrs"] = "0"
    rows = rows.sort_values(["stmt", "line"], kind="stable")
    return [rows] if fiscal_year is None else [rows, fiscal_year]


def _derive_single_quarters(rows: pd.DataFrame, history: pd.DataFrame | None) -> pd.DataFrame | None:
    fq = rows["fq"].iloc[0]
    prior = {"Q2": "Q1", "Q3": "Q2", "Q4": "Q3"}.get(fq)
    if prior is None or history is None:
        return None
    history = history[(history["fy"] == rows["fy"].iloc[0]) & (history["fq"] == prior)]
    if history.empty:
        return None

    def prior_value(record, stmt, qtrs_ok):
        candidates = history[
            (history["tag_sec"] == record["tag_sec"])
            & (history["tag_renamed"] == record["tag_renamed"])
            & (history["stmt"] == stmt)
            & history["qtrs"].map(qtrs_ok)
        ]
        return candidates["value"].iloc[0] if len(candidates) == 1 else None

    records = rows.to_dict("records")
    for record in records:
        if record["fq"] != fq or record["qtrs"] == "0":
            continue
        if record["stmt"] == "CF":
            previous = prior_value(record, "CF", lambda q: q != "0")
        elif record["stmt"] == "IS" and fq == "Q4":
            if record["tag_sec"] in NON_ADDITIVE_IS_TAGS:
                continue
            same_line = [
                r["qtrs"] for r in records
                if r["fq"] == "Q4" and r["stmt"] == "IS" and r["tag_sec"] == record["tag_sec"]
                and r["tag_renamed"] == record["tag_renamed"]
            ]
            if min(same_line) == "0":
                continue  # a Q4-only value was already reported
            previous = prior_value(record, "IS", lambda q: q == "3")
        else:
            continue
        if previous is None:
            continue
        record["value"] = record["value"] - previous
        record["qtrs"] = "0"
    return pd.DataFrame(records, columns=rows.columns)
