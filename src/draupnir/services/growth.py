"""Growth rates: the limits every projected rate is held to, and analysts' expected EPS growth."""

from draupnir.models.valuation import EpsConsensus

GROWTH_LIMITS = (0.0, 0.20)     # a growth rate is held between these: high rates rarely last


def held(rate: float, how: str) -> tuple[float, str]:
    """`rate` held to GROWTH_LIMITS, and `how` saying so when it was."""
    low, high = GROWTH_LIMITS
    kept = min(max(rate, low), high)
    return kept, how if kept == rate else f"{how} = {rate}, held to {low}-{high}"


def expected_eps_growth(estimate: EpsConsensus) -> tuple[float | None, str]:
    """Analysts' expected annual EPS growth, not held to any limit: their five-year rate when they give
    one, else next fiscal year's estimate against the last reported year, annualized over the two years.
    (rate, how it was found); rate None, with the reason, when a loss makes it meaningless."""
    source = f"analysts' consensus, {estimate.analysts} analysts (Yahoo Finance)"
    if estimate.long_term_growth is not None:
        return round(estimate.long_term_growth, 4), f"{estimate.long_term_growth} (five-year EPS growth, {source})"
    if estimate.last_year_eps <= 0 or estimate.next_year_eps <= 0:
        return None, (f"analysts' EPS {estimate.last_year_eps} (last year) -> {estimate.next_year_eps} (next year) "
                      "includes a loss; no growth rate")
    rate = round((estimate.next_year_eps / estimate.last_year_eps) ** (1 / 2) - 1, 4)
    return rate, (f"({estimate.next_year_eps} (next fiscal year, estimate) / {estimate.last_year_eps} "
                  f"(last fiscal year))^(1/2) - 1 ({source})")
