"""Buffettology model (Mary Buffett and David Clark, Buffettology, 1997): a company's equity treated as a bond whose
coupon is its return on equity. The earnings it keeps earn that return again, so they grow; the owner receives the
dividends along the way and sells at a past P/E at the end. The method, step by step (names match the code below):

  1. Fiscal-year (10-K) figures up to the period end, the last fiscal year t with net income and up to nine before
     it: every year with net income and an equity at its start (the year before's year-end equity). A year that
     starts with zero or negative equity (buybacks or losses) has no return on it: the record starts after the last
     such year (warned), and the company is refused when that is year t. Under 3 years left is warned, not refused.

  2. Return on equity, pooled over those years, so one odd year cannot swing it:
         roe = sum(net_income[y]) / sum(equity[y - 1])
     Net income is what is left for the common shares: the filed figure, else net income less preferred dividends.

  3. Payout, the share of earnings paid out as dividends, in the last fiscal year; a typed `payout` as given:
         payout = dividends_per_share[t] / eps[t]                     when dividends per share are filed
         payout = dividends_paid[t] / net_income[t]                    else (share-class companies file none)
     Dividends paid can include preferred ones, so they are set against all net income (C: a little high).
     After a loss that year, or when the payout is over 100% on an EPS over 25% below eps[1] (CVS FY2025: a real
     dividend on a one-off low EPS), the payout pooled over the years of step 1 (sums of the same figures) instead.
     Warned when eps[1] x payout is over 25% from the dividend paid in year t. A year
     with no dividend line counts as none paid. A dividend per share that gives about a quarter of the payout
     of the dividends paid is one quarter's, filed as the year's (Visa), and is not used.

  4. Growth: what is kept, earning the return on equity, held between 0% and 20%; a typed `growth` as given:
         growth = roe x (1 - payout)
     No company compounds at such a rate for long, so it holds through year `growth_years` (default 5), then slides in
     equal steps to `final_growth` (default 4%) in the last year; a rate at or below that stays as it is. With
     `growth_years` at or over `years` it never slides (the classic spreadsheet):
         growth[y] = growth                                                                    for y = 2 .. growth_years
         growth[y] = growth - (growth - final_growth) x (y - growth_years) / (years - growth_years)      after that

  5. Project EPS from what today's equity earns at that return, so one odd last year does not set the start;
     equity and diluted shares are the period end's (its 10-Q or 10-K). Dividends at the payout:
         eps[1] = roe x equity / shares
         eps[y] = eps[y - 1] x (1 + growth[y])   for y = 2 .. years,     dividend[y] = eps[y] x payout
     When the return is over 40% and that gives over twice last year's EPS (a profit), eps[1] is last year's EPS
     instead: a return measured on equity barely above zero means nothing on today's (HD: 477%). Warned when eps[1]
     is far from the last fiscal year's EPS: a one-off year, or a company in decline that the record flatters.

  6. The sale at the end: eps[years] x a P/E. Past P/Es are each fiscal year's end price / that year's EPS over the
     last ten years, whatever their equity (loss years skipped); the low, median and high are three scenarios, none
     over `max_pe`, left blank the industry's limit (services/industry.pe_limit: software 35, banks 13; by then growth
     has slowed, and a high past P/E paid for growth that is behind it). Scenarios the limit makes the same are shown
     once. A typed `exit_pe` (your fair multiple) is the only scenario instead, and has no limit.
         exit_price = eps[years] x pe

  7. The most to pay for the return the investor expects each year until the sale, `discount` (default 12%):
     dividends and sale discounted back,
         value = sum(dividend[y] / (1 + discount)^y) + exit_price / (1 + discount)^years
     The headline value is the median P/E's (or your multiple's).

  8. The yearly return at the period-end price: the rate at which the dividends and the sale are worth that price
     (Excel's RATE; services/returns.py). Pages and the bot compute it at today's price from `dividends` and
     each scenario's `exit_price`.

  9. What a price assumes: the steady growth of EPS from year 1 on at which step 7's headline value equals it
     (`projection`; services/returns.growth_needed), beside the steady growth that gives that value.

Per share throughout; later buybacks are not projected. No taxes. Every amount is rounded to cents and each
measured rate (return on equity, payout, growth, P/E to cents) to 0.01%, at the points listed, so results can be
reproduced by hand from the step table; typed rates are used as given.
"""

from collections.abc import Mapping, Sequence
from statistics import median

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.valuation import (PERCENT, SHARES_MILLIONS, USD_MILLIONS, Caution, Projection, Scenario, Step,
                                       ValuationResult)
from draupnir.services.figures import (DILUTED_SHARES, DIVIDENDS_PAID, DIVIDENDS_PER_SHARE, EPS, EQUITY, NET_INCOME,
                                      NET_INCOME_COMMON, PREFERRED_DIVIDENDS, SHARES, AnnualFigures, period_end)
from draupnir.services.growth import held
from draupnir.services.lookups import CapmLookup, ConsensusLookup, PriceLookup
from draupnir.services.returns import present_value, return_with_sale
from draupnir.services.valuation.base import (ValuationModel, dollars, growth_step, limited_from,
                                             millions as _m, past_eps_growth, sale_pe_limit, sale_pe_step, whole_years)
from draupnir.utils.helpers import cents, parse_data_date

HISTORY_YEARS = 10          # fiscal years looked back on, the last included
FEW_YEARS = 3               # a shorter record than this says little (warned)
FEW_PE_YEARS = 5            # fewer past P/Es than this: the range is thin (warned)
HIGH_ROE = 0.40             # above this, buybacks or write-downs have likely shrunk equity, or profits are unusual (warned)
EPS_OFF_LAST_YEAR = 0.25    # the starting EPS this far from last year's EPS (warned)
MOST_OVER_LAST_YEAR = 2     # with a high ROE, a starting EPS over this many times last year's is not used
DIVIDEND_OFF_LAST_YEAR = 0.25   # the first projected dividend this far from last year's (warned)
PAYOUT_OFF_RECORD = 0.20    # last year's payout this many points from the record's (warned)
QUARTERLY_DIVIDEND = (0.2, 0.3)     # a per-share payout this part of the dividends-paid one: a quarter's dividend
COMMON_OFF_EPS = 0.10       # net income for common this far from diluted EPS x shares: not the same filing's
SHARES_OFF_COVER = 0.25     # diluted shares this far from the shares outstanding count another share class
PE_OFF_MEDIAN = 2           # a past P/E over twice the median: that year's earnings were a one-off (warned)
REQUIRED_RETURN = 0.12


class BuffettModel(ValuationModel):
    name = "buffett"
    label = "Buffettology"
    blank = {"exit_pe": "past P/E range", "max_pe": "industry's", "growth": "ROE x share kept", "payout": "last fiscal year's"}

    def default_params(self) -> dict[str, float | None]:
        return {
            "years": 15,                    # holding period
            "discount": REQUIRED_RETURN,    # required annual return
            "exit_pe": None,                # P/E at the sale; None = the past low / median / high
            "max_pe": None,                 # highest past P/E to sell at; None = the industry's
            "growth": None,                 # annual EPS growth; None = ROE x (1 - payout)
            "growth_years": 5,              # growth holds through this year, then slides to final_growth
            "final_growth": 0.04,           # growth in the last year
            "payout": None,                 # share of EPS paid out; None = the last fiscal year's
        }

    def calculate(
        self,
        ticker: str,
        fiscal_period: str,
        financials: pd.DataFrame,
        price: PriceLookup,
        params: Mapping[str, float | None],
        consensus: ConsensusLookup | None = None,
        capm: CapmLookup | None = None,
        sic: int | None = None,
    ) -> ValuationResult:
        years = whole_years(params, "years")
        if years < 1:
            raise AnalysisError("Hold for at least one year.")
        discount = params["discount"]
        if discount <= -1:
            raise AnalysisError(f"discount must be above -1 (-100%), got {discount}.")
        if params["growth"] is not None and params["growth"] <= -1:
            raise AnalysisError(f"growth must be above -1 (-100%), got {params['growth']}.")
        growth_years = whole_years(params, "growth_years")
        if growth_years < 0:
            raise AnalysisError("growth_years cannot be negative.")
        final_growth = params["final_growth"]
        if final_growth <= -1:
            raise AnalysisError(f"final_growth must be above -1 (-100%), got {final_growth}.")
        if params["payout"] is not None and params["payout"] < 0:
            raise AnalysisError(f"payout must be zero or more, got {params['payout']}.")
        exit_pe = params["exit_pe"]
        if exit_pe is not None and exit_pe <= 0:
            raise AnalysisError(f"exit_pe must be positive, got {exit_pe}.")
        max_pe, max_pe_step = sale_pe_limit(params, sic)

        year, quarter = split_fiscal_period(fiscal_period)
        end = period_end(financials, year, quarter)
        found_period = f"{year}{quarter}"
        try:
            annual = AnnualFigures(financials[financials["data_date"] <= end])
        except AnalysisError:
            raise AnalysisError(f"No annual (10-K) figures loaded up to {found_period}.") from None
        price_date = parse_data_date(end)
        current_price = cents(price(ticker, price_date))
        warnings: list[Caution] = []

        # Step 1: the years used.
        net_income = annual.by_year(NET_INCOME, "IS")
        equity = annual.by_year(EQUITY, "BS")
        eps = annual.by_year(EPS, "IS")
        if not net_income:
            raise AnalysisError(f"No annual net income reported up to {found_period}. Try the DCF.")
        t = max(net_income)     # not the latest year filed: SEC marks some 10-Qs "FY", with a balance sheet only (BXP)
        window = range(t - HISTORY_YEARS + 1, t + 1)
        used = [y for y in window if y in net_income and y - 1 in equity]
        if not used:
            raise AnalysisError(f"No fiscal year to FY{t} has both net income and the equity at the start of the year, so "
                                "there is no return on equity to project.")
        negative = [y for y in used if equity[y - 1] <= 0]
        if negative:
            used = [y for y in used if y > negative[-1]]
            if not used:
                now, _ = _equity_at(financials, end, annual, t)
                last = negative[-1]
                raise AnalysisError(
                    f"Buffettology projects from the return on equity, and equity was {_usd(equity[last - 1])} at the start "
                    f"of FY{last}{', its last fiscal year' if last == t else ''} (buybacks or losses). "
                    + ("" if last == t else f"Equity at the start of FY{t} is not reported. ")
                    + f"It is {_usd(now)} at this period's end. "
                    + ("It can be valued once a full fiscal year has started from positive equity." if now > 0 else
                       "It cannot be valued this way while equity is negative.")
                    + " Asking again gives the same answer until a new 10-K; the other models do not use equity, but read "
                      "their warnings.")
            warnings.append(Caution(
                "Negative equity in the past",
                f"Equity was zero or negative at the start of FY{negative[-1]}"
                f"{' and earlier years' if len(negative) > 1 else ''} (buybacks or losses), so the return on "
                f"equity is measured only from FY{used[0]} on."
                + (" The past P/Es still include those years." if exit_pe is None else "")))
        if len(used) < FEW_YEARS:
            warnings.append(Caution(
                f"Only {len(used)} year{'s' if len(used) > 1 else ''} of record",
                f"The return on equity rests on {len(used)} fiscal year{'s' if len(used) > 1 else ''} "
                f"(FY{', FY'.join(map(str, used))}), not a record: treat this value as a rough guess."))
        span = _span(used) if len(used) == 1 else f"FY{used[0]}-FY{used[-1]}" + (f", {len(used)} years" if len(used) != used[-1] - used[0] + 1 else "")
        steps = [Step("Years used", len(used), span)]

        # Step 2: return on equity.
        common = _for_common(annual, net_income)
        income_sum, equity_sum = cents(sum(common[y] for y in used)), cents(sum(equity[y - 1] for y in used))
        roe = round(income_sum / equity_sum, 4)
        steps.append(Step("Return on equity", roe, f"{_m(income_sum)} (net income"
                                                   f"{' for common' if any(common[y] != net_income[y] for y in used) else ''}"
                                                   f") / {_m(equity_sum)} "
                                                   "(equity at the start of each year), millions", PERCENT, "return_on_equity"))
        if roe <= 0:
            raise AnalysisError(f"Net income over {span} adds up to a loss; Buffettology projects from a profit. "
                                "Try the DCF.")
        if roe > HIGH_ROE:
            warnings.append(Caution(
                f"Return on equity of {roe:.0%} is unlikely to last",
                f"Return on equity is {roe:.0%}: buybacks or write-downs have shrunk equity, or profits "
                "have been unusually high. Either way it is unlikely to last, and so is the growth it implies."))

        # Step 3: payout (set against the earnings step 5 starts from).
        equity_now, equity_from = _equity_at(financials, end, annual, t)
        if equity_now <= 0:
            raise AnalysisError(f"Equity is {_usd(equity_now)} ({equity_from}; buybacks or losses), and Buffettology "
                                "projects what equity earns: it cannot value a company while that is zero or negative. The "
                                "other models do not use equity, but read their warnings.")
        shares, shares_from = _diluted_shares(financials, end)
        start = cents(roe * equity_now / shares)
        if start <= 0:
            raise AnalysisError("The equity per share is too small to project earnings from. Try the DCF.")
        start_formula = f"{roe} (return on equity) x {_m(equity_now)} (equity) / {_m(shares)} (shares), millions"
        if roe > HIGH_ROE and cents(eps.get(t, 0)) > 0 and start > MOST_OVER_LAST_YEAR * eps[t]:
            warnings.append(Caution(
                f"Starts from FY{t}'s EPS, not the record's return",
                f"The record's return on today's equity would give an EPS of {start}, over "
                f"{MOST_OVER_LAST_YEAR} times FY{t}'s {cents(eps[t])}: past equity was too small for its return "
                f"to mean much on today's. The projection starts at FY{t}'s EPS instead; its growth still rests "
                "on that return, so type a growth rate you believe."))
            start_formula = f"FY{t} EPS: {start_formula} = {start} is over {MOST_OVER_LAST_YEAR} times it"
            start = cents(eps[t])
        elif t in eps and (eps[t] <= 0 or abs(start / eps[t] - 1) > EPS_OFF_LAST_YEAR):
            warnings.append(Caution(
                f"Starting EPS is far from FY{t}'s",
                f"The projection starts at an EPS of {start} (the record's return on today's equity); "
                f"FY{t}'s was {cents(eps[t])}. Either that year was a one-off, or the business has changed and "
                f"the record {'flatters' if start > eps[t] else 'understates'} it."))
        paid_last = None
        if params["payout"] is not None:
            payout, payout_formula = params["payout"], "given"
        else:
            payout, payout_formula, paid_last = _payout(annual, t, used, net_income, eps, start, shares, warnings)
        steps.append(Step("Payout", payout, payout_formula, PERCENT, "payout"))
        if payout > 1:
            warnings.append(Caution(
                "Pays out more than it earns",
                f"The company pays out {payout:.0%} of its earnings: it keeps nothing to grow on."))

        # Step 4: growth.
        if params["growth"] is not None:
            growth, how = params["growth"], "given"
        else:
            implied = round(roe * (1 - payout), 4)
            growth, how = held(implied, f"{roe} (return on equity) x (1 - {payout}) (payout)")
            if growth != implied:
                warnings.append(Caution(
                    f"Growth held to {growth:.0%}",
                    f"Return on equity x share kept gives {implied:.2%} a year; held to {growth:.0%}."))
        rates = _growth_by_year(growth, final_growth, growth_years, years)
        steps.append(growth_step(growth, how))
        if rates and rates[-1] != growth:
            steps.append(Step(f"Growth rate, year {years}", rates[-1],
                              f"sliding from {growth} after year {growth_years} in equal steps", PERCENT, "final_growth"))

        # Step 5: EPS and dividends.
        steps += [Step("Equity", equity_now, equity_from, USD_MILLIONS),
                  Step("Shares", shares, shares_from, SHARES_MILLIONS)]
        if t in eps:
            steps.append(Step(f"EPS, FY{t}", cents(eps[t]), "10-K diluted EPS, for comparison"))
        projected, dividends = start, []
        if paid_last and abs(start * payout / paid_last - 1) > DIVIDEND_OFF_LAST_YEAR:
            warnings.append(Caution(
                f"First dividend is far from FY{t}'s",
                f"The first year's dividend is projected at ${start * payout:.2f} a share; the company paid "
                f"${paid_last:.2f} in FY{t}."))
        for y in range(1, years + 1):
            if y == 1:
                formula = start_formula
            else:
                previous, projected = projected, cents(projected * (1 + rates[y - 2]))
                formula = f"{previous} x (1 + {rates[y - 2]})"
            dividends.append(cents(projected * payout))
            steps.append(Step(f"EPS, year {y}", projected, formula, key="first_eps" if y == 1 else ""))
        steps.append(Step(f"Dividends, years 1-{years}", cents(sum(dividends)), f"each year's EPS x {payout}"))
        steps.append(Step(f"Expected yearly return, {years} year{'s' if years > 1 else ''}", discount,
                          "the discount rate" + ("" if discount != REQUIRED_RETURN else " (default)"), PERCENT, "discount"))
        dividends_value = cents(present_value(dividends, discount))
        steps.append(Step("Dividends, present value", dividends_value, f"each year's dividend / (1 + {discount})^year"))

        # Steps 6-8: the sale at each exit multiple.
        if exit_pe is not None:
            headline_pe = round(exit_pe, 2)
            multiples = [("Your exit P/E", headline_pe, "")]
            steps.append(Step("P/E at the sale", headline_pe, "your exit P/E", key="sale_pe"))
        else:
            past = _past_pes(ticker, annual, window, eps, price, steps)
            if not past:
                raise AnalysisError("No past P/E: every year in the record is a loss or has no price. "
                                    "Type an exit P/E (your fair multiple).")
            if len(past) < FEW_PE_YEARS:
                warnings.append(Caution(
                    "Few past P/Es to go by",
                    f"Only {len(past)} past P/E{'s' if len(past) > 1 else ''}: a thin range for the sale."))
            steps.append(max_pe_step)
            typical = cents(median(past))
            headline_pe = min(typical, max_pe)
            steps.append(sale_pe_step(headline_pe, typical))
            multiples = [("Median past P/E", headline_pe, limited_from(typical, max_pe))]
            if min(past) < max_pe:
                multiples.insert(0, ("Low past P/E", min(past), ""))
            if typical < max_pe:
                multiples.append(("High past P/E", min(max(past), max_pe), limited_from(max(past), max_pe)))
            elif typical > max_pe:
                warnings.append(Caution(
                    f"Sale limited to {max_pe} times earnings",
                    f"The median past P/E is {typical}; the sale is limited to {max_pe} times earnings "
                    f"({max_pe_step.formula}), as growth has slowed by then. Type a max P/E or an exit P/E to use your own."))
            if min(max(past), max_pe) > PE_OFF_MEDIAN * typical:
                warnings.append(Caution(
                    "High past P/E looks like a one-off",
                    f"The high past P/E ({max(past)}) is over {PE_OFF_MEDIAN} times the median: that year's "
                    "earnings were likely a one-off low, so read the high scenario with care."))
        steps.append(Step("Years until the sale", years, key="years"))
        scenarios = []
        for label, pe, limited in multiples:
            exit_price = cents(projected * pe)
            value = cents(dividends_value + exit_price / (1 + discount) ** years)
            period_return = return_with_sale(current_price, dividends, exit_price)
            scenarios.append(Scenario(f"{label} ({pe}{limited})", exit_price, value, period_return))
            at = label[0].lower() + label[1:]
            steps.append(Step(f"Sale in {years} years at {at}", exit_price, f"{projected} (EPS) x {pe}{limited}"))
            steps.append(Step(f"Value at {at}", value,
                              f"{dividends_value} + {exit_price} / (1 + {discount})^{years}"))
        headline = scenarios[[pe for _, pe, _ in multiples].index(headline_pe)]
        actual = f", against {dollars(eps[t])} in FY{t}" if t in eps and cents(eps[t]) != start else ""
        projection = None if years == 1 else Projection(
            "EPS", start, f"${start:,.2f} in year 1{actual}", years, years - 1, discount, payout, headline_pe,
            f"a sale at {headline_pe} times earnings", past_eps_growth=past_eps_growth(financials, end))
        return ValuationResult(self.name, ticker, found_period, price_date, current_price, headline.value,
                               tuple(steps), tuple(warnings), tuple(dividends), tuple(scenarios), projection)


def _growth_by_year(growth: float, final: float, flat_years: int, years: int) -> list[float]:
    """Step 4's growth into each of years 2 .. `years`: `growth` through year `flat_years`, then down to `final`."""
    if growth <= final or flat_years >= years:
        return [growth] * (years - 1)
    return [growth if y <= flat_years else round(growth - (growth - final) * (y - flat_years) / (years - flat_years), 4)
            for y in range(2, years + 1)]


def _usd(amount: float) -> str:
    """A company-wide amount in a sentence: "-$2,238.0 million"."""
    return f"{'-' if amount < 0 else ''}${_m(abs(amount))} million"


def _at_period_end(financials: pd.DataFrame, end: str, names: tuple[str, ...], statement: str) -> float | None:
    """The first of `names` reported for the period ending on `end`: a balance, or the quarter's figure (the year's
    when a 10-K gives no quarter's)."""
    rows = financials[(financials["stmt"] == statement) & (financials["data_date"] == end) & financials["value"].notna()
                      & financials["qtrs"].isin(["0", "4"])].sort_values("qtrs", kind="stable")
    for name in names:
        found = rows.loc[rows["tag_renamed"] == name, "value"]
        if not found.empty:
            return float(found.iloc[0])
    return None


def _for_common(annual: AnnualFigures, net_income: dict[int, float]) -> dict[int, float]:
    """Net income left for the common shares, by year: as filed, else less the preferred dividends. A filed figure
    that disagrees with diluted EPS x diluted shares is a later restatement beside the original net income (Ford
    FY2014) and is not used."""
    eps, shares = annual.by_year(EPS, "IS"), annual.by_year(DILUTED_SHARES, "IS")
    filed = {y: value for y, value in annual.by_year(NET_INCOME_COMMON, "IS").items() if y not in eps or y not in shares
             or abs(eps[y] * shares[y] - value) <= COMMON_OFF_EPS * abs(value)}
    preferred = annual.by_year(PREFERRED_DIVIDENDS, "IS")
    return {y: min(value, filed.get(y, value - abs(preferred.get(y, 0.0)))) for y, value in net_income.items()}


def _equity_at(financials: pd.DataFrame, end: str, annual: AnnualFigures, t: int) -> tuple[float, str]:
    """Equity at the period end, else at the last fiscal year end that reports one, and where it is from. The line
    the last 10-K reports comes first, so today's equity counts minority interests only when the record does."""
    names = tuple(sorted(EQUITY, key=lambda name: annual.value((name,), "BS", t) is None))
    value = _at_period_end(financials, end, names, "BS")
    if value is not None:
        return value, f"balance sheet of {parse_data_date(end)}"
    by_year = annual.by_year(EQUITY, "BS")
    year = max(by_year)
    return by_year[year], f"FY{year} balance sheet; none at the period end"


def _diluted_shares(financials: pd.DataFrame, end: str) -> tuple[float, str]:
    """Diluted shares at the period end, in the ticker's own class, and where they are from: the average diluted
    count when it agrees with the shares outstanding, else the shares outstanding."""
    diluted = _at_period_end(financials, end, DILUTED_SHARES, "IS")
    outstanding = _at_period_end(financials, end, SHARES, "BS")
    if diluted and (not outstanding or abs(diluted / outstanding - 1) <= SHARES_OFF_COVER):
        return diluted, "weighted average, diluted"
    if outstanding:
        return outstanding, "shares outstanding"
    raise AnalysisError(f"No share count reported for the period ending {parse_data_date(end)}.")


def _payout(annual: AnnualFigures, t: int, used: list[int], net_income: dict[int, float], eps: dict[int, float],
            start: float, shares: float, warnings: list[Caution]) -> tuple[float, str, float | None]:
    """Step 3's payout, its formula and the dividend per share of fiscal year t (None when none was paid): year t's
    payout, else (a loss, or over 100% on an EPS far under `start`) the record's. Warned when the two are far
    apart. Dividends filed as negative amounts (outflows) count by their size."""
    per_share = {y: abs(v) for y, v in annual.by_year(DIVIDENDS_PER_SHARE, "IS").items()}
    paid = {y: abs(v) for y, v in annual.by_year(DIVIDENDS_PAID, "CF").items()}
    low, high = QUARTERLY_DIVIDEND
    quarterly = {y for y in per_share if paid.get(y) and eps.get(y, 0) > 0 and net_income.get(y, 0) > 0
                 and low <= (per_share[y] / eps[y]) / (paid[y] / net_income[y]) <= high}
    per_share = {y: v for y, v in per_share.items() if y not in quarterly}

    paid_last = per_share.get(t) or (paid[t] / shares if paid.get(t) else None)

    record, record_formula = _record_payout(per_share, paid, used, net_income, eps)
    if not per_share.get(t) and not paid.get(t):
        latest, formula = 0.0, "no dividends paid" + ("" if record == 0 else f" in FY{t}")
    elif per_share.get(t) and eps.get(t, 0) > 0:
        latest, formula = (round(per_share[t] / eps[t], 4),
                           f"{round(per_share[t], 4)} (dividends per share) / {round(eps[t], 4)} (diluted EPS), FY{t}")
    elif paid.get(t) and net_income.get(t, 0) > 0:
        latest, formula = (round(paid[t] / net_income[t], 4),
                           f"{_m(paid[t])} (dividends paid) / {_m(net_income[t])} (net income), millions, FY{t}"
                           + ("; the dividend per share filed is one quarter's" if t in quarterly else ""))
    else:
        why = f"FY{t} has no {'diluted EPS' if net_income[t] > 0 and t not in eps else 'profit'} to measure it on"
        if record is None:
            raise AnalysisError(f"No payout can be measured: {why}, and the record has no earnings to measure it on. Type a payout.")
        return record, f"{record_formula}; {why}", paid_last
    if latest > 1 and record is not None and eps.get(t, start) < start * (1 - EPS_OFF_LAST_YEAR):
        warnings.append(Caution(
            "Last year's payout replaced by the record's",
            f"FY{t}'s payout is {latest:.0%} because its EPS ({cents(eps[t])}) was far below what the record "
            f"earns ({start}); the record's {record:.0%} is used instead. Type a payout if you expect another."))
        return record, f"{record_formula}; FY{t}'s {latest:.2%} rests on an unusually low EPS", paid_last
    if record is not None and abs(latest - record) > PAYOUT_OFF_RECORD:
        warnings.append(Caution(
            "Last year's payout is unlike the record",
            f"FY{t}'s payout is {latest:.0%}, against {record:.0%} over the record; the projection and its growth "
            "rest on the first. Type a payout if that year was unusual."))
    return latest, formula, paid_last


def _record_payout(per_share: dict[int, float], paid: dict[int, float], used: list[int], net_income: dict[int, float],
                   eps: dict[int, float]) -> tuple[float | None, str]:
    """The payout pooled over the years used, and its formula: per share when every paying year files one (over the
    years with EPS), else dividends paid over the years that report them; None when those earnings add up to a loss."""
    paying = [y for y in used if per_share.get(y) or paid.get(y)]
    if not paying:
        return 0.0, "no dividends paid"
    if all(per_share.get(y) for y in paying):
        years, dividends, earnings = [y for y in used if y in eps], per_share, eps
        names, shown = ("dividends per share", "diluted EPS"), cents
    else:      # a year that files only a per-share dividend is left out: its dividends paid are not known
        years, dividends, earnings = [y for y in used if y in paid or not per_share.get(y)], paid, net_income
        names, shown = ("dividends paid", "net income, millions"), _m
    given, total = sum(dividends.get(y, 0.0) for y in years), sum(earnings[y] for y in years)
    if total <= 0:
        return None, ""
    return (round(given / total, 4), f"{shown(given)} ({names[0]}) / {shown(total)} ({names[1]}), summed over "
                                     f"{_span(years)}")


def _span(years: list[int]) -> str:
    """"FY2016-FY2025", or each year when some are missing."""
    if len(years) == years[-1] - years[0] + 1:
        return f"FY{years[0]}-FY{years[-1]}" if len(years) > 1 else f"FY{years[0]}"
    return f"FY{', FY'.join(map(str, years))}"


def _past_pes(ticker: str, annual: AnnualFigures, years: Sequence[int], eps: dict[int, float], price: PriceLookup,
              steps: list[Step]) -> list[float]:
    """Each year's P/E at its fiscal year end (a step each), loss years and years without a price skipped."""
    ends, pes = annual.year_ends("IS"), []
    for y in years:
        if eps.get(y, 0) <= 0 or y not in ends:
            continue
        try:
            close = cents(price(ticker, parse_data_date(ends[y])))
        except AnalysisError:
            continue
        pe = cents(close / eps[y])
        pes.append(pe)
        steps.append(Step(f"FY{y} P/E", pe, f"{close} (price on {parse_data_date(ends[y])}) / {round(eps[y], 4)} (EPS)"))
    return pes

