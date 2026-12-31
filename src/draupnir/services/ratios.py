"""Key ratios for valuing a company, from its latest filing and today's price.

Figures:
  balance sheet          as of the latest period end (10-K or 10-Q)
  income / cash flow     trailing twelve months (TTM): the four quarters ending on that date
  price                  today's, so market cap = price x shares outstanding at the period end

Definitions (all TTM flows):
  Valuation
    P/E (TTM)            price / diluted EPS
    PEG                  P/E / annual EPS growth in percent; growth measured from 10-K EPS (three-year
                         medians ten years apart, services/valuation/pe.py), not forecast
    P/E (3-year avg EPS) price / average annual diluted EPS over the last 12 quarters (Graham standard only)
    P/E x P/B            the 3-year-average P/E times P/B (Graham's 22.5 rule; Graham standard only)
    P/B                  price / book value per share;  book value (net asset value) = equity
    P/tangible book      price / ((equity - goodwill - intangibles) / shares)
    EV/EBITDA            EV / (operating income + depreciation and amortization)
                         EV = market cap + total debt - cash and cash equivalents
    P/S                  market cap / revenue (price / sales per share)
    EV/Sales             EV / revenue
    FCF yield            (operating cash flow - capital expenditures) / market cap
    Dividend yield       dividends per share / price  (dividends paid / shares when no per-share line)
    Payout ratio         dividends per share / diluted EPS
  Profitability
    Gross / operating margin    gross profit, operating income over revenue
    Net / sales          net income / revenue (return on sales; Graham's "net/sales")
    ROE                  net income / equity (Graham's "earned on book value")
    ROA                  net income / total assets
  Financials (banks, insurers, brokers: the Financials sector only; ROA and ROE move here, with their own benchmarks)
    Leverage             total assets / equity; ROE = ROA x leverage
    Loan loss provision  the period's charge for expected credit losses; negative when reserves are released. The
                         filed total, else the provision for loans plus the one for unfunded commitments
    Provision / loans    loan loss provision / loans net of allowance (else before it) at the period end
  Financial health
    Current ratio        current assets / current liabilities
    Debt / equity        total debt / equity
    Net debt / EBITDA    (total debt - cash) / EBITDA
    Interest coverage    operating income / interest expense
  Market risk (when market prices are given; services/market.py)
    Beta                 covariance / variance of monthly total returns vs SPY, five years to today
    Adjusted beta        2/3 x beta + 1/3
    Cost of equity       risk-free (10-year Treasury) + adjusted beta x equity risk premium (CAPM)

Total debt = non-current long-term debt + its current portion + short-term borrowings and commercial
paper. Choice (as in the Graham rating): a filed balance sheet with no debt line counts as no debt.
A ratio whose denominator is zero or negative where that makes it meaningless (P/E on a loss,
EV/EBITDA on negative EBITDA) has no value; the reason is given instead.

Benchmarks (BENCHMARKS) come in two standards: MODERN (the default: current market references and
practitioner or rating-agency conventions) and GRAHAM (his thresholds from The Intelligent Investor,
where he set one; his P/E on 3-year average EPS and P/E x P/B appear only under it). Both are
market-wide, not industry peers: a grocer's margins or a bank's current ratio should not be read
against them. `with_industry` adds each ratio's industry median (services/peers.py) beside them.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

import pandas as pd

from draupnir.models.errors import AnalysisError
from draupnir.models.financial import split_fiscal_period
from draupnir.models.ratios import (
    MULTIPLE, NUMBER, PERCENT, PERCENT_2, USD, USD_MILLIONS, IndustryComparison, Ratio, RatioGroup, RatioReport,
)
from draupnir.models.valuation import CapmInputs
from draupnir.services import figures, graham, market
from draupnir.services.industry import FINANCIALS
from draupnir.services.eps import annual_eps, average, measured_growth, read_eps_history
from draupnir.services.figures import period_end, total_debt
from draupnir.utils.helpers import parse_data_date

# --- Which statement lines are used (display names, data/tag_map.csv); first found wins -------
REVENUE = figures.SALES                                                                  # IS
GROSS_PROFIT = ("Gross Profit",)                                                        # IS
OPERATING_INCOME = ("Operating Income",)                                                # IS
NET_INCOME = figures.NET_INCOME                                                          # IS
EPS = figures.EPS                                                                        # IS
DIVIDENDS_PER_SHARE = figures.DIVIDENDS_PER_SHARE                                        # IS
INTEREST_EXPENSE = ("Interest Expense", "Interest Expense (Nonoperating)", "Interest Expense (Operating)")  # IS
DEPRECIATION = ("Depreciation And Amortization", "Depreciation And Amortization (Without Depletion)",
                "Depreciation Amortization And Accretion")  # CF; some file the second as a part of the first
OPERATING_CASH_FLOW = ("Cash From Operating Activities",
                       "Net Cash Provided By Used In Operating Activities Continuing Operations")  # CF
DIVIDENDS_PAID = figures.DIVIDENDS_PAID                                                  # CF
CASH = ("Cash And Cash Equivalents",)                                                   # BS
CURRENT_ASSETS = figures.CURRENT_ASSETS                                                  # BS
CURRENT_LIABILITIES = figures.CURRENT_LIABILITIES                                        # BS
TOTAL_ASSETS = ("Total Assets",)                                                        # BS
EQUITY = figures.EQUITY                                                                  # BS
GOODWILL = figures.GOODWILL                                                              # BS
INTANGIBLES = figures.INTANGIBLES                                                        # BS
CREDIT_PROVISION = ("Provision For Credit Losses",)                                     # IS, the total
LOAN_PROVISION = ("Provision For Loan Losses", "Provision For Credit Losses (Loans Only)")  # IS, a part of it
COMMITMENTS_PROVISION = ("Provision For Unfunded Commitments",)                         # IS, the rest
NET_LOANS = ("Loans, Net Of Allowance", "Notes Receivable Net")                         # BS
GROSS_LOANS = ("Loans, Before Allowance",)                                              # BS
SHARES = figures.SHARES                                                                  # BS

TTM_QUARTERS = 4
MAX_YEAR_SPAN_DAYS = 300   # first to last end date of four consecutive quarters is ~273 days
RESTATED = 0.05            # relative: a period further than this from its quarters' sum was restated during it
AVERAGE_YEARS = 3


@dataclass(frozen=True)
class Benchmark:
    text: str                   # shown next to the value
    literature: str             # what the source says
    at_least: float | None = None
    at_most: float | None = None


MODERN, GRAHAM = "modern", "graham"
GRAHAM_ONLY = ("P/E (3-year avg EPS)", "P/E x P/B")   # Graham's own measures, shown only under his standard
NOT_GRAHAM = Benchmark("", "Not a Graham measure: he did not use it (EBITDA and EV-based multiples came "
                           "into use after him). See the modern standard.")
PEERS = "Industry-dependent; no general benchmark. Compare with peers."
NOT_GRAHAM_RISK = Benchmark("", "Not a Graham measure: he judged risk by the business (stable earnings, little "
                                "debt, the price paid), not by how much the price moves. See the modern standard.")

NOT_GRAHAM_BANK = Benchmark("", "Not a Graham measure: his tests were written for industrial companies. See the "
                                "modern standard.")

# Benchmarks by standard, then ratio name. A benchmark with no bound is a reference only (no pass/fail).
BENCHMARKS = {
    MODERN: {
        "P/E (TTM)": Benchmark("about 20x or less", "The S&P 500's trailing P/E has mostly run 15-25x since the 1990s "
                               "(long-run average since 1871 about 15-16x, Shiller's data); fast growers justify more, "
                               "which is why growth-adjusted measures such as PEG exist.", at_most=20),
        "PEG": Benchmark("at most 1.0", "Peter Lynch (One Up on Wall Street, 1989): a P/E about equal to the "
                         "growth rate is fairly priced, half of it very attractive, twice it expensive. Lynch "
                         "used expected growth; this uses past EPS growth, which may not continue.", at_most=1.0),
        "P/B": Benchmark("", "Reference: the S&P 500 has traded around 3-5x book in recent years. Book value "
                         "understates firms built on intangibles (brands, software, R&D; Lev & Gu, The End of "
                         "Accounting, 2016), so P/B matters most for banks and asset-heavy companies."),
        "P/tangible book": Benchmark("", "Used mainly for banks, where 1-2x tangible book is the usual range; "
                                     "little meaning for asset-light companies."),
        "EV/EBITDA": Benchmark("about 10x or less", "Practitioner rule of thumb for a mature business; the US "
                               "market-wide average has mostly run in the low-to-mid teens (Damodaran's annual "
                               "data sets), and sectors differ widely.", at_most=10),
        "P/S": Benchmark("", "Reference: the S&P 500 has traded around 2.5-3x sales in recent years, about 1.5x "
                         "on average since 2000. Ken Fisher (Super Stocks, 1984) favoured under 0.75x and avoided "
                         "large companies above 1.5x. It follows the industry's margins (software high, retail "
                         "low), so compare with peers; it works where P/E fails, on losses."),
        "EV/Sales": Benchmark("", PEERS + " It moves with the industry's margins."),
        "FCF yield": Benchmark("at least 5%", "Practitioner rule of thumb: a free cash flow yield above about 5%, "
                               "well over long-term Treasury yields, is commonly read as attractive.", at_least=0.05),
        "Dividend yield": Benchmark("", "Reference: the S&P 500 has yielded about 1.5-2% in recent years; many "
                                    "companies now return cash through buybacks instead."),
        "Payout ratio": Benchmark("at most 75%", "Rule of thumb: above about 75% of earnings leaves little cushion "
                                  "for a bad year (utilities and REITs, which pay out most of their earnings, "
                                  "excepted).", at_most=0.75),
        "Gross margin": Benchmark("", PEERS),
        "Operating margin": Benchmark("", PEERS),
        "Net / sales": Benchmark("about 10%", "About 10% is the S&P 500's aggregate net margin in recent years. "
                                 "Varies widely by industry (retail low, software high).", at_least=0.10),
        "ROE": Benchmark("at least 15%", "Common quality bar: ROE of 15% or more, without "
                                          "heavy debt (Buffett's letters). Buybacks shrink equity and inflate ROE, "
                                          "so read it with debt / equity.", at_least=0.15),
        "ROA": Benchmark("at least 5%", "Rule of thumb for non-financial companies; banks typically earn about "
                         "1% on assets.", at_least=0.05),
        "Current ratio": Benchmark("at least 1.0x", "Current assets should cover current liabilities; 1.0-2.0x "
                                   "is the usual healthy range. Firms with fast-turning inventory (Apple, Walmart) "
                                   "run below 1.0 safely; not meaningful for banks and insurers.", at_least=1.0),
        "Debt / equity": Benchmark("at most 1.0x", "Conventional ceiling: debt no larger than equity. Buybacks "
                                   "can shrink equity until this overstates risk; net debt / EBITDA is the "
                                   "lenders' measure.", at_most=1.0),
        "Net debt / EBITDA": Benchmark("at most 3x", "Credit-analysis convention: under about 3x is typical of "
                                       "investment-grade borrowers.", at_most=3.0),
        "Beta": Benchmark("", "Reference: 1.0 moves with the market; above 1 swings more (NVDA about 2), below 1 "
                          "less (staples and utilities often 0.3-0.6). It measures only market-wide risk (Sharpe, "
                          "1964), not risks of the company's own."),
        "Adjusted beta": Benchmark("", "Measured betas drift toward 1 over time (Blume, 1971); Bloomberg reports "
                                   "2/3 x raw + 1/3. This is the beta the DCF's discount rate uses."),
        "Cost of equity (CAPM)": Benchmark("", "The return shareholders require: risk-free rate + adjusted beta x "
                                           "equity risk premium (5%, Kroll's recommendation; Damodaran's implied "
                                           "premium ran about 4.2% in 2026, surveys of practitioners about 5.5%). "
                                           "The DCF's default discount rate."),
        "Interest coverage": Benchmark("at least 3x", "Damodaran's synthetic-rating tables put large companies "
                                       "covering interest less than about 3 times below investment grade; above "
                                       "about 8x rates AAA-like.", at_least=3.0),
    },
    GRAHAM: {
        "P/E (TTM)": Benchmark("", "Graham judged P/E on average earnings, not one year's: see the next line."),
        "PEG": Benchmark("", "Not a Graham measure, but his growth-stock formula makes the same link: a P/E of "
                         "8.5 + 2 x the growth rate (in percent) is fair, and he warned that high growth rates "
                         "rarely last (The Intelligent Investor, ch. 11)."),
        "P/E (3-year avg EPS)": Benchmark("at most 15x", "Defensive investor: price at most 15 times average "
                                          "earnings of the past three years (The Intelligent Investor, ch. 14); "
                                          "under 10x for the enterprising investor (ch. 15).", at_most=15),
        "P/B": Benchmark("at most 1.5x", "Defensive investor: price at most 1.5 times book value, unless a low "
                         "P/E makes up for it (next line) (ch. 14).", at_most=1.5),
        "P/E x P/B": Benchmark("at most 22.5", "Rule of thumb: P/E times P/B at most 22.5 (15 x 1.5), so a lower "
                               "P/E can justify a higher P/B; equivalent to price at most the Graham Number "
                               "(ch. 14).", at_most=22.5),
        "P/tangible book": Benchmark("at most 1.2x", "Enterprising investor: price under 120% of net tangible "
                                     "assets (ch. 15).", at_most=1.2),
        "EV/EBITDA": NOT_GRAHAM,
        "P/S": NOT_GRAHAM,
        "EV/Sales": NOT_GRAHAM,
        "FCF yield": NOT_GRAHAM,
        "Dividend yield": Benchmark("", "Graham asked for an unbroken dividend record (20 years for the defensive "
                                    "investor, ch. 14) rather than a set yield; his last screen (1976) wanted a "
                                    "yield of at least two-thirds the AAA corporate bond yield."),
        "Payout ratio": Benchmark("", "Graham favoured generous dividends, about two-thirds of earnings being "
                                  "usual in his day (ch. 19)."),
        "Gross margin": NOT_GRAHAM,
        "Operating margin": NOT_GRAHAM,
        "Net / sales": Benchmark("", "Graham compared companies on net/sales (ch. 13) without a fixed floor."),
        "ROE": Benchmark("", "Graham compared companies on earnings on book value (ch. 13) "
                                          "without a fixed floor."),
        "ROA": NOT_GRAHAM,
        "Current ratio": Benchmark("at least 2.0x", "Defensive investor: current assets at least twice current "
                                   "liabilities (ch. 14); 1.5x for the enterprising investor (ch. 15).", at_least=2.0),
        "Debt / equity": Benchmark("", "Graham's test is long-term debt at most net current assets (see the "
                                   "Graham rating), not debt / equity."),
        "Net debt / EBITDA": NOT_GRAHAM,
        "Beta": NOT_GRAHAM_RISK,
        "Adjusted beta": NOT_GRAHAM_RISK,
        "Cost of equity (CAPM)": NOT_GRAHAM_RISK,
        "Interest coverage": Benchmark("at least 7x", "Graham's minimum for industrial companies' bonds: earnings "
                                       "before interest and taxes at least 7 times interest, on a 7-year average "
                                       "(4x for utilities, 5x for railroads and retailers; ch. 11).", at_least=7.0),
    },
}


# The Financials sector's own measures, and its benchmarks where the general ones do not fit a balance sheet built on
# borrowed money. Added to the standard's benchmarks for a company in that sector.
FINANCIALS_BENCHMARKS = {
    MODERN: {
        "Leverage": Benchmark("", "Reference: large US banks run about 10-13x, investment banks higher, property "
                              "insurers about 3-5x, life insurers well above banks. Higher leverage lifts ROE and losses alike (ROE = ROA x leverage, "
                              "the DuPont identity), so compare with peers."),
        "ROA": Benchmark("at least 1%", "Long-standing bar for a well-run bank: about 1% on assets. Property "
                         "insurers and card lenders usually earn more; life insurers, with large policy reserves, less.", at_least=0.01),
        "ROE": Benchmark("at least 10%", "About a bank's cost of equity: below roughly 10% it earns less than its "
                         "shareholders require. Read it with leverage, which can lift it without better business.",
                         at_least=0.10),
        "Loan loss provision": Benchmark("", "What the year's earnings were charged for expected loan losses. It rises "
                                         "in downturns and with loan growth; negative means reserves were released."),
        "Provision / loans": Benchmark("", "Cost of risk. Reference: large diversified banks run about 0.2-0.8% in "
                                       "ordinary years, card lenders several percent. Compare with peers and with the "
                                       "bank's own past."),
    },
    GRAHAM: {name: NOT_GRAHAM_BANK for name in ("Leverage", "Loan loss provision", "Provision / loans")},
}


def compute(ticker: str, fiscal_period: str, financials: pd.DataFrame, price: float | None, price_date: date | None,
            standard: str = MODERN, warrant_price: graham.WarrantLookup | None = None,
            capm: CapmInputs | str | None = None, sector: str | None = None) -> RatioReport:
    """Ratios for `ticker` from the filing for `fiscal_period` (e.g. '2026Q3') and `price` on `price_date`,
    judged against `standard`'s benchmarks (MODERN or GRAHAM). Without a price, the ratios that need one have no value. Under GRAHAM and given `warrant_price`, a
    company with warrants outstanding is priced at Graham's warrant-adjusted price (services/graham.py,
    `warrant_adjustment`). `capm` adds the market-risk group (beta and cost of equity), or says why
    there is none when it is a reason; None leaves the group out. `sector` (services/industry.py) adds the
    Financials group for a company in that sector."""
    if standard not in BENCHMARKS:
        raise AnalysisError(f"Unknown standard {standard!r}; use {' or '.join(BENCHMARKS)}.")
    year, quarter = split_fiscal_period(fiscal_period)
    single_quarter = financials[(financials["qtrs"] == "0") & financials["value"].notna()]
    end = period_end(single_quarter, year, quarter)
    balance = _BalanceSheet(financials, end)
    flows = _Trailing(financials, end)
    notes = []
    warrants = (graham.warrant_adjustment(ticker, financials, price, warrant_price)
                if standard == GRAHAM and warrant_price is not None and price is not None else None)
    quoted_price = price
    if warrants is not None:
        price = warrants.price

    shares = balance.value(SHARES)
    equity = balance.value(EQUITY)
    cash = balance.value(CASH)
    debt = balance.total_debt(notes)
    intangibles = (balance.value(GOODWILL) or 0.0) + (balance.value(INTANGIBLES) or 0.0)
    tangible_equity = None if equity is None else equity - intangibles

    revenue = flows.value(REVENUE, "IS", ranked=True)
    operating_income = flows.value(OPERATING_INCOME, "IS")
    net_income = flows.value(NET_INCOME, "IS")
    eps = flows.value(EPS, "IS")
    depreciation = flows.value(DEPRECIATION, "CF")
    ebitda = _add(operating_income, depreciation)
    operating_cash_flow = flows.value(OPERATING_CASH_FLOW, "CF")
    capex_quarters, _ = figures.trailing_capex(single_quarter, end)
    capex = None if capex_quarters is None else sum(capex_quarters)
    free_cash_flow = None if operating_cash_flow is None or capex is None else operating_cash_flow - capex
    dividends_per_share = flows.value(DIVIDENDS_PER_SHARE, "IS")
    if dividends_per_share is None:
        dividends_per_share = _divide(flows.value(DIVIDENDS_PAID, "CF"), shares)

    eps3 = _average_eps(financials, fiscal_period)
    growth, growth_found = measured_growth(financials, end)
    market_cap = None if shares is None or price is None else price * shares
    enterprise_value = None if None in (market_cap, debt, cash) else market_cap + debt - cash
    net_debt = None if debt is None or cash is None else debt - cash
    book_per_share = _divide(equity, shares)
    tangible_book_per_share = _divide(tangible_equity, shares)

    price_in = ("price", price)
    ev_in = _input("enterprise value", enterprise_value, ("price", price), ("shares", shares), ("debt", debt), ("cash", cash))
    ebitda_in = _input("EBITDA", ebitda, ("operating income", operating_income), ("depreciation and amortization", depreciation))
    fcf_in = _input("free cash flow", free_cash_flow, ("operating cash flow", operating_cash_flow), ("capital expenditures", capex))
    net_debt_in = _input("net debt", net_debt, ("debt", debt), ("cash", cash))
    valuation = RatioGroup("Valuation", (
        _ratio("P/E (TTM)", MULTIPLE, "price / diluted EPS (TTM)", price_in, ("EPS", eps), positive=True),
        _peg(price, eps, growth, growth_found),
        _ratio("P/E (3-year avg EPS)", MULTIPLE, "price / average annual diluted EPS, last 12 quarters", price_in,
               ("3-year EPS", eps3), positive=True),
        _ratio("P/B", MULTIPLE, "price / book value per share", price_in, ("book value", book_per_share), positive=True),
        _graham_product(price, eps3, book_per_share),
        _value("Book value (NAV) / share", USD, "equity / shares outstanding", book_per_share, "equity or shares"),
        _ratio("P/tangible book", MULTIPLE, "price / tangible book value per share", price_in,
               ("tangible book value", tangible_book_per_share), positive=True),
        _ratio("EV/EBITDA", MULTIPLE, "(market cap + debt - cash) / (operating income + D&A), TTM",
               ev_in, ebitda_in, positive=True),
        _ratio("P/S", MULTIPLE, "market cap / revenue (TTM)", _input("market cap", market_cap, ("price", price), ("shares", shares)),
               ("revenue", revenue), positive=True),
        _ratio("EV/Sales", MULTIPLE, "enterprise value / revenue (TTM)", ev_in, ("revenue", revenue), positive=True),
        _ratio("FCF yield", PERCENT, "(operating cash flow - capex) / market cap, TTM",
               fcf_in, _input("market cap", market_cap, ("price", price), ("shares", shares)), positive=True),
        _ratio("Dividend yield", PERCENT, "dividends per share (TTM) / price", ("dividends", dividends_per_share), price_in),
        _ratio("Payout ratio", PERCENT, "dividends per share / diluted EPS, TTM", ("dividends", dividends_per_share),
               ("EPS", eps), positive=True),
    ))
    profitability = RatioGroup("Profitability", (
        _ratio("Gross margin", PERCENT, "gross profit / revenue (TTM)", ("gross profit", flows.value(GROSS_PROFIT, "IS")),
               ("revenue", revenue), positive=True),
        _ratio("Operating margin", PERCENT, "operating income / revenue (TTM)", ("operating income", operating_income),
               ("revenue", revenue), positive=True),
        _ratio("Net / sales", PERCENT, "net income / revenue (TTM); return on sales", ("net income", net_income),
               ("revenue", revenue), positive=True),
        _ratio("ROE", PERCENT, "net income (TTM) / equity; Graham's earned on book value", ("net income", net_income),
               ("equity", equity), positive=True),
        _ratio("ROA", PERCENT, "net income (TTM) / total assets", ("net income", net_income),
               ("total assets", balance.value(TOTAL_ASSETS)), positive=True),
    ))
    health = RatioGroup("Financial health", (
        _ratio("Current ratio", MULTIPLE, "current assets / current liabilities",
               ("current assets", balance.value(CURRENT_ASSETS)), ("current liabilities", balance.value(CURRENT_LIABILITIES)),
               positive=True),
        _ratio("Debt / equity", MULTIPLE, "total debt / equity", ("debt", debt), ("equity", equity), positive=True),
        _ratio("Net debt / EBITDA", MULTIPLE, "(debt - cash) / EBITDA (TTM)", net_debt_in, ebitda_in, positive=True),
        _ratio("Interest coverage", MULTIPLE, "operating income / interest expense (TTM)",
               ("operating income", operating_income), ("interest expense", flows.value(INTEREST_EXPENSE, "IS")),
               positive=True),
    ))
    groups = [valuation, profitability, health, *_market_risk(capm)]
    benchmarks = BENCHMARKS[standard]
    if sector == FINANCIALS:
        benchmarks = benchmarks | FINANCIALS_BENCHMARKS[standard]
        provision, provision_found = _loan_loss_provision(flows)
        loans, loans_found = balance.value(NET_LOANS), "net of allowance"
        if loans is None:
            loans, loans_found = balance.value(GROSS_LOANS), "before allowance"
        by_name = {r.name: r for r in profitability.ratios}
        groups[1:2] = [
            RatioGroup("Financials", (
                _ratio("Leverage", MULTIPLE, "total assets / equity", ("total assets", balance.value(TOTAL_ASSETS)),
                       ("equity", equity), positive=True),
                replace(by_name.pop("ROA"), kind=PERCENT_2),
                by_name.pop("ROE"),
                _value("Loan loss provision", USD_MILLIONS, provision_found, provision,
                       "four quarters of loan loss provision"),
                _ratio("Provision / loans", PERCENT_2, f"loan loss provision (TTM) / loans {loans_found}",
                       ("four quarters of loan loss provision", provision), ("loans", loans), positive=True),
            )),
            RatioGroup(profitability.name, tuple(by_name.values())),
        ]
    found = single_quarter[single_quarter["data_date"] == end].iloc[0]
    groups = tuple(
        RatioGroup(g.name, tuple(_judged(r, benchmarks.get(r.name)) for r in g.ratios
                                 if standard == GRAHAM or r.name not in GRAHAM_ONLY))
        for g in groups)
    return RatioReport(ticker, f"{found['fy']}{found['fq']}", parse_data_date(end), quoted_price, price_date,
                       groups, tuple(notes), standard, warrants=warrants)


def _loan_loss_provision(flows: "_Trailing") -> tuple[float | None, str]:
    """(trailing-year provision, what it covers). The total and its parts are never mixed within the year."""
    total = flows.value(CREDIT_PROVISION, "IS")
    if total is not None:
        return total, "provision for credit losses (TTM)"
    loans, commitments = flows.value(LOAN_PROVISION, "IS"), flows.value(COMMITMENTS_PROVISION, "IS")
    if loans is None or commitments is None:
        return loans, "provision for loan losses (TTM); no separate provision for unfunded commitments is filed"
    return loans + commitments, "provision for loan losses + provision for unfunded commitments (TTM)"


def _market_risk(capm: CapmInputs | str | None) -> tuple[RatioGroup, ...]:
    names = (("Beta", NUMBER), ("Adjusted beta", NUMBER), ("Cost of equity (CAPM)", PERCENT))
    if capm is None:
        return ()
    if isinstance(capm, str):
        return (RatioGroup("Market risk", tuple(Ratio(name, None, kind, "", missing=capm) for name, kind in names)),)
    beta = capm.beta
    rate, formula = market.cost_of_equity(capm, market.EQUITY_RISK_PREMIUM)
    window = f"{beta.months} monthly total returns vs {beta.market} (S&P 500), {beta.first} to {beta.last}"
    return (RatioGroup("Market risk", (
        Ratio("Beta", beta.raw, NUMBER, f"covariance with the market / the market's variance; {window}"),
        Ratio("Adjusted beta", beta.adjusted, NUMBER, f"2/3 x {beta.raw} + 1/3"),
        Ratio("Cost of equity (CAPM)", rate, PERCENT, f"{formula}; 10-year Treasury yield on {capm.day}"),
    )),)


def with_industry(report: RatioReport, comparison: IndustryComparison) -> RatioReport:
    """`report` with each ratio's industry median, where the comparison has one."""
    groups = tuple(
        RatioGroup(g.name, tuple(
            replace(r, industry_median=median[0], industry_count=median[1])
            if (median := comparison.medians.get(r.name)) else r
            for r in g.ratios))
        for g in report.groups)
    return replace(report, groups=groups, industry=comparison)


def _peg(price: float | None, eps: float | None, growth: float | None, growth_found: str) -> Ratio:
    """P/E (TTM) / growth in percent; meaningless on a loss or without growth."""
    name, kind = "PEG", MULTIPLE
    formula = "P/E (TTM) / past annual EPS growth in percent"
    if price is None:
        return Ratio(name, None, kind, formula, "price not reported")
    if eps is None or eps <= 0:
        return Ratio(name, None, kind, formula, "EPS not reported" if eps is None else "EPS is not positive")
    if growth is None:
        return Ratio(name, None, kind, formula, f"EPS growth not measurable: {growth_found}")
    formula += f"; growth {growth:.1%} = {growth_found}"
    if growth <= 0:
        return Ratio(name, None, kind, formula, f"EPS did not grow ({growth:.1%} a year)")
    return Ratio(name, (price / eps) / (growth * 100), kind, formula)


def _graham_product(price: float | None, eps3: float | None, book_per_share: float | None) -> Ratio:
    """P/E (on 3-year average EPS) x P/B; meaningless unless both are positive."""
    name, formula = "P/E x P/B", "(price / 3-year avg EPS) x (price / book value per share)"
    for label, value in (("price", price), ("3-year EPS", eps3), ("book value", book_per_share)):
        if value is None:
            return Ratio(name, None, MULTIPLE, formula, f"{label} not reported")
        if value <= 0:
            return Ratio(name, None, MULTIPLE, formula, f"{label} is {'zero' if value == 0 else 'negative'}")
    return Ratio(name, (price / eps3) * (price / book_per_share), MULTIPLE, formula)


def _judged(ratio: Ratio, benchmark: Benchmark | None) -> Ratio:
    """`ratio` with its benchmark, and whether it meets it."""
    if benchmark is None:
        return ratio
    meets = None
    if ratio.value is not None and (benchmark.at_least is not None or benchmark.at_most is not None):
        meets = ((benchmark.at_least is None or ratio.value >= benchmark.at_least)
                 and (benchmark.at_most is None or ratio.value <= benchmark.at_most))
    return replace(ratio, benchmark=benchmark.text, meets=meets, literature=benchmark.literature)


def _average_eps(financials: pd.DataFrame, fiscal_period: str) -> float | None:
    """Average annual diluted EPS over the 12 quarters to the period, or None when any is missing."""
    try:
        quarters, _, _ = read_eps_history(financials, fiscal_period)
    except AnalysisError:
        return None
    yearly = annual_eps(quarters, 0, AVERAGE_YEARS)
    return None if yearly is None else average(yearly)


class _BalanceSheet:
    """Balance-sheet values dated on the period end."""

    def __init__(self, financials: pd.DataFrame, end: str):
        self._rows = financials[(financials["stmt"] == "BS") & (financials["data_date"] == end) & financials["value"].notna()]

    def value(self, names: tuple[str, ...]) -> float | None:
        for name in names:
            values = self._rows.loc[self._rows["tag_renamed"] == name, "value"]
            if len(values):
                return float(values.iloc[-1])
        return None

    def total_debt(self, notes: list[str]) -> float | None:
        return None if self._rows.empty else total_debt(self.value, notes)


class _Trailing:
    """Income and cash flow lines over the year ending on the period end."""

    def __init__(self, financials: pd.DataFrame, end: str):
        rows = financials[financials["stmt"].isin(["IS", "CF"]) & financials["value"].notna() & (financials["data_date"] <= end)]
        self._quarters = rows[rows["qtrs"] == "0"]
        self._years = rows[(rows["fq"] == "FY") & (rows["qtrs"] == "4")]
        filing = self._quarters[self._quarters["data_date"] == end]     # not the next year's, which also gives `end`
        # The period's 10-Q gives the year to date, and the same months a year earlier (services/ingest.py).
        # The income statement's first quarter is stored as a single quarter only.
        self._to_date = rows[(rows["fq"] != "FY") & ((rows["qtrs"] == rows["fq"].str[-1]) | ((rows["fq"] == "Q1") & (rows["qtrs"] == "0")))
                             & pd.MultiIndex.from_frame(rows[["fy", "fq"]]).isin(set(zip(filing["fy"], filing["fq"])))]
        self._end = end

    def value(self, names: tuple[str, ...], statement: str, ranked: bool = False) -> float | None:
        """The sum of the last four quarters, in each the first of `names` reported; or, where they are not all on one
        basis, what the filings state for longer periods. Quarters are when a business is left out of the figures from
        the middle of a year on (Southwest Gas's Centuri, from the third quarter of 2025). Per-share lines are only summed.

        - At a fiscal year's end whose quarters do not add up to the year: the year as filed.
        - A quarter is missing, or the last fiscal year's do not add up to it: last year + this year to date - the same
          months of last year.
        - This year's do not add up to the year to date: that, and last year's quarters after the same months. Those are
          still on the old basis; no filing restates them before the year's end.

        `ranked`: a name states the whole when no earlier one is reported (sales). Otherwise an earlier one may be a
        part (Salesforce's 10-K gives $1.2 billion of depreciation beside $3.6 billion with amortization), so a year adds
        up when it does under any name, and last year is taken under the name of the months."""
        quarters = self._first(self._quarters, names, statement)
        summed = self._four_quarters(quarters, self._end)
        year_ends = sorted(self._first(self._years, names, statement).index)
        if self._per_share(names, statement) or not year_ends:
            return summed
        lines = [names] if ranked else [(name,) for name in names]
        if year_ends[-1] == self._end:
            return summed if self._adds_up(summed, lines, statement, self._end) else self._year(names, statement, self._end)
        last_year = year_ends[-1]
        if (parse_data_date(self._end) - parse_data_date(last_year)).days >= MAX_YEAR_SPAN_DAYS:
            return summed               # not the year before the period: three quarters at most separate them
        its_quarters = self._four_quarters(quarters, last_year)
        if summed is None or not (its_quarters is None or self._adds_up(its_quarters, lines, statement, last_year)):
            # One name for both: Brown-Forman's sales are net of excise under one, gross under another. A company's sales
            # may still be under another name in its 10-K than in its 10-Qs.
            same = [((name,), name) for name in names]
            for of_year, name in same + [(names, name) for name in names if ranked]:
                year = self._year(of_year, statement, last_year)
                to_date = self._first(self._to_date, (name,), statement)
                if year is not None and len(to_date) == 2 and to_date.index[-1] == self._end:
                    return float(year + to_date.iloc[1] - to_date.iloc[0])
            return summed
        this_year = quarters[(quarters.index > last_year) & (quarters.index <= self._end)]
        to_date = self._first(self._to_date, names, statement).get(self._end)
        if to_date is None or abs(this_year.sum() - to_date) <= RESTATED * abs(to_date):
            return summed
        return float(summed - this_year.sum() + to_date)

    def _year(self, names: tuple[str, ...], statement: str, end: str) -> float | None:
        value = self._first(self._years, names, statement).get(end)
        return None if value is None else float(value)

    def _adds_up(self, four_quarters: float | None, lines: list[tuple[str, ...]], statement: str, end: str) -> bool:
        """Whether a fiscal year's quarters come to the year as filed under any of `lines`."""
        years = [self._year(line, statement, end) for line in lines]
        return four_quarters is not None and any(
            year is not None and abs(four_quarters - year) <= RESTATED * abs(year) for year in years)

    @staticmethod
    def _first(rows: pd.DataFrame, names: tuple[str, ...], statement: str) -> pd.Series:
        """Period end -> the value of the first of `names` reported for it, in order of date."""
        rows = rows[(rows["stmt"] == statement) & rows["tag_renamed"].isin(names)]
        rank = rows["tag_renamed"].map({name: i for i, name in enumerate(names)})
        return rows.assign(rank=rank).sort_values(["data_date", "rank"], kind="stable").groupby("data_date")["value"].first()

    @staticmethod
    def _four_quarters(quarters: pd.Series, end: str) -> float | None:
        """The sum of the four quarters to `end`; None unless they are consecutive and the last ends on it."""
        last_four = quarters[quarters.index <= end].iloc[-TTM_QUARTERS:]
        if len(last_four) < TTM_QUARTERS or last_four.index[-1] != end:
            return None
        if (parse_data_date(last_four.index[-1]) - parse_data_date(last_four.index[0])).days > MAX_YEAR_SPAN_DAYS:
            return None
        return float(last_four.sum())

    def _per_share(self, names: tuple[str, ...], statement: str) -> bool:
        rows = self._quarters[(self._quarters["stmt"] == statement) & self._quarters["tag_renamed"].isin(names)]
        return bool(rows["uom"].astype(str).str.endswith("/shares").any())


def _ratio(name: str, kind: str, formula: str, top: tuple[str, float | None], bottom: tuple[str, float | None],
           positive: bool = False) -> Ratio:
    """top / bottom. With `positive`, a zero or negative denominator gives no value (a P/E on a loss
    means nothing)."""
    for label, value in (top, bottom):
        if value is None:
            return Ratio(name, None, kind, formula, f"{label} not reported")
    label, denominator = bottom
    if denominator == 0 or (positive and denominator < 0):
        return Ratio(name, None, kind, formula, f"{label} is {'zero' if denominator == 0 else 'negative'}")
    return Ratio(name, top[1] / denominator, kind, formula)


def _input(label: str, value: float | None, *parts: tuple[str, float | None]) -> tuple[str, float | None]:
    """A computed input for `_ratio`; when it is missing, named after the first missing line it is built from."""
    if value is None:
        label = next((name for name, part in parts if part is None), label)
    return label, value


def _value(name: str, kind: str, formula: str, value: float | None, inputs: str) -> Ratio:
    return Ratio(name, value, kind, formula, "" if value is not None else f"{inputs} not reported")


def _divide(top: float | None, bottom: float | None) -> float | None:
    return None if top is None or not bottom else top / bottom


def _add(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a + b
