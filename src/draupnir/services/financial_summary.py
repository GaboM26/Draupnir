"""Financial summary in the layout of The Intelligent Investor's chapter 18 tables ("A Comparison of
Eight Pairs of Companies"), from the latest 10-K and today's price.

Rows, in Graham's order (t = latest fiscal year loaded):
  Price (today's), number of shares of common
  Shares assuming conversion of preferred (Table 18-2, footnote a): when the 10-K reports the shares a
      conversion of preferred would add, the common is counted as if converted, and the preferred is
      then left out of capitalization, its dividends out of the earnings for common.
  Market value of common = price x shares (as converted)
  Warrants (Table 18-7): warrants outstanding, their market value (services/graham.py,
      `warrant_adjustment`), total value of common and warrants
  Debt (short- plus long-term, as on the ratios page); preferred stock, at its balance-sheet value
  Total capitalization at market = common (and warrants) + debt + preferred
  Market price of common adjusted for warrants = (common + warrants) / shares
  Book value per share of common: stockholders' equity less the preferred (unless converted)
  Sales, net income, preferred dividends, net for common (Table 18-1B: as filed, else net income less
  preferred dividends)
  Earned per share for t, t-5 and t-10; current dividend rate (dividends per share of t);
  dividends since (first year of the unbroken run of yearly dividends up to now)
Ratios:
  Price/earnings (EPS of t), price/book value, price/sales (market value of common, with warrants, over
  sales of t), dividend yield, net/sales, earnings/book value (net for
  common / common equity), current assets/liabilities, working capital/debt, interest earned (pretax
  income + interest, over interest). P/E and P/B use the warrant-adjusted price when there is one, as
  Graham's footnote b in Table 18-7; the dividend yield stays on the quoted price.
Growth in per-share earnings: EPS of t versus t-5 and versus t-10.

Preferred and warrant rows are always shown, with "none reported" when the 10-K has none, so a missing
adjustment is visible. Balance-sheet figures are those of year t, so per-share figures match the
year's share count. Choice: "dividends since" uses Yahoo's calendar-year dividend record, or SEC's
fiscal years (from 2009) when Yahoo has none.

`related_companies` ranks the companies to set beside a ticker: of Yahoo's largest companies in its
industry, closest to it in size first (market weight, compared as a ratio), as Graham paired
companies of a kind. `compare` builds the side-by-side table's columns: each ticker followed by its
related company, or by companies the user chose instead (web page and Discord bot alike).
"""

import math
from collections.abc import Callable, Sequence
from datetime import date

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial_summary import (CONSENSUS_SECTION, COUNT, GROWTH, GROWTH_SECTION, MULTIPLE, PERCENT, PRICE, RATIOS,
                                               USD, YEAR, Comparison, FinancialSummary, Figure)
from draupnir.models.graham import ListingHistory
from draupnir.models.valuation import EpsConsensus
from draupnir.services import graham, ratios
from draupnir.services.figures import (CURRENT_ASSETS, CURRENT_LIABILITIES, DIVIDENDS_PAID, DIVIDENDS_PER_SHARE, EPS, EQUITY,
                                       NET_INCOME, SALES, SHARES, AnnualFigures)
from draupnir.services.growth import expected_eps_growth

PREFERRED = ("Preferred Stock (Outstanding)", "Preferred Stock")                         # BS
PREFERRED_DIVIDENDS = ("Preferred Dividends", "Preferred Dividends Declared",
                       "Preferred Dividends And Other Adjustments")                       # IS
CONVERSION_SHARES = ("Shares From Conversion Of Preferred",)                              # IS, diluted EPS
NET_FOR_COMMON = ("Net Income Loss Available To Common Stockholders Basic",)              # IS
PRETAX_INCOME = ("Income Before Taxes",)                                                 # IS
GROWTH_YEARS = (5, 10)
NONE_REPORTED = "none reported"


def summarize(ticker: str, company_name: str, financials: pd.DataFrame, price: float, price_date: date,
              listing: ListingHistory | None = None,
              warrant_price: graham.WarrantLookup | None = None,
              consensus: EpsConsensus | str | None = None) -> FinancialSummary:
    """Graham's chapter 18 figures. `consensus` (analysts' estimates, or why there are none) adds their
    section; None leaves it out."""
    annual = AnnualFigures(financials)
    t = annual.latest_year
    notes: list[str] = []

    def bs(names: tuple[str, ...]) -> float | None:
        return annual.value(names, "BS", t)

    def income(names: tuple[str, ...]) -> float | None:
        return annual.value(names, "IS", t)

    shares = bs(SHARES)
    equity = bs(EQUITY)
    current_assets, current_liabilities = bs(CURRENT_ASSETS), bs(CURRENT_LIABILITIES)
    debt = ratios.total_debt(bs, notes) if annual.has_balance_sheet(t) else None
    sales, net_income = income(SALES), income(NET_INCOME)
    eps = annual.by_year(EPS, "IS")
    interest, pretax = income(ratios.INTEREST_EXPENSE), income(PRETAX_INCOME)
    dividend_rate = income(DIVIDENDS_PER_SHARE)
    if dividend_rate is None:
        dividend_rate = _divide(annual.value(DIVIDENDS_PAID, "CF", t), shares)

    # Preferred stock: as converted into common when the 10-K says how many shares that adds.
    preferred = _reported(bs(PREFERRED))
    preferred_dividends = _reported(income(PREFERRED_DIVIDENDS))
    conversion_shares = _reported(income(CONVERSION_SHARES))
    converted = conversion_shares is not None and shares is not None
    common_shares = shares + conversion_shares if converted else shares
    if converted:
        net_for_common = net_income                     # converted preferred draws no dividend
        common_equity = equity                          # its capital becomes the common's
        preferred_note = "assumed converted into common"
    else:
        net_for_common = income(NET_FOR_COMMON)
        if net_for_common is None:
            net_for_common = _minus(net_income, preferred_dividends or 0.0)
        common_equity = _minus(equity, preferred or 0.0)
        preferred_note = "" if preferred is not None else NONE_REPORTED
    capital_preferred = 0.0 if converted else (preferred or 0.0)

    # Warrants.
    market_value = None if common_shares is None else price * common_shares
    warrants = graham.warrant_adjustment(ticker, financials, price, warrant_price) if warrant_price else None
    warrant_value = None if warrants is None else warrants.value
    if warrants is not None:
        notes.append(f"{warrants.warrants:,.0f} warrants outstanding ({warrants.as_of}); "
                     + (f"value: {warrants.source}." if warrant_value is not None else f"not valued: {warrants.source}."))
    common_and_warrants = None if market_value is None else market_value + (warrant_value or 0.0)
    adjusted_price = None if warrant_value is None else _divide(common_and_warrants, common_shares)
    judged_price = adjusted_price or price
    no_warrants = NONE_REPORTED if warrants is None else ("not valued" if warrant_value is None else "")

    capitalization = None if common_and_warrants is None or debt is None else (
        common_and_warrants + debt + capital_preferred)
    book_per_share = _divide(common_equity, common_shares)
    since, since_note = _dividends_since(listing, annual.dividends_by_year())
    adjusted_note = "on the price adjusted for warrants" if adjusted_price is not None else ""

    figures = [
        Figure("price", "Price", price, PRICE, note=str(price_date)),
        Figure("shares", "Number of shares of common", shares, COUNT, note=f"FY{t}"),
        Figure("shares_converted", "Shares assuming conversion of preferred", common_shares if converted else None,
               COUNT, note="" if converted else "no convertible preferred reported"),
        Figure("market_value", "Market value of common", market_value, USD,
               note="assuming conversion of preferred" if converted else ""),
        Figure("warrant_count", "Warrants outstanding", None if warrants is None else warrants.warrants, COUNT,
               note=NONE_REPORTED if warrants is None else str(warrants.as_of)),
        Figure("warrants", "Add market value of warrants", warrant_value, USD, note=no_warrants),
        Figure("common_and_warrants", "Total value of common and warrants",
               common_and_warrants if warrant_value is not None else None, USD, note=no_warrants),
        Figure("debt", "Debt", debt, USD),
        Figure("preferred", "Preferred stock", None if converted else preferred, USD, note=preferred_note),
        Figure("capitalization", "Total capitalization at market", capitalization, USD),
        Figure("adjusted_price", "Market price of common adjusted for warrants", adjusted_price, PRICE,
               note=no_warrants),
        Figure("book_per_share", "Book value per share of common", book_per_share, PRICE,
               note="equity less preferred" if preferred is not None and not converted else ""),
        Figure("sales", "Sales", sales, USD, note=f"FY{t}"),
        Figure("net_income", "Net income", net_income, USD, note=f"FY{t}"),
        Figure("preferred_dividends", "Preferred dividends", None if converted else preferred_dividends, USD,
               note=preferred_note if converted or preferred_dividends is None else ""),
        Figure("net_for_common", "Net for common", net_for_common, USD, note=f"FY{t}"),
        *(Figure(f"eps_{back}", "Earned per share" + (f", {back} years earlier" if back else ", latest year"),
                 eps.get(t - back), PRICE, note=f"FY{t - back}") for back in (0, *GROWTH_YEARS)),
        Figure("dividend_rate", "Current dividend rate", dividend_rate, PRICE, note=f"FY{t}"),
        Figure("dividends_since", "Dividends since", since, YEAR, note=since_note),
        Figure("pe", "Price/earnings", _positive_base(judged_price, eps.get(t)), MULTIPLE, RATIOS,
               note=adjusted_note if (eps.get(t) or 0) > 0 else "deficit"),
        Figure("pb", "Price/book value", _positive_base(judged_price, book_per_share), PERCENT, RATIOS,
               note=adjusted_note if (book_per_share or 0) > 0 else "negative book value"),
        Figure("ps", "Price/sales", _positive_base(common_and_warrants, sales), MULTIPLE, RATIOS,
               note=(adjusted_note if (sales or 0) > 0 else "no sales reported")),
        Figure("yield", "Dividend yield", _divide(dividend_rate, price), PERCENT, RATIOS),
        Figure("net_sales", "Net/sales", _divide(net_income, sales), PERCENT, RATIOS),
        Figure("earnings_book", "Earnings/book value", _positive_base(net_for_common, common_equity), PERCENT, RATIOS,
               note="" if (common_equity or 0) > 0 else "negative book value"),
        Figure("current_ratio", "Current assets/liabilities", _divide(current_assets, current_liabilities), MULTIPLE,
               RATIOS, note="" if current_assets or current_liabilities else "unclassified balance sheet"),
        Figure("working_capital_debt", "Working capital/debt",
               None if debt == 0 else _divide(_minus(current_assets, current_liabilities), debt), MULTIPLE, RATIOS,
               note="no debt" if debt == 0 else ""),
        Figure("interest_earned", "Interest earned (before tax)",
               _divide(_add(pretax, interest), interest) if interest else None, MULTIPLE, RATIOS,
               note="" if interest else "not reported"),
        *(Figure(f"growth_{back}", f"FY{t} versus FY{t - back}", _growth(eps.get(t), eps.get(t - back)), GROWTH,
                 GROWTH_SECTION, note=_growth_note(eps.get(t), eps.get(t - back))) for back in GROWTH_YEARS),
    ]
    if consensus is not None:
        figures += consensus_figures(consensus, price)
    return FinancialSummary(ticker, company_name, t, price_date, tuple(figures), tuple(notes))


def consensus_figures(consensus: EpsConsensus | str, price: float | None) -> list[Figure]:
    """Analysts' EPS estimates, their expected growth and the forward P/E at `price`; every row empty,
    noting why, when `consensus` is the reason there are no estimates."""
    if isinstance(consensus, str):
        why = consensus
        return [Figure(key, label, None, kind, CONSENSUS_SECTION, note=why) for key, label, kind in CONSENSUS_ROWS]
    growth, how = expected_eps_growth(consensus)
    values = {
        "eps_this_year": (consensus.this_year_eps, "current FY"),
        "eps_next_year": (consensus.next_year_eps, f"next FY, {consensus.analysts} analysts"),
        "expected_growth": (growth, "a year, five-year rate" if consensus.long_term_growth is not None
                            else "a year, last FY to next FY" if growth is not None else "a loss"),
        "forward_pe": (_positive_base(price, consensus.next_year_eps), "on next FY"),
    }
    return [Figure(key, label, values[key][0], kind, CONSENSUS_SECTION, note=values[key][1])
            for key, label, kind in CONSENSUS_ROWS]


CONSENSUS_ROWS = (("eps_this_year", "EPS estimate, current year", PRICE),
                  ("eps_next_year", "EPS estimate, next year", PRICE),
                  ("expected_growth", "Expected EPS growth", PERCENT),
                  ("forward_pe", "Forward P/E", MULTIPLE))


def rows(summaries: list[FinancialSummary]) -> list[tuple[Figure, list[Figure]]]:
    """The table: (the row's first figure, for label and section; each company's figure)."""
    return [(cells[0], list(cells)) for cells in zip(*(s.figures for s in summaries))]


def related_companies(ticker: str, companies: Sequence[tuple[str, float]]) -> list[str]:
    """Of an industry's (ticker, market weight) list, the other companies, closest in size to `ticker`
    first; [] when `ticker` is not on the list."""
    weights = {t.lower(): w for t, w in companies}
    own = weights.pop(ticker.lower(), None)
    if not own:
        return []
    candidates = {t: w for t, w in weights.items() if w > 0}
    return sorted(candidates, key=lambda t: abs(math.log(candidates[t] / own)))


RELATED_TRIES = 3   # companies tried, closest in size first, until one has SEC figures


def compare(tickers: Sequence[str], chosen: Sequence[str], summary_of: Callable[[str], FinancialSummary],
            industry_companies: Callable[[str], tuple[str, Sequence[tuple[str, float]]]] | None) -> Comparison:
    """Columns for `tickers`, each followed by its related company; when `chosen` is given, those
    companies are compared instead. `summary_of` and `industry_companies` raise AnalysisError when they
    have no answer; that company is then left out and the reason listed. No industry lookup = no
    related companies."""
    tickers = [t.lower() for t in tickers]
    chosen = [c.lower() for c in chosen if c.lower() not in tickers]
    summaries: list[FinancialSummary] = []
    related_to: dict[str, str] = {}
    errors: list[str] = []
    for ticker in tickers + chosen:
        try:
            summaries.append(summary_of(ticker))
        except AnalysisError as exc:
            errors.append(f"{ticker.upper()}: {exc}")
            continue
        if ticker in chosen:
            related_to[ticker] = "chosen for comparison"
        elif not chosen and industry_companies is not None:
            try:
                summary, industry = _related(ticker, tickers + [s.ticker for s in summaries], summary_of,
                                             industry_companies)
            except AnalysisError as exc:
                errors.append(f"No related company for {ticker.upper()}: {exc}")
                continue
            summaries.append(summary)
            related_to[summary.ticker] = f"closest in size to {ticker.upper()} in {industry}"
    return Comparison(tuple(summaries), related_to, tuple(errors))


def _related(ticker: str, shown: list[str], summary_of: Callable[[str], FinancialSummary],
             industry_companies: Callable[[str], tuple[str, Sequence[tuple[str, float]]]]) -> tuple[FinancialSummary, str]:
    """(summary of the related company, industry name)."""
    industry, companies = industry_companies(ticker)
    candidates = [c.replace("-", ".") for c in related_companies(ticker, companies)]  # BRK-B -> BRK.B
    candidates = [c for c in candidates if c not in shown][:RELATED_TRIES]
    if not candidates:
        raise AnalysisError(f"{ticker.upper()} is not among the largest companies Yahoo Finance lists in {industry}.")
    skipped = []
    for candidate in candidates:
        try:
            return summary_of(candidate), industry
        except AnalysisError as exc:
            skipped.append(f"{candidate.upper()} ({exc})")
    raise AnalysisError(f"none of the closest in {industry} has SEC figures: {'; '.join(skipped)}")


def _reported(value: float | None) -> float | None:
    """A filed amount, None when absent or zero (a $0 preferred line means none outstanding)."""
    return value if value else None


def _dividends_since(listing: ListingHistory | None, sec_dividends: dict[int, float]) -> tuple[int | None, str]:
    """First year of the unbroken run of yearly dividends up to the latest year on record."""
    record = listing.dividends_by_year if listing is not None else sec_dividends
    source = "Yahoo Finance" if listing is not None else "SEC fiscal years, from 2009"
    if not record or record[max(record)] <= 0:
        return None, "none"
    year = max(record)
    while record.get(year - 1, 0.0) > 0:
        year -= 1
    if year == min(record):
        start = ("where its records begin" if listing is not None and listing.records_start_before_listing
                 else "start of its record")
        return year, f"{source}, {start}"
    return year, source


def _growth(latest: float | None, base: float | None) -> float | None:
    if latest is None or base is None or base <= 0:
        return None
    return latest / base - 1


def _growth_note(latest: float | None, base: float | None) -> str:
    if latest is None or base is None:
        return "not reported"
    return "base year deficit" if base <= 0 else ""


def _positive_base(numerator: float | None, denominator: float | None) -> float | None:
    """numerator / denominator, or None when the denominator is not positive (a deficit)."""
    return None if denominator is None or denominator <= 0 else _divide(numerator, denominator)


def _divide(numerator: float | None, denominator: float | None) -> float | None:
    return None if numerator is None or not denominator else numerator / denominator


def _add(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a + b


def _minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b

