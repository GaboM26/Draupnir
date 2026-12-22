"""A company's EPS history: quarterly diluted EPS up to a period end, yearly sums of four quarters, and
growth measured from 10-K EPS."""

from statistics import median

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.services.figures import period_end
from draupnir.utils.helpers import cents, parse_data_date

EPS_DILUTED = "EPS (Diluted)"   # income statement line, by display name (services/tag_map.csv)
GROWTH_SPAN_YEARS = 7           # centres of the three-year windows ten years apart
QUARTERS_PER_YEAR = 4
MAX_YEAR_SPAN_DAYS = 300        # first to last end date of four consecutive quarters is ~273 days
DAYS_PER_YEAR = 365.25


def read_eps_history(financials: pd.DataFrame, fiscal_period: str) -> tuple[pd.DataFrame, str, str]:
    """Quarterly diluted EPS rows up to the period end, one per quarter, newest first.

    Returns (rows, fiscal period found, period end as YYYYMMDD).
    """
    year, quarter = split_fiscal_period(fiscal_period)
    income = financials[(financials["qtrs"] == "0") & (financials["stmt"] == "IS")]
    end = period_end(income, year, quarter)
    first_row_on_end_date = income[income["data_date"] == end].iloc[0]
    found_period = f"{first_row_on_end_date['fy']}{first_row_on_end_date['fq']}"

    eps = income[(income["tag_renamed"] == EPS_DILUTED) & (income["data_date"] <= end) & income["value"].notna()]
    eps = eps.sort_values("data_date", ascending=False, kind="stable").drop_duplicates("data_date")
    if eps.empty or eps["data_date"].iloc[0] != end:
        raise AnalysisError(f"No quarterly diluted EPS loaded for {found_period}.")
    return eps.reset_index(drop=True), found_period, end


def annual_eps(quarters: pd.DataFrame, position: int, years: int) -> list[float] | None:
    """EPS of each of `years` consecutive years ending at `quarters` row `position` (newest-first rows),
    newest first, each the sum of four quarters; None unless every quarter in them is reported."""
    window = quarters.iloc[position:position + years * QUARTERS_PER_YEAR]
    if len(window) < years * QUARTERS_PER_YEAR:
        return None
    span = (parse_data_date(window["data_date"].iloc[0]) - parse_data_date(window["data_date"].iloc[-1])).days
    if span > MAX_YEAR_SPAN_DAYS + (years - 1) * DAYS_PER_YEAR:
        return None
    values = window["value"].tolist()
    return [cents(sum(values[k:k + QUARTERS_PER_YEAR])) for k in range(0, len(values), QUARTERS_PER_YEAR)]


def average(yearly: list[float]) -> float:
    return cents(sum(yearly) / len(yearly))


def measured_growth(financials: pd.DataFrame, end: str) -> tuple[float | None, str]:
    """Annual EPS growth from 10-K diluted EPS: three-year medians at both ends of the ten fiscal years
    to the latest one ending by `end`. (rate, how it was found); rate None, with the reason, when it
    cannot be measured. A fall in EPS gives a negative rate."""
    annual = financials[(financials["fq"] == "FY") & (financials["qtrs"] == "4") & (financials["stmt"] == "IS")
                        & (financials["tag_renamed"] == EPS_DILUTED) & financials["value"].notna()
                        & (financials["data_date"] <= end)]
    eps = annual.groupby(annual["fy"].astype(int))["value"].last().to_dict()
    if not eps:
        return None, "no 10-K EPS loaded"
    t = max(eps)
    early, late = range(t - 9, t - 6), range(t - 2, t + 1)
    missing = [y for y in (*early, *late) if y not in eps]
    if missing:
        return None, f"no 10-K EPS for FY{', FY'.join(map(str, missing))}"
    start_eps, end_eps = (cents(median(eps[y] for y in years)) for years in (early, late))
    if start_eps <= 0:
        return None, f"median EPS FY{t - 9}-{t - 7} is {start_eps}, not positive"
    rate = round((max(end_eps, 0) / start_eps) ** (1 / GROWTH_SPAN_YEARS) - 1, 4)
    return rate, (f"({end_eps} / {start_eps})^(1/{GROWTH_SPAN_YEARS}) - 1 "
                  f"(median 10-K EPS FY{t - 2}-{t} / FY{t - 9}-{t - 7})")
