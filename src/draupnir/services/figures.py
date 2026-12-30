"""Reading figures out of a company's statement rows: the statement lines several pages use, its fiscal-year
(10-K) figures, a quarter's end date and total debt on a balance sheet."""

from collections.abc import Callable

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.utils.helpers import parse_data_date

# --- Which statement lines are used ---------------------------------------------------------------
# By display name (data/tag_map.csv, else the SEC tag split into words). For each year the first
# name in a list that has a value is used.

UTILITY_SALES = "Regulated And Unregulated Operating Revenue"
CONTRACT_SALES = "Revenue From Contract With Customer Excluding Assessed Tax"
# A utility's total before its contract revenue, which leaves out other revenue; revenue including the taxes collected
# from customers (excise) only when it is the one stated.
SALES = ("Total Revenue", "Net Sales", UTILITY_SALES, CONTRACT_SALES,
         "Sales Revenue Goods Net", "Sales Revenue Services Net",
         "Real Estate Revenue", "Homebuilding Revenue",
         "Revenue From Contract With Customer Including Assessed Tax")                                 # IS
NET_INCOME_COMMON = ("Net Income Loss Available To Common Stockholders Basic",)                    # IS
PREFERRED_DIVIDENDS = ("Preferred Dividends", "Preferred Dividends Declared",
                       "Preferred Dividends And Other Adjustments")                               # IS
# "Profit Loss" includes minority interests; used only when no net income line is reported.
NET_INCOME = ("Net Income", "Net Income Loss Available To Common Stockholders Basic", "Profit Loss")  # IS
EPS = ("EPS (Diluted)", "EPS (Basic)")                                                             # IS
DIVIDENDS_PER_SHARE = ("Dividends Per Share", "Common Stock Dividends Per Share Cash Paid")         # IS
DIVIDENDS_PAID = ("Dividends Paid", "Payments Of Dividends Common Stock", "Ordinary Dividends Paid")  # CF
CURRENT_ASSETS = ("Total Current Assets",)                                                         # BS
CURRENT_LIABILITIES = ("Total Current Liabilities",)                                               # BS
EQUITY = ("Total Stockholders' Equity",
          "Stockholders Equity Including Portion Attributable To Noncontrolling Interest")        # BS
GOODWILL = ("Goodwill",)                                                                           # BS
INTANGIBLES = ("Intangible Assets, Net",)                                                          # BS
SHARES = ("Shares Outstanding",)                                                                   # BS
DILUTED_SHARES = ("Weighted Average Shares (Diluted)",)                                            # IS

# Cash spent on property and equipment, whole. Some companies file it only in parts: an airline its aircraft, an
# oil producer its drilling, each beside "other" property. "Other" alone is all of it at Verizon and Eli Lilly.
CAPEX = ("Capital Expenditures", "Payments To Acquire Productive Assets",
         "Payments To Acquire Machinery And Equipment")                                            # CF
DRILLING = "Payments To Explore And Develop Oil And Gas Properties"
OIL_AND_GAS_PROPERTY = "Payments To Acquire Oil And Gas Property And Equipment"     # drilling when filed alone (EOG)
CAPEX_MAIN_PARTS = ("Payments For Flight Equipment", OIL_AND_GAS_PROPERTY, DRILLING)               # CF
CAPEX_OTHER_PARTS = ("Payments To Acquire Other Productive Assets",
                     "Payments To Acquire Other Property Plant And Equipment")                     # CF
# With a sizable one of these and no main part, "other" is a side line. Purchases of oil and gas properties are acquisitions.
CAPEX_NOT_ADDED = ("Payments To Acquire Oil And Gas Property", "Payments To Develop Real Estate Assets",
                   "Payments For Capital Improvements")                                            # CF
SMALL_PART = 0.01            # a part missing in some quarters is ignored when under this share of the year's total
PARTS_OFF_WHOLE = 0.05       # parts this far from a whole line are not the same spending
YEAR_SPAN_DAYS = 300         # first to last end date of four consecutive quarters is ~273 days


def trailing_capex(single_quarter: pd.DataFrame, end: str) -> tuple[list[float] | None, bool]:
    """Capital expenditures of each of the four quarters ending on `end` (oldest first), and whether a main part is
    filed in that year. The whole line when every quarter has it and the main parts are not more than it (SkyWest's
    is only buildings and ground equipment: it is then one more part); else the parts added up. None when they are
    not all there: one over SMALL_PART of the year is missing in a quarter, they miss the whole line in a quarter that
    has it, or only "other" property is filed beside a line that shows the main spending is elsewhere."""
    rows = single_quarter[(single_quarter["stmt"] == "CF") & single_quarter["value"].notna()
                          & (single_quarter["data_date"] <= end)]
    quarters = sorted(rows["data_date"].unique())[-4:]
    if len(quarters) < 4 or quarters[-1] != end or (parse_data_date(end) - parse_data_date(quarters[0])).days > YEAR_SPAN_DAYS:
        return None, False
    lines = (rows[rows["data_date"].isin(quarters)].groupby(["tag_renamed", "data_date"])["value"].first()
             .unstack().reindex(columns=quarters))
    lines = lines[lines.abs().sum(axis=1) > 0]

    def filed(names: tuple[str, ...]) -> pd.DataFrame:
        return lines.reindex([n for n in names if n in lines.index])

    main = filed(CAPEX_MAIN_PARTS)
    if DRILLING in main.index:                          # beside it, the other oil and gas line is acquisitions (GRNT)
        main = main.drop(index=OIL_AND_GAS_PROPERTY, errors="ignore")
    whole = filed(CAPEX).bfill().iloc[:1]               # per quarter, the first of the names
    parts = pd.concat([main, filed(CAPEX_OTHER_PARTS)])
    if not whole.empty and whole.notna().all(axis=None):
        if main.sum().sum() <= whole.sum().sum() * (1 + PARTS_OFF_WHOLE):
            return [float(v) for v in whole.iloc[0]], not main.empty
        parts = pd.concat([parts, whole])
        whole = whole.iloc[:0]
    elsewhere = filed(CAPEX_NOT_ADDED).abs().sum().sum()
    if main.empty and elsewhere > PARTS_OFF_WHOLE * parts.sum().sum():
        return None, False
    partial = parts[parts.isna().any(axis=1)]
    total = parts.sum()
    if len(partial) == len(parts) or partial.abs().sum().sum() > SMALL_PART * total.sum():
        return None, not main.empty
    if not whole.empty and ((total - whole.iloc[0]).abs() > PARTS_OFF_WHOLE * whole.iloc[0].abs()).any():
        return None, not main.empty
    return [float(v) for v in total], not main.empty


def without_partial_utility_sales(rows: pd.DataFrame) -> pd.DataFrame:
    """Single-quarter rows less the utility total of a quarter whose contract revenue, a part of it, is larger: it is not
    the total there. Alliant uses the tag for all its sales in a 10-Q but for a small part in the 10-K, which makes the
    fourth quarter (year less nine months) about -$3 billion."""
    contracts = rows[rows["tag_renamed"] == CONTRACT_SALES].groupby("data_date")["value"].max()
    return rows[(rows["tag_renamed"] != UTILITY_SALES) | ~(rows["data_date"].map(contracts) > rows["value"])]


class AnnualFigures:
    """A company's fiscal-year (10-K) figures, by fiscal year.

    Annual rows are those filed for fiscal period "FY": full-year values (qtrs "4") on the income
    and cash flow statements, and every balance-sheet row (year-end values; stored with qtrs "0" on a
    first load and "4" afterwards). When a year was filed more than once (e.g. an amended 10-K), the
    last row loaded wins.
    """

    def __init__(self, financials: pd.DataFrame):
        fy_rows = financials[(financials["fq"] == "FY") & financials["value"].notna()]
        flows = fy_rows[fy_rows["stmt"].isin(["IS", "CF"]) & (fy_rows["qtrs"] == "4")]
        balances = fy_rows[fy_rows["stmt"] == "BS"]
        self._rows = pd.concat([flows, balances])
        self._rows = self._rows.assign(fy=self._rows["fy"].astype(int))
        if self._rows.empty:
            raise AnalysisError("No annual (10-K) figures loaded for this company.")
        self.years = set(self._rows["fy"])
        self.latest_year = max(self.years)

    def by_year(self, names: tuple[str, ...], statement: str) -> dict[int, float]:
        """{fiscal year: value} using, for each year, the first of `names` reported that year."""
        rows = self._rows[self._rows["stmt"] == statement]
        values: dict[int, float] = {}
        for name in names:
            for year, group in rows[rows["tag_renamed"] == name].groupby("fy"):
                values.setdefault(int(year), float(group["value"].iloc[-1]))
        return values

    def value(self, names: tuple[str, ...], statement: str, year: int) -> float | None:
        return self.by_year(names, statement).get(year)

    def year_ends(self, statement: str) -> dict[int, str]:
        """{fiscal year: its end date (YYYYMMDD)}, the latest date of the year's rows on `statement`."""
        rows = self._rows[self._rows["stmt"] == statement]
        return {int(year): end for year, end in rows.groupby("fy")["data_date"].max().items()}

    def years_with(self, *statements: str) -> set[int]:
        """Fiscal years with at least one annual row on any of `statements`."""
        return set(self._rows.loc[self._rows["stmt"].isin(statements), "fy"])

    def has_balance_sheet(self, year: int) -> bool:
        return bool(((self._rows["stmt"] == "BS") & (self._rows["fy"] == year)).any())

    def dividends_by_year(self) -> dict[int, float]:
        """{fiscal year: dividend measure}, 0 for years with an income or cash flow statement
        but no dividend line.

        Choice: a year counts as paying when either dividends per share or dividends paid (cash flow)
        is positive; the value is whichever is found first, per share preferred.
        """
        per_share = self.by_year(DIVIDENDS_PER_SHARE, "IS")
        paid = self.by_year(DIVIDENDS_PAID, "CF")
        return {year: per_share.get(year) or paid.get(year) or 0.0 for year in self.years_with("IS", "CF")}


def period_end(rows: pd.DataFrame, year: str, quarter: str) -> str:
    """Latest `data_date` (YYYYMMDD) among `rows` filed for fiscal `year` + `quarter`."""
    dates = rows.loc[(rows["fy"] == year) & (rows["fq"] == quarter), "data_date"].dropna()
    if dates.empty:
        raise AnalysisError(f"No single-quarter figures loaded for {year}{quarter}.")
    return dates.max()


# --- Total debt on a balance sheet (DCF, ratios, financial summary) ----------------------------------

DEBT_NONCURRENT = ("Long-Term Debt (Non-current)", "Long Term Debt And Capital Lease Obligations",
                   "Unsecured Long Term Debt", "Long Term Debt And Finance Leases (Non-current)")  # BS
DEBT_CURRENT = ("Long-Term Debt (Current)", "Long Term Debt And Capital Lease Obligations (Current)")  # BS
DEBT_CURRENT_TOTAL = ("Debt (Current)",)          # BS: all debt due within a year, borrowings included
DEBT_INCLUDING_CURRENT = ("Long Term Debt And Capital Lease Obligations Including Current Maturities",
                          "Long Term Debt", "Senior Notes",
                          "Debt And Capital Lease Obligations")                         # BS, used when no split is filed
SHORT_TERM_BORROWINGS = ("Short-Term Borrowings", "Commercial Paper")                   # BS


def total_debt(value: Callable[[tuple[str, ...]], float | None], notes: list[str]) -> float:
    """Short- plus long-term debt on a filed balance sheet, `value` reading its lines; a balance sheet
    with no debt line counts as zero debt (noted). Debt due within a year is the filed total (DebtCurrent)
    or the sum of its parts, whichever is larger: filers differ on whether the total takes in the
    borrowings they also show apart, and the larger never counts one debt twice."""
    short_term = value(SHORT_TERM_BORROWINGS) or 0.0
    noncurrent = value(DEBT_NONCURRENT)
    if noncurrent is not None:
        return noncurrent + max(value(DEBT_CURRENT_TOTAL) or 0.0, (value(DEBT_CURRENT) or 0.0) + short_term)
    including_current = value(DEBT_INCLUDING_CURRENT)
    if including_current is not None:
        return including_current + short_term
    if short_term:
        return short_term
    notes.append("No debt line on the balance sheet; counted as zero debt.")
    return 0.0
