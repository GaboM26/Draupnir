"""Benjamin Graham's stock criteria, as summarized by GrahamValue's quick reference
(The Intelligent Investor, chapters 14 and 15).

All figures are annual: the fiscal-year (10-K) values. "t" is the latest fiscal year loaded.
EPS is diluted EPS; "eps3" is the average EPS of years t-2, t-1, t.

DEFENSIVE (chapter 14). Quality criteria, which decide the grade:
  1    Sales in year t >= $500 million                 (Graham's $100M, inflation-adjusted per GrahamValue)
  2-A  Current assets >= 2 x current liabilities
  2-B  Long-term debt <= net current assets            (net current assets = current assets - current liabilities)
  3    Net income > 0 in each of the 10 years t-9 .. t
  4    Dividends paid in each of the 20 years t-19 .. t       (Yahoo Finance's dividend record, by calendar
                                                           year; SEC data, which starts in 2009, if Yahoo has none)
  5    EPS growth >= 1/3 over ten years, using three-year medians:
           median(EPS t-2 .. t) >= 4/3 x median(EPS t-9 .. t-7)
       Choice: Graham (and GrahamValue) used three-year averages; the median keeps one year's one-off
       charge (e.g. the 2017 US tax-reform charges) from moving a window. Same windows for growth below.
  +    Graham Number > 0
Price criteria:
  6    Price <= 15 x eps3
  7    Price <= 1.5 x book value per share
  6x7  Graham's rule of thumb, which lets a low P/E offset a high P/B: P/E x P/B <= 22.5,
       i.e. price <= Graham Number
  Graham Number = sqrt(22.5 x eps3 x book value per share)

ENTERPRISING (chapter 15). Quality criteria:
  1-A  Current assets >= 1.5 x current liabilities
  1-B  Long-term debt <= 1.1 x net current assets
  2    Net income > 0 in each of the 5 years t-4 .. t
  3    Some dividend paid in year t
  4    EPS in year t > EPS in year t-4                   (GrahamValue's reading of "more than 1966")
  +    Serenity Number > 0
Price criteria:
  -    P/E under 10: price < 10 x eps3
  5    Price < 1.2 x net tangible assets per share
  Serenity Number = sqrt(12 x eps3 x tangible book value per share)   (GrahamValue's derivation)

GROWTH FORMULA (The Intelligent Investor, ch. 11; the 4.4 / Y adjustment is Graham's, 1974):
  value = eps3 x (8.5 + 2g) x 4.4 / Y
  g    annual EPS growth in percent, measured as in defensive criterion 5:
           (median(EPS t-2 .. t) / median(EPS t-9 .. t-7)) ^ (1/7) - 1     (window centres 7 years apart)
       held to 0-20% (services/valuation/base.GROWTH_LIMITS). Graham meant expected growth over the next
       7-10 years; choice: past growth, so the page stays historical. Not computed when it cannot be
       measured (no default rate).
  Y    Moody's seasoned Aaa corporate bond yield today, in percent (FRED); 4.4 was its level in 1962.
  Choice: eps3 as the "current (normal) earnings", as in the Graham Number. No value when eps3 is not positive.

MARGIN OF SAFETY (The Intelligent Investor, ch. 20): earning power on the price paid against the going
rate for bonds, the same bar for every company (whether or not it has bonds of its own).
  earning power   by default average EPS of the fiscal years t-9 .. t that report it, at least 7
                  (Security Analysis judges earning power on 7-10 years; losses count). The web page also
                  offers the last 5 fiscal years (all 5 reported). Past earnings only: no projection.
  margin a year   earning power / price - Y   (Y = Moody's Aaa yield, as above)
  over ten years  10 x the margin a year, a share of the price paid (Graham: 9% vs 4% -> about 50%)
  target price    earning power / (Y + 5%): the highest price leaving Graham's example margin of 5 points a
                  year (about 50% over ten years). Choice: his example as the bar, the same for every company.

Per share: book value = stockholders' equity / shares outstanding; tangible book value = (equity -
goodwill - other intangibles) / shares outstanding; all from the year-t balance sheet.

Each criterion is Pass, Fail, Not enough data, or Not applicable. Choice: a year-t balance sheet with
neither total current assets nor total current liabilities is unclassified (homebuilders, REITs, banks),
so 2-A, 2-B, 1-A and 1-B are Not applicable; that leaves the grade undetermined, as missing data does. A multi-year test fails as soon as one reported year
fails it; it passes only when every year in its window is reported. Choice: a fiscal year with an
income or cash flow statement but no dividend line counts as paying no dividend.

Warrants (Intelligent Investor, ch. 16): when the latest balance sheet reports warrants outstanding,
the price criteria and intrinsic-value percentages use Graham's adjusted price, quoted price + market
value of all warrants / common shares outstanding (`warrant_adjustment`). The value is the listed
warrant's Yahoo price x the count; when none trades, the fair value the company filed for that balance
sheet; with neither, the quoted price stands and the page says so. Choice: only the latest balance
sheet counts, so warrants reported years ago and since expired are ignored.

Not applied (stated on the page): Graham's substitute tests for utilities and financial companies,
an interest-rate adjustment of the Graham and Serenity Numbers (only the growth formula has one), and
GrahamValue's NCAV (net-net) grade.
"""

import math
import statistics
from collections.abc import Callable
from datetime import date

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.graham import (Criterion, GrahamCategory, GrahamRating, GrowthValue, ListingHistory,
                                    MarginOfSafety, Outcome, WarrantAdjustment)
from draupnir.services.valuation.base import QuoteLookup, held, parse_data_date

WarrantLookup = Callable[[str], tuple[str, float, date]]
"""ticker -> (listed warrant's symbol, its latest price, that price's date); AnalysisError when none trades."""

AaaYieldLookup = Callable[[], tuple[float, date]]
"""() -> today's Moody's Aaa corporate bond yield as a fraction (5.3% -> 0.053) and its date; AnalysisError
when unavailable."""

MIN_SALES = 500_000_000
GROWTH_SPAN_YEARS = 7    # years between the centres of the two three-year EPS windows
AAA_YIELD_1962 = 4.4     # percent
PAST_10, PAST_5 = "past10", "past5"     # margin-of-safety bases (earning power)
EARNING_POWER_WINDOWS = {PAST_10: (10, 7), PAST_5: (5, 5)}       # basis: (years back, fewest reported)

# --- Which statement lines are used ---------------------------------------------------------------
# By display name (services/tag_map.csv, else the SEC tag split into words). For each year the first
# name in a list that has a value is used.

SALES = ("Total Revenue", "Net Sales", "Revenue From Contract With Customer Excluding Assessed Tax",
         "Sales Revenue Goods Net", "Sales Revenue Services Net",
         "Real Estate Revenue", "Homebuilding Revenue")                                            # IS
# "Profit Loss" includes minority interests; used only when no net income line is reported.
NET_INCOME = ("Net Income", "Net Income Loss Available To Common Stockholders Basic", "Profit Loss")  # IS
EPS = ("EPS (Diluted)", "EPS (Basic)")                                                             # IS
DIVIDENDS_PER_SHARE = ("Dividends Per Share", "Common Stock Dividends Per Share Cash Paid")         # IS
DIVIDENDS_PAID = ("Dividends Paid", "Payments Of Dividends Common Stock")                          # CF
CURRENT_ASSETS = ("Total Current Assets",)                                                         # BS
CURRENT_LIABILITIES = ("Total Current Liabilities",)                                               # BS
# Non-current debt first; the last three include the current portion and are used only as a fallback.
LONG_TERM_DEBT = ("Long-Term Debt (Non-current)", "Long Term Debt And Capital Lease Obligations",
                  "Unsecured Long Term Debt", "Long Term Debt",
                  "Long Term Debt And Capital Lease Obligations Including Current Maturities",
                  "Senior Notes", "Debt And Capital Lease Obligations")                            # BS
EQUITY = ("Total Stockholders' Equity",
          "Stockholders Equity Including Portion Attributable To Noncontrolling Interest")        # BS
GOODWILL = ("Goodwill",)                                                                           # BS
INTANGIBLES = ("Intangible Assets, Net",)                                                          # BS
SHARES = ("Shares Outstanding",)                                                                   # BS
WARRANTS = ("Warrants Outstanding",)                                                               # BS, count
WARRANT_FAIR_VALUE = ("Warrants (Fair Value)",)                                                    # BS, USD

UTILITY_SIC = range(4900, 5000)
FINANCIAL_SIC = range(6000, 6800)


def rate(ticker: str, company_name: str, sic: int | None, financials: pd.DataFrame, quote: QuoteLookup,
         listing: ListingHistory | None = None, warrant_price: WarrantLookup | None = None,
         aaa_yield: AaaYieldLookup | None = None, margin_basis: str = PAST_10) -> GrahamRating:
    """`quote` gives today's price, which the price criteria use (adjusted for warrants, see
    `warrant_adjustment`); `listing` is the ticker's Yahoo trading record (dividends, first trading
    day), when available; `warrant_price` prices a listed warrant (without it the price is not adjusted);
    `aaa_yield` gives the growth formula and the margin of safety their bond yield (no value without it);
    `margin_basis` picks the margin of safety's earning power (PAST_10 or PAST_5)."""
    annual = AnnualFigures(financials)
    t = annual.latest_year
    notes = []

    current_price, price_date = None, None
    try:
        price, price_date = quote(ticker)
        current_price = round(price, 2)
    except AnalysisError as exc:
        notes.append(f"No price, so the price criteria are not evaluated: {exc}")
    warrants = (None if current_price is None or warrant_price is None
                else warrant_adjustment(ticker, financials, current_price, warrant_price))
    judged_price = current_price if warrants is None else round(warrants.price, 2)

    # Balance sheet, year t.
    current_assets = annual.value(CURRENT_ASSETS, "BS", t)
    current_liabilities = annual.value(CURRENT_LIABILITIES, "BS", t)
    net_current_assets = _minus(current_assets, current_liabilities)
    # A filed balance sheet with neither total is unclassified (homebuilders, REITs, banks):
    # the current-ratio and net-current-asset tests do not apply.
    unclassified = current_assets is None and current_liabilities is None and annual.has_balance_sheet(t)
    long_term_debt = annual.value(LONG_TERM_DEBT, "BS", t)
    if long_term_debt is None and annual.has_balance_sheet(t):
        # Choice: no debt line on a filed balance sheet is read as no long-term debt.
        long_term_debt = 0.0
        notes.append(f"No long-term debt line in FY{t}; counted as zero.")
    shares = annual.value(SHARES, "BS", t)
    equity = annual.value(EQUITY, "BS", t)
    tangible_equity = _minus(equity, (annual.value(GOODWILL, "BS", t) or 0.0) + (annual.value(INTANGIBLES, "BS", t) or 0.0))
    book_per_share = _per_share(equity, shares)
    tangible_book_per_share = _per_share(tangible_equity, shares)

    # Income statement history.
    dividends = annual.dividends_by_year()
    net_income = annual.by_year(NET_INCOME, "IS")
    eps = annual.by_year(EPS, "IS")
    eps3 = _average([eps.get(y) for y in (t - 2, t - 1, t)])
    graham_number = _sqrt_of_product(22.5, eps3, book_per_share)
    serenity_number = _sqrt_of_product(12, eps3, tangible_book_per_share)

    defensive = GrahamCategory(
        name="Defensive",
        quality=(
            _at_least("1", "Annual sales of at least $500 million", annual.value(SALES, "IS", t), MIN_SALES, f"FY{t} sales", _usd),
            _ratio_at_least("2-A", "Current assets at least 2 x current liabilities", current_assets, current_liabilities, 2, unclassified),
            _debt_within("2-B", "Long-term debt no more than net current assets", long_term_debt, net_current_assets, 1, unclassified),
            _every_year("3", "Positive earnings in each of the past 10 years", net_income, t, 10, lambda v: v > 0),
            _dividend_record(listing, dividends, t),
            _eps_growth(eps, t),
            _positive("+", "Graham Number is positive", graham_number, eps3, book_per_share),
        ),
        price=(
            _price_at_most("6", "Price at most 15 x average EPS of the past 3 years", judged_price, eps3, 15, "3-year average EPS"),
            _price_at_most("7", "Price at most 1.5 x book value per share", judged_price, book_per_share, 1.5, "book value per share"),
            _price_at_most_graham_number(judged_price, graham_number, eps3, book_per_share),
        ),
        intrinsic_value_name="Graham Number",
        intrinsic_value=graham_number,
        intrinsic_value_formula=f"sqrt(22.5 x {_num(eps3)} (3-year avg EPS) x {_num(book_per_share)} (book value per share))",
        current_price=judged_price,
    )
    enterprising = GrahamCategory(
        name="Enterprising",
        quality=(
            _ratio_at_least("1-A", "Current assets at least 1.5 x current liabilities", current_assets, current_liabilities, 1.5, unclassified),
            _debt_within("1-B", "Long-term debt no more than 110% of net current assets", long_term_debt, net_current_assets, 1.1, unclassified),
            _every_year("2", "No deficit in the past 5 years", net_income, t, 5, lambda v: v > 0),
            _current_dividend(annual, t),
            _eps_above_four_years_ago(eps, t),
            _positive("+", "Serenity Number is positive", serenity_number, eps3, tangible_book_per_share),
        ),
        price=(
            _price_below("-", "P/E under 10 (on 3-year average EPS)", judged_price, eps3, 10, "3-year average EPS"),
            _price_below("5", "Price under 120% of net tangible assets per share", judged_price, tangible_book_per_share, 1.2, "tangible book per share"),
        ),
        intrinsic_value_name="Serenity Number",
        intrinsic_value=serenity_number,
        intrinsic_value_formula=f"sqrt(12 x {_num(eps3)} (3-year avg EPS) x {_num(tangible_book_per_share)} (tangible book per share))",
        current_price=judged_price,
    )

    if sic in UTILITY_SIC or sic in FINANCIAL_SIC:
        kind = "a utility" if sic in UTILITY_SIC else "a financial company"
        notes.append(f"SIC {sic} marks this as {kind}; Graham used different size and balance-sheet tests "
                     "for these, which are not applied here.")
    notes.append("The Graham and Serenity Numbers are not adjusted for current interest rates; the growth "
                 "formula is (4.4 / Aaa yield).")

    return GrahamRating(
        ticker=ticker,
        company_name=company_name,
        fiscal_year=t,
        years_loaded=tuple(sorted(annual.years)),
        price_date=price_date,
        current_price=current_price,
        defensive=defensive,
        enterprising=enterprising,
        growth_value=_growth_formula(eps, t, aaa_yield, judged_price),
        notes=tuple(notes),
        listing=listing,
        warrants=warrants,
        margin_of_safety=_margin_of_safety(eps, t, aaa_yield, judged_price, margin_basis),
    )


def warrant_adjustment(ticker: str, financials: pd.DataFrame, price: float,
                       warrant_price: WarrantLookup) -> WarrantAdjustment | None:
    """Graham's warrant adjustment of `price` (module docstring); None when the latest balance sheet
    reports no warrants outstanding."""
    sheets = financials[(financials["stmt"] == "BS") & financials["value"].notna()]
    if sheets.empty:
        return None
    end = sheets["data_date"].max()
    latest = sheets[sheets["data_date"] == end]
    count = _first(latest, WARRANTS)
    if not count or count <= 0:
        return None
    as_of = parse_data_date(end)
    value = None
    try:
        symbol, unit_price, day = warrant_price(ticker)
        value = unit_price * count
        source = f"{symbol} at ${unit_price:,.2f} on {day} (Yahoo Finance) x {count:,.0f} warrants"
    except AnalysisError as exc:
        source = str(exc)
    if value is None:
        fair_value = _first(latest, WARRANT_FAIR_VALUE)
        if fair_value is not None:
            value = fair_value
            source = f"fair value filed for {as_of} ({source})"
        else:
            source = f"{source}; no fair value filed either, so the price is not adjusted"
    return WarrantAdjustment(count, as_of, _first(latest, SHARES), value, source, price)


def _first(rows: pd.DataFrame, names: tuple[str, ...]) -> float | None:
    """The first of `names` with a value in `rows`."""
    for name in names:
        values = rows.loc[rows["tag_renamed"] == name, "value"]
        if len(values):
            return float(values.iloc[-1])
    return None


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

    def describe_dividend(self, year: int) -> str:
        per_share = self.value(DIVIDENDS_PER_SHARE, "IS", year)
        if per_share:
            return f"FY{year} dividends per share: {per_share:,.2f}"
        paid = self.value(DIVIDENDS_PAID, "CF", year)
        if paid:
            return f"FY{year} dividends paid: {_usd(paid)}"
        return f"FY{year}: no dividend reported"


# --- Criteria ---------------------------------------------------------------------------------------


def _at_least(number, rule, value, minimum, label, fmt) -> Criterion:
    benchmark = f"at least {fmt(minimum)}"
    if value is None:
        return Criterion(number, rule, benchmark, f"{label}: not reported", Outcome.UNKNOWN)
    return Criterion(number, rule, benchmark, f"{label}: {fmt(value)}", _outcome(value >= minimum))


UNCLASSIFIED = "Unclassified balance sheet (no current assets or liabilities; usual for homebuilders, REITs, banks)"


def _ratio_at_least(number, rule, current_assets, current_liabilities, multiple, unclassified=False) -> Criterion:
    benchmark = f"at least {multiple} x current liabilities"
    if current_liabilities is not None:
        benchmark += f" ({_usd(current_liabilities)}) = {_usd(multiple * current_liabilities)}"
    if unclassified:
        return Criterion(number, rule, benchmark, UNCLASSIFIED, Outcome.NOT_APPLICABLE)
    if current_assets is None or current_liabilities is None:
        return Criterion(number, rule, benchmark, "Current assets or liabilities not reported", Outcome.UNKNOWN)
    return Criterion(number, rule, benchmark, f"current assets {_usd(current_assets)}",
                     _outcome(current_assets >= multiple * current_liabilities))


def _debt_within(number, rule, debt, net_current_assets, multiple, unclassified=False) -> Criterion:
    benchmark = f"at most {multiple} x net current assets"
    if net_current_assets is not None:
        benchmark += f" ({_usd(net_current_assets)}) = {_usd(multiple * net_current_assets)}"
    if unclassified:
        observed = UNCLASSIFIED if debt is None else f"long-term debt {_usd(debt)}; {UNCLASSIFIED}"
        return Criterion(number, rule, benchmark, observed, Outcome.NOT_APPLICABLE)
    if debt is None or net_current_assets is None:
        return Criterion(number, rule, benchmark, "Debt or net current assets not reported", Outcome.UNKNOWN)
    return Criterion(number, rule, benchmark, f"long-term debt {_usd(debt)}",
                     _outcome(debt <= multiple * net_current_assets))


def _every_year(number, rule, values: dict[int, float], t: int, span: int,
                passes: Callable[[float], bool]) -> Criterion:
    """`passes` must hold in each of the `span` years ending at t. Years with no value are unknown."""
    window = range(t - span + 1, t + 1)
    benchmark = f"all {span} fiscal years {window[0]}-{t}"
    failing = [y for y in window if y in values and not passes(values[y])]
    missing = [y for y in window if y not in values]
    if failing:
        return Criterion(number, rule, benchmark, f"Not met in FY{', FY'.join(map(str, failing))}", Outcome.FAIL)
    if missing:
        reported = span - len(missing)
        return Criterion(number, rule, benchmark, f"Met in all {reported} reported years; {len(missing)} of {span} years not loaded or not reported", Outcome.UNKNOWN)
    return Criterion(number, rule, benchmark, f"Met in every year FY{window[0]}-FY{t}", Outcome.PASS)


def _dividend_record(listing: ListingHistory | None, sec_dividends: dict[int, float], t: int) -> Criterion:
    """Criterion 4 on Yahoo's dividend record (calendar years t-19 .. t), else on SEC's fiscal years.

    Choice: a ticker that started trading after the window began fails, since it cannot have a
    20-year public dividend record; unless Yahoo's first date is only where its records begin (1962).
    """
    rule = "Dividends paid in each of the past 20 years"
    if listing is None:
        criterion = _every_year("4", rule, sec_dividends, t, 20, lambda v: v > 0)
        return Criterion("4", rule, criterion.benchmark, criterion.observed + " (SEC data, which starts in 2009)", criterion.outcome)
    window = range(t - 19, t + 1)
    benchmark = f"all 20 calendar years {window[0]}-{t}"
    unpaid = [y for y in window if listing.dividends_by_year.get(y) == 0.0]
    if unpaid:
        return Criterion("4", rule, benchmark, f"No dividend in {_years(unpaid)} (Yahoo Finance)", Outcome.FAIL)
    missing = [y for y in window if y not in listing.dividends_by_year]
    if missing and not listing.records_start_before_listing and listing.first_trade_date.year > window[0]:
        return Criterion("4", rule, benchmark, f"Trading only since {listing.first_trade_date} (Yahoo Finance); "
                                               "no 20-year record is possible", Outcome.FAIL)
    if missing:
        return Criterion("4", rule, benchmark, f"Paid every year on record; no Yahoo record for {_years(missing)}", Outcome.UNKNOWN)
    return Criterion("4", rule, benchmark, f"Paid in every calendar year {window[0]}-{t} (Yahoo Finance)", Outcome.PASS)


def _years(years: list[int]) -> str:
    """[2003, 2004, 2005, 2009] -> '2003-2005, 2009'."""
    spans, start = [], years[0]
    for previous, year in zip(years, years[1:] + [None]):
        if year != previous + 1:
            spans.append(str(start) if start == previous else f"{start}-{previous}")
            start = year
    return ", ".join(spans)


def _eps_windows(eps: dict[int, float], t: int) -> tuple[float | None, float | None]:
    """Median EPS of FY t-9 .. t-7 and of FY t-2 .. t; None where a year is missing."""
    return _median([eps.get(y) for y in (t - 9, t - 8, t - 7)]), _median([eps.get(y) for y in (t - 2, t - 1, t)])


def _eps_growth(eps: dict[int, float], t: int) -> Criterion:
    rule = "EPS up at least one-third over 10 years (3-year medians at start and end)"
    start, end = _eps_windows(eps, t)
    benchmark = f"FY{t - 2}-{t} median at least 4/3 x FY{t - 9}-{t - 7} median"
    if start is None or end is None:
        return Criterion("5", rule, benchmark, f"Needs EPS for FY{t - 9}-FY{t - 7} and FY{t - 2}-FY{t}", Outcome.UNKNOWN)
    if start > 0:
        benchmark += f" ({_num(start)}) = {_num(start * 4 / 3)}"
    observed = f"median EPS {_num(start)} (FY{t - 9}-{t - 7}) -> {_num(end)} (FY{t - 2}-{t})"
    if start <= 0:
        return Criterion("5", rule, benchmark, observed + "; growth from a non-positive base is not measurable", Outcome.FAIL)
    return Criterion("5", rule, benchmark, observed, _outcome(end >= start * 4 / 3))


def _current_dividend(annual: AnnualFigures, t: int) -> Criterion:
    rule = "Some current dividend"
    benchmark = f"any dividend in FY{t}"
    dividends = annual.dividends_by_year()
    if t not in dividends:
        return Criterion("3", rule, benchmark, f"No FY{t} income or cash flow statement loaded", Outcome.UNKNOWN)
    return Criterion("3", rule, benchmark, annual.describe_dividend(t), _outcome(dividends[t] > 0))


def _eps_above_four_years_ago(eps: dict[int, float], t: int) -> Criterion:
    rule = "Last year's EPS above EPS four years earlier"
    now, then = eps.get(t), eps.get(t - 4)
    benchmark = f"above FY{t - 4} EPS" + ("" if then is None else f" ({_num(then)})")
    if now is None or then is None:
        return Criterion("4", rule, benchmark, f"Needs EPS for FY{t - 4} and FY{t}", Outcome.UNKNOWN)
    return Criterion("4", rule, benchmark, f"FY{t} EPS {_num(now)}", _outcome(now > then))


def _positive(number, rule, intrinsic_value, eps3, per_share_book) -> Criterion:
    benchmark = "above 0"
    if eps3 is None or per_share_book is None:
        return Criterion(number, rule, benchmark, "Needs 3 years of EPS and a book value per share", Outcome.UNKNOWN)
    if intrinsic_value is None:
        return Criterion(number, rule, benchmark, f"3-year avg EPS {_num(eps3)}, book per share {_num(per_share_book)}: not both positive", Outcome.FAIL)
    return Criterion(number, rule, benchmark, _num(intrinsic_value), Outcome.PASS)


def _price_at_most(number, rule, price, base, multiple, base_label) -> Criterion:
    return _price_test(number, rule, price, base, multiple, base_label, "at most", lambda p, limit: p <= limit)


def _price_below(number, rule, price, base, multiple, base_label) -> Criterion:
    return _price_test(number, rule, price, base, multiple, base_label, "under", lambda p, limit: p < limit)


def _price_at_most_graham_number(price, graham_number, eps3, book_per_share) -> Criterion:
    """6x7. With 3-year EPS or book value not positive there is no Graham Number, and no price meets it."""
    rule = "P/E x P/B at most 22.5 (price at most the Graham Number)"
    if graham_number is None and eps3 is not None and book_per_share is not None:
        return Criterion("6x7", rule, "at most the Graham Number",
                         f"No Graham Number: 3-year avg EPS {_num(eps3)}, book per share {_num(book_per_share)} "
                         "not both positive", Outcome.FAIL)
    return _price_at_most("6x7", rule, price, graham_number, 1, "Graham Number")


def _growth_formula(eps: dict[int, float], t: int, aaa_yield: AaaYieldLookup | None,
                    price: float | None) -> GrowthValue:
    """Graham's growth formula (module docstring), or why it cannot be computed."""
    eps3 = _average([eps.get(y) for y in (t - 2, t - 1, t)])

    def none(reason: str, growth: str = "") -> GrowthValue:
        return GrowthValue(None, reason, growth, price)

    if eps3 is None:
        return none(f"Needs EPS for FY{t - 2}-FY{t}.")
    if eps3 <= 0:
        return none(f"3-year average EPS is {_num(eps3)}; the formula needs positive earnings.")
    rate, how = _past_growth(eps, t)
    if rate is None:
        return none(how)
    growth = f"{rate:.2%} a year = {how}"
    if aaa_yield is None:
        return none("No Aaa bond yield on this server.", growth)
    try:
        bond_yield, day = aaa_yield()
    except AnalysisError as exc:
        return none(str(exc), growth)
    g, y = round(rate * 100, 2), round(bond_yield * 100, 2)
    value = round(eps3 * (8.5 + 2 * g) * AAA_YIELD_1962 / y, 2)
    formula = (f"{_num(eps3)} (3-year avg EPS) x (8.5 + 2 x {g:g} (growth, %)) x {AAA_YIELD_1962} / "
               f"{y:g} (Moody's Aaa yield, %, {day})")
    return GrowthValue(value, formula, growth, price)


def _margin_of_safety(eps: dict[int, float], t: int, aaa_yield: AaaYieldLookup | None, price: float | None,
                      basis: str) -> MarginOfSafety:
    """Graham's margin of safety (module docstring) on the chosen earning power, or why it cannot be measured."""
    if basis not in EARNING_POWER_WINDOWS:
        raise AnalysisError(f"Margin-of-safety basis must be one of {', '.join(EARNING_POWER_WINDOWS)}, got {basis!r}.")
    span, fewest = EARNING_POWER_WINDOWS[basis]
    reported = [y for y in range(t - span + 1, t + 1) if y in eps]
    described = f"average EPS, FY{reported[0]}-FY{reported[-1]} ({len(reported)} years)" if reported else "average EPS"
    earning_power = _average([eps[y] for y in reported]) if len(reported) >= fewest else None
    bond_yield, bond_date, reason = None, None, ""
    if earning_power is None:
        reason = (f"Earning power needs EPS for at least {fewest} of the fiscal years FY{t - span + 1}-FY{t}; "
                  f"{len(reported)} reported.")
    elif aaa_yield is None:
        reason = "No Aaa bond yield on this server."
    else:
        problems = []
        try:
            bond_yield, bond_date = aaa_yield()      # also without a price: the target price needs only this
        except AnalysisError as exc:
            problems.append(str(exc))
        if not price:
            problems.append("No price today.")
        reason = " ".join(problems)
    return MarginOfSafety(earning_power, described, price, bond_yield, bond_date, reason, basis)


def _past_growth(eps: dict[int, float], t: int) -> tuple[float | None, str]:
    """Annual EPS growth over the past ten years, as in criterion 5 (module docstring), held to
    GROWTH_LIMITS: (rate, how it was measured), or (None, why it cannot be)."""
    start, end = _eps_windows(eps, t)
    if start is None:
        return None, f"Growth needs EPS for FY{t - 9}-FY{t - 7}."
    if start <= 0:
        return None, f"Growth is not measurable from a non-positive base (median EPS FY{t - 9}-{t - 7} {_num(start)})."
    if end is None:
        return None, f"Growth needs EPS for FY{t - 2}-FY{t}."
    measured = round((max(end, 0) / start) ** (1 / GROWTH_SPAN_YEARS) - 1, 4)
    return held(measured, f"({_num(end)} / {_num(start)})^(1/{GROWTH_SPAN_YEARS}) - 1 "
                          f"(median EPS FY{t - 2}-{t} / FY{t - 9}-{t - 7})")


def _price_test(number, rule, price, base, multiple, base_label, comparison, within) -> Criterion:
    if base is None:
        benchmark = f"{comparison} {'' if multiple == 1 else f'{multiple} x '}{base_label}"
    else:
        limit = multiple * base
        benchmark = f"{comparison} {_num(limit)}" + ("" if multiple == 1 else f" ({multiple} x {_num(base)} {base_label})")
    if price is None or base is None:
        return Criterion(number, rule, benchmark, f"Needs a price and the {base_label}", Outcome.UNKNOWN)
    return Criterion(number, rule, benchmark, f"price {_num(price)}", _outcome(within(price, multiple * base)))


# --- Arithmetic and formatting ----------------------------------------------------------------------


def _outcome(passed: bool) -> Outcome:
    return Outcome.PASS if passed else Outcome.FAIL


def _minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _per_share(amount: float | None, shares: float | None) -> float | None:
    return None if amount is None or not shares else amount / shares


def _average(values: list[float | None]) -> float | None:
    """Mean, or None if any value is missing."""
    if any(v is None for v in values):
        return None
    return sum(values) / len(values)


def _median(values: list[float | None]) -> float | None:
    """Median, or None if any value is missing."""
    if any(v is None for v in values):
        return None
    return statistics.median(values)


def _sqrt_of_product(constant: float, eps3: float | None, book: float | None) -> float | None:
    """sqrt(constant x eps3 x book), or None unless both are positive."""
    if eps3 is None or book is None or eps3 <= 0 or book <= 0:
        return None
    return math.sqrt(constant * eps3 * book)


def _usd(amount: float) -> str:
    for size, suffix in ((1e9, "B"), (1e6, "M")):
        if abs(amount) >= size:
            return f"${amount / size:,.2f}{suffix}"
    return f"${amount:,.0f}"


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.2f}"
