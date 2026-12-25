# Draupnir

Fundamental stock analysis on SEC EDGAR data: pull a company's financial statements,
normalize them into quarterly figures, and estimate intrinsic value (DCF and P/E models).
Served to the owner through a small localhost web UI (enter a ticker, see statements, valuations,
the Graham rating, key ratios with benchmarks, Graham's chapter-18 financial summary table, for an ETF its fund page, and an uploaded portfolio's risk) and a Discord bot (`!summary`, `!compare`, `!buffett`, `!dcf`, `!pe`, `!ratios`, `!explain`, `!graham`, `!email`, `!help`).

## Known bugs

Valuation and pipeline behavior has known flaws, fixed in a planned pass. Do not change that behavior
unless asked. Each is marked at its site with `# KNOWN-BUG(<id>)`.

| id | where | bug |
|----|-------|-----|
| TAG-OR | services/valuation/*.py | statement filter applies only to the first tag in OR'd tag lists |
| CAPEX-TAGS | services/valuation/dcf.py | capex list includes non-cash / net concepts |

**Not deferred:** security and safety. Always use parameterized SQL (if SQL returns), no hardcoded secrets,
no bare `except:` that swallows errors silently. These are never deferred.

## Status

Data comes from SEC's companyfacts JSON API (since 2026-11-30; replaced the quarterly Financial
Statement Data Sets, which also retired the EIN-KEY, TICKER-GUESS, COREG, DEDUP-NAME and SHARES-DIGITS
bugs). Nothing is stored on disk: a company is fetched from SEC on first use and held in memory
(`services/storage.py`, at most 32 companies, re-fetched after 12 hours), so pages show its latest
10-K/10-Q; full history back to 2009. Yahoo supplies prices (period-end and today's), and for the
Graham page the dividend record (20-year test) and first trading day. Storage, the DCF
and P/E models, the Graham rating, Yahoo prices and the UI work end to end (checked on AAPL, MSFT, KO,
GOOGL, NVDA, BRK.B). Legend: **decide** = needs an owner decision; **risk** = known
weakness in what exists. Update this list as items land.

Valuations start from reported figures: DCF on the last four quarters' cash flow; P/E (Graham style,
since 2026-12-01) on average annual EPS over the last three years, the median historical P/E on that
same average. Growth (since 2026-12-04, owner's decision): unless the user gives one, both models
default to analysts' expected EPS growth from Yahoo's consensus (their five-year rate when given, else
next fiscal year's estimate vs the last reported year, annualized; held to 0-20%), only when valuing the
latest period (services/valuation/base.consensus_growth). Otherwise P/E falls back to growth measured
from 10-K EPS (three-year medians ten years apart, held to 0-20%, 9% when not measurable) and DCF to 9%.
Growth windows use the median since 2026-12-06 (owner): one year's one-off charge (2017 tax reform: KO, JNJ)
no longer moves them; Graham criterion 5 and the growth formula use the same median windows.
The step table says which was used. Graham's rating stays purely historical. DCF fade (since 2026-12-04, owner): `fade=N` slides growth from
the last projected year's rate down to the terminal rate over N more years, shown as one "Post year 5 present
value" line before the terminal value; default 0 = the previous model unchanged. The statements and ratios pages (one line), the
financial summary page, `!compare` (a section) and `!summary` / `!ratios` (a field) show the estimates: EPS for the
current and next fiscal year, expected EPS growth (unheld) and forward P/E on next year's estimate.

Buffettology (owner, 2026-12-21; the default valuation): one stock page "Valuation" with a model switch (`?model=buffett|dcf|pe`;
old /dcf and /pe addresses redirect) and each model's settings behind a gear. services/valuation/buffett.py: pooled ROE (net income for common /
start-of-year equity) over up to ten 10-K years; payout (dividends per share / EPS, else dividends paid / net income) of the last
fiscal year, the record's after a loss or when over 100% on an EPS over 25% below year 1's (owner, 2026-12-23), or typed (`payout`); growth = ROE x (1 - payout), held 0-20%, through
year `growth_years` (5), then sliding to `final_growth` (4%) in the last year (owner, 2026-12-24); year-1 EPS = ROE x the period
end's equity / its diluted shares (since 2026-12-23, owner: the classic spreadsheet's way, in place of last year's EPS); EPS per share for `years` (15, owner; 10 = the classic spreadsheet), dividends at the payout, sale at
the past low / median / high fiscal-year-end P/E, none over `max_pe` (below; or a typed `exit_pe`, unlimited); value = the price that earns `discount` (12%, owner); the
yearly return at today's price per exit P/E (pages and bot, services/returns.py). No taxes (owner). The record starts after the last
year with negative starting equity (warned; under 3 years also: SIRI has FY2025 only), refused when that is the last year (MO). With ROE over 40%, a year-1 EPS over twice
last year's is not used: it starts at last year's (HD, whose equity was barely above zero; its growth still sits at the cap). Warned: ROE over 40% (AAPL ~100% on buybacks, NVDA ~110% on a profit surge; both start at the 20% cap), payout over 100%,
growth held, year-1 EPS over 25% from last year's, last year's payout over 20 points from the record's, or a high P/E over twice the median (judged after the limit). `!buffett TICKER`; in `!email`, not in
`!summary` yet (owner). Next (owner agreed in outline, 2026-12-23): Burry-style owner earnings in place of net income (/ equity x current equity); IV15 is this model at 15%. A per-share dividend giving 20-30% of the dividends-paid payout is a quarter's filed as the year's (V).

Highest sale P/E (owner, 2026-12-24: a flat 25 is "extremely simplistic"; Buffettology and P/E): `max_pe`, blank = the industry's from
data/industry_pe.csv (SIC ranges, first match wins; edit `max_pe` there; industry.pe_limit). Its figures: Damodaran's January 2026 market value /
net income of profitable companies, held to 10-35; 25 where there is none and for car makers (Tesla distorts theirs). Update it yearly. Past periods use the same table.

What today's price assumes (owner, 2026-12-24; all three models, pages and cards): the steady yearly growth over the model's horizon at which
its value equals today's price, beside the steady growth that gives the model's own value (never the average of its rates: a
front-loaded path is worth more, and the box would contradict the verdict) and past EPS growth, with the EPS it starts from. Each model reduces itself to a `Projection` (per share: a start
that grows, the part paid out, an end multiple); services/returns.growth_needed solves it by bisection, `price_assumes` words it for both. No rate outside -50%..100%.

Valuation page design (owner, 2026-12-24: "double warnings" made it unreadable): the value first, on a line from zero with today's price
(ValueScale.tsx); then "What today's price assumes" as figures (`quote.growth`, returns.assumed_growth) beside "Read with care"; the calculation folded.
A warning is a `Caution(title, text)`: a short title to scan, and a text that stands alone (the bot shows only the text). No boxes or accent colors for
notes. Typeface: Geist (next/font, downloaded at build time, served by the site).

Beta and CAPM discount rate (since 2026-12-06, owner): beta = covariance / variance of five years of monthly
total returns (Yahoo adjusted closes) against SPY, adjusted 2/3 raw + 1/3 (services/market.py). The ratios
page and `!ratios` show it in a "Market risk" group (beta, adjusted beta, CAPM cost of equity) as of today.
Cost of equity = 10-year Treasury yield (^TNX) + adjusted beta x `premium` (default 5%, Kroll's recommended
US ERP), as of the period end; 9% when there are under 36 months of prices. The P/E model discounts at it
(services/valuation/base.capm_discount). The DCF (owner, 2026-12-06: "the standard way according to the
literature") is a free-cash-flow-to-the-firm model: cash flow = operating cash flow + interest x
(1 - tax rate) minus capex, discounted at WACC (equity at price x shares, debt = long-term debt, cost of debt = interest / debt,
else risk-free + 1.5%; tax = income tax / pretax income, else 21%), debt subtracted once at the end. A typed
`discount` is used as the WACC. High-beta companies come out lower than at the old fixed 9% (NVDA $158 -> ~$88).
Valuation warnings (owner, 2026-12-06): `ValuationResult.warnings`, shown in an alert box on the valuation
page, a field on `!dcf` / `!pe` cards and a count on `!summary`: assumed inputs (cost of equity 9%, cost of
debt, tax rate when it matters), interest not reported with debt, negative free cash flow, and a terminal
value over 80% of the DCF's present values (typical range 60-80%).

Companies with several classes of common stock (since 2026-12-03): companyfacts drops per-class cover
counts, so when the latest filing's cover page (SEC's rendered R1.htm) lists two or more classes, every
filing's share count comes from its own cover page, summed in units of the ticker's class (weights from
today's prices of the listed classes: BRK.A = 1,500 BRK.B; ratios under 1.5 count as equal), and EPS is
net income / those shares where none is filed or the filed EPS is per another class
(services/share_classes.py). Checked on BRK.B, GOOGL, META, F, NWSA, FOXA, BF.B, LEN, UA, CMCSA, Z, HEI.A,
MOG.A: counts match Yahoo within 0.2% (FOXA: Yahoo's own figure is off).

Debt stated only per segment (since 2026-12-03): companyfacts also drops segment values, and Berkshire
states "Notes payable and other borrowings" only per segment (Insurance and Other; Railroad, Utilities
and Energy), so it had no debt at all. When the latest filing has no mapped debt line, its rendered
balance sheet (R2.htm, else the one FilingSummary.xml names) is read and the members of one axis are
summed (co-registrant members never); if that yields debt, every filing without a debt line is read
the same way (services/rendered_reports.py). BRK: $130.8B at 2026Q3, history 2011-2026. Ingest also
drops values in other currencies (Berkshire's EUR/GBP/JPY notes had been read as USD totals). Files of
a filing are fetched 8 at a time.

Per-share figures and share counts are restated to today's share basis at ingest from Yahoo's split
history (each value divided/multiplied by the splits after the date it was filed), so they match
Yahoo's split-adjusted prices (PRICE-SPLIT fixed 2026-12-01). A value missing from its own filing is
taken from a later filing's comparative for the same period (fills e.g. NEE's FY2016 EPS, tagged only
per co-registrant).

Statements page (owner, 2026-12-20): five periods from a chosen start back, newest first, each column headed by its
period end; yearly (full fiscal years, `?year=`) by default, quarterly (single quarters, `?basis=quarterly&period=`) on a switch.
`period` stays the quarter the other pages share. A period with no filing is a blank column. `/api/statements` and its CSV
take `basis=annual|quarterly` and `period` (2025 or 2025Q3); storage.statement_periods / periods_statements pick the rows.

Ratios page (`/stock/<t>/ratios`, bot `!ratios TICKER [graham]`): every ratio beside a benchmark and what the
literature says. Modern benchmarks by default; the "Graham evaluation" button switches to Graham's own
thresholds (owner, 2026-12-01: "let's not make everything Graham-centric"). Every page shows the
company's sector (GICS names, our own SIC-range map in services/industry.py; approximate) and SEC's
industry title.

Financials (since 2026-12-15, owner): for companies in the Financials sector only, the ratios page, `!ratios` and
`!summary` add leverage (total assets / equity), ROA and ROE on bank benchmarks (1%, 10%), the loan loss provision (TTM)
and provision / loans. The provision is the filed total, else the loans' plus the unfunded commitments' (each in its
own tag: BAC, C, PNC, MS); the formula says so when no separate one for commitments is filed. WFC and AXP file no usable loan
total and BRK only year-to-date provisions (n/a then). Health insurers (SIC 6324) count as Health Care, as in GICS.

Email reports (since 2026-12-03): `!email TICKER [ADDRESS]` in Discord sends the `!summary`, `!dcf`, `!pe`, `!graham`,
`!ratios` and `!compare` cards as one email to ADDRESS, else `DRAUPNIR_EMAIL_TO` (HTML + plain text; waits for industry medians first) over SMTP
with STARTTLS (clients/mail.py). Settings `DRAUPNIR_SMTP_USER`, `_PASSWORD` (Gmail: an app password),
`DRAUPNIR_EMAIL_TO`, optional `_SMTP_HOST`/`_PORT`; when missing, the bot replies naming them. The cards
keep Discord's size trims (`_fit`).

Roadmap (owner, 2026-12-01): phase 1 = Graham-style evaluation available on demand, modern measures by
default; later phases = per-industry valuation with comparables (peer benchmarks in place of the
market-wide ones on the ratios page). Proposed, not decided: an EV/EBITDA (or EV/EBIT) screen across
many stocks via SEC's frames API, as the first filter.

ETFs (owner, 2026-12-07): value a fund as the sum of its holdings; stock ETFs first, bond ETFs later
(yield/duration from N-PORT bonds), international = coverage only; no DCF for ETFs (Bogle expected return
instead); losses are included in aggregate earnings (index method). Later: a separate screens page (stock
screens and ETF screens). **Phase 1 landed** (fund pages `/fund/<t>/<tool>`, `!summary` fund card): a ticker is a fund
when SEC's fund list (`company_tickers_mf.json`: trust CIK + series) has it, or when its registrant files
N-PORT and no 10-K/10-Q (unit trusts SPY, DIA); the API answers `FundTickerError` (`fund_ticker`)
and the stock pages send the user to the fund pages. Holdings come from the latest NPORT-P (browse-edgar by series id; unit trusts from
their submissions), parsed by services/nport.py (full list with CUSIP/ISIN, shares, valUSD, pctVal,
assetCat; no ticker; ~2 months behind); Yahoo `funds_data`/`info` gives category, expense ratio, turnover,
assets, NAV, yield, sector weights (clients/yahoo.fund_profile). Funds have their own store (storage.Store).
**Phase 2 (owner, 2026-12-07): the fund's multiples come from Yahoo**, not computed ("saves latency and
computation"): P/E, P/B, P/S, P/CF of the stock holdings (Morningstar via `funds_data.equity_holdings`, which
stores their inverses; clients/yahoo._multiple), on the fund page and the `!summary` fund card. Morningstar's
basis is not published and SPY's P/E (22.2) sits below a trailing look-through estimate (~29-31), so it is
likely forward-looking; bond funds get none. Not available this way: aggregate earnings/EPS, coverage, EV/EBITDA,
history (phase 3's P/E model and Bogle return would need it). If those are wanted, the findings: OpenFIGI (key
`DRAUPNIR_OPENFIGI_API_KEY`, optional; since 2026-12-08 it supplies the tickers of the 25 largest holdings
when the filer gives none, clients/openfigi.py + services/fund.with_tickers, skipped with a log line when
unreachable) maps SPY's stocks CUSIP-first then ISIN to 499 of 503 tickers in ~4 s;
SEC frames are unreliable per holding (missing tag variants, one-class or garbled share counts, EPS stale across
splits); the reliable route is each holding through the company pipeline in the background.
**Bond funds and unsupported funds (owner, 2026-12-09):** services/fund.kind sorts a fund into stock, bond or
other: other when Yahoo's category is commodities, digital assets, "Trading--" (leveraged/inverse) or allocation,
or when it has no N-PORT (commodity and crypto trusts: GLD, IBIT file 10-Ks under SIC 6221 and Yahoo calls them
ETFs; stock pages send them to the fund pages); else stock or bond by which is most of net assets (Treasury bills filed
as short-term vehicles count as debt by their maturity). Bond funds (services/bonds.py, from N-PORT debtSec):
yield to maturity bond by bond from value / principal plus accrued interest, held to stated maturity, no calls,
mortgage/asset-backed pools left out (some filers report their original principal: BND's priced at 8-10%);
duration = the fund's own N-PORT DV01 (|DV01| x 10,000 / net assets; filers differ on its sign; HYG's reads
1.7 vs ~3 published) else computed; Bogle expected return = yield - expense ratio; maturities, issuer types,
default share; credit quality from Yahoo (N-PORT has no ratings). BND 2026-09-30: YTM 5.4%, duration 5.5.
Other funds: a "Not supported" flag with price, NAV, costs and beta only (page and `!summary` card).

Portfolio page (`/portfolio`, since 2026-12-10): upload a Fidelity positions export (CSV, read in memory, kept
nowhere, at most 100 securities; lots of one symbol across accounts summed, money market / pending activity = cash,
BRKB + "CLASS B" -> BRK.B only when BRKB is not a SEC-listed ticker and BRK.B is (META stays META), options refused). Shows holdings with weight, gain, own beta and share of variance; concentration warnings
(a company >10% note, >20% high; under 10 effective positions = 1/HHI; one position >50% of variance); and today's
weights backtested over 60 months of monthly total returns (cash at the T-bill rate, ^IRX): return, volatility,
Sharpe, Sortino, beta, Jensen's alpha, Treynor, correlation/R², tracking error, information ratio, max drawdown,
95% monthly VaR, beside SPY (services/portfolio.py). A holding Yahoo cannot price or with under 36 months is left
out of the backtest (named; the rest scaled up to its weight); without SPY/^IRX prices the page shows no backtest. Funds (Yahoo quoteType ETF/MUTUALFUND) are one position and
not warned about; a look-through of their holdings is deferred (owner, 2026-12-10: "start small").
Tabs (owner, 2026-12-21): Holdings, Breakdown, Risk (the backtest), switched in the page (the upload is kept nowhere).
Breakdown: sector weights as a pie (own SVG, frontend/app/components/PieChart.tsx; every slice drawn and labeled with a line,
small slices turned to face left; 7 validated colors repeated, never two neighbors alike; owner: small slices over "Other") beside
a table with SPY's sector weights (Yahoo) and the difference; clicking a sector shows its SEC industries (sicDescription) and their
holdings, funds as one "Through funds" line. A stock's sector/industry come from SEC submissions (industry.classification, cached
in cli._classify); a fund is split by Yahoo's asset classes: its stocks by Yahoo's sector weights, then "Bonds", "Cash" (beside the portfolio's
own cash) and "Other assets"; what SEC or Yahoo say nothing about is "No sector data"; S&P 500 sectors not held show at 0%. No sector concentration warnings (owner).
Fund pages (owner, 2026-12-21): Breakdown for stock funds only, Risk for every fund; own requests (`/api/fund/breakdown`, `/api/fund/risk`)
so the overview stays fast. Same components as the portfolio's (components/SectorViews.tsx, RiskMeasures.tsx). Breakdown = Yahoo's sector
weights; a sector opens onto the industries of the 25 largest N-PORT holdings (those with a ticker), the rest "Other holdings".
Filed tickers of non-US securities are dropped (home-exchange ones: Roche as ROP) and looked up at OpenFIGI (nport._us_ticker).
Their sector and industry are Yahoo's (yahoo.classification), not SEC's as in the portfolio: only then do they add up within the fund's
weights (SEC codes put ACN in Industrials). Risk = portfolio.analyze on the fund alone. Offered: look-through of funds in the portfolio page.

### Next steps (in order)

1. **Foreign filers (owner, 2026-12-10: "very important", BIDU and B named).** Foreign private issuers file
   20-F (annual) or, Canadians, 40-F, plus 6-K, never 10-K/10-Q, so `ingest.FORMS` skips them all and pages say
   "SEC has no 10-K or 10-Q figures". BIDU (CIK 1329099): 20-F + 6-K, us-gaap, mostly CNY (USD only as
   convenience translations of recent years), 1 ADS = 8 class A shares (Yahoo prices are per ADS). B / Barrick
   (CIK 756894): 40-F + 6-K, `ifrs-full` taxonomy, USD; its 6-Ks carry tagged figures (FY2025 revenue in a 6-K
   too, and a smaller 2025 value that looks year-to-date), so interim periods may be derivable: check. Needed:
   accept 20-F/40-F as annual filings (and 6-K values where tagged); convert non-USD units at each period's
   rate (Yahoo FX) instead of dropping them (keep dropping a foreign unit when the same value exists in USD:
   Berkshire's EUR/JPY notes); `ifrs-full` tags in tag_map.csv; per-ADS share counts and EPS from the ADS
   ratio; models that need four quarters (DCF TTM) run on the annual figures when there are no quarters,
   said on the page.
2. **DCF page clarity** (offered 2026-12-04, owner confused NVDA's $3.09T exit-multiple value with the
   headline): label which value the verdict uses (forever-growth terminal), add a verdict for the
   exit-multiple value, and a "company value vs market cap" line. Not decided yet. Also offered: whether
   `fade` should default to 5 (standard practice; raises growth companies' values, NVDA $158 -> $201).

3. **Successor registrants.** XOM's companyfacts under its current CIK holds only 2026; its history is
   under an earlier registrant. Detect and merge a predecessor CIK, or say so on the page.
4. **CAPEX-TAGS and TAG-OR.** Drop the non-cash/net capex concepts and make every name in a lookup list
   respect the statement. Small; changes some DCF results.
5. **DCF refuses companies with no long-term debt line.** Graham already counts a filed balance sheet
   without a debt line as zero debt; decide whether the DCF does the same. (Debt stated only per
   segment is now read from the rendered balance sheet, so this is left for genuinely debt-free filers.)
6. **Tests for display units.** Statement and valuation pages show millions (USD m / shares m); add an
   assertion that a USD row renders in millions and an EPS row does not.
7. **Tag map coverage.** Check a few sectors (banks, insurers, REITs, utilities) for model inputs missing
   from tag_map.csv; banks and insurers often lack current assets/liabilities and capex lines.
8. **Graham extras** (only if wanted): NCAV grade, utility/financial substitute tests.
9. **Deployment** (later): the math is pure; a Vercel serverless function could proxy SEC/Yahoo (see
   Deployment note).

### Open decisions (decide)

- Git: public GitHub repo `GaboM26/Draupnir` since 2026-11-25. Until a license is chosen, all rights reserved.
- License for the public repo.

### Graham rating (services/graham.py)

Follows GrahamValue's quick reference (Intelligent Investor ch. 14-15) on annual (10-K) figures:
defensive criteria 1-7 + Graham Number, enterprising 1-A..5 + P/E < 10 + Serenity Number, grade per
GrahamValue's ladder. The module docstring is the spec; "Choice:" comments mark our own decisions.
Growth formula (since 2026-12-06, owner): Graham's 1974 value EPS x (8.5 + 2g) x 4.4 / Y on the
Graham page, `!graham` and `!summary`. EPS = 3-year average, g = past 10-K EPS growth (criterion 5's
median windows, held 0-20%; none when not measurable), Y = Moody's Aaa yield (FRED series DAAA, clients/fred.py).
Margin of safety (since 2026-12-07, owner: "as Graham imagined it"; Intelligent Investor ch. 20): earnings
yield on earning power (average EPS of up to the last 10 fiscal years, at least 7, losses included) minus
Moody's Aaa yield, the same bar for every company (owner chose Aaa over the company's own cost of debt);
shown a year and x10 over ten years (Graham's 9% vs 4% -> 50% example), on the Graham page, `!graham` and
`!summary`. The Graham page also shows the price that leaves Graham's example margin (5 points a year,
~50% over ten years): earning power / (Aaa + 5%), with its P/E. The web page (only, owner) also offers the past 5 years' average EPS (`?margin=past5` on the Graham page); a projection of
future earnings was tried and removed (owner: not wise on the Graham page). FRED's API needs a free key, `DRAUPNIR_FRED_API_KEY`; without it the page says so and shows no value
(FRED's keyless CSV download refuses automated requests). Not implemented: NCAV grade, utility/financial
substitute tests (flagged by SIC), an interest-rate adjustment of the Graham/Serenity Numbers. SEC structured data starts in 2009, so criterion 4 (20-year dividend record) uses Yahoo's
dividend history by calendar year, falling back to SEC fiscal years when Yahoo has none.
Warrants (since 2026-12-02): when the latest balance sheet reports warrants outstanding, the price tests
and the ratios page's Graham view use Graham's adjusted price (quoted + warrants' market value / shares;
Intelligent Investor ch. 16). Value = listed warrant's Yahoo price x count, else the filed fair value,
else no adjustment (said on the page). The modern view and industry medians keep the quoted price.

### Known weaknesses in what exists (risk)

- **Only tag_map.csv tags are loaded.** companyfacts has no statement layout, so statements show the
  mapped lines only, and a model input reported under an unmapped tag is "not reported". Add tags there.
- **A filing's period = the latest date with both a balance sheet and figures over a period running to it** (since
  2026-12-23): dividends and buybacks after the period end (JNJ, SPG, CAT) no longer move it. Matches SEC's report
  dates on 33 companies with no filing lost, CHRD's 2017Q2 aside. When changing it, compare the filings kept too.
- **Quarterly derivation is filing to filing.** A missing 10-Q (e.g. no Q3) leaves Q4 flows underived,
  as before; `to_quarterly` is tested on synthetic rows plus one worked companyfacts example.
- **Cash stated only per segment is still missing** (BRK: ratios page says "cash not reported", so
  EV/EBITDA and EV/Sales are n/a; the DCF falls back to the cash-flow statement's end-of-period cash).
  `rendered_reports.segment_totals` could sum it the same way as debt.
- **Segment-only debt costs one request per filing** (BRK: first load ~30 s with its cover pages).
  Only mapped debt tags are summed: BRK's 2011 Q2-Q3 balance sheets use NotesPayable (unmapped) and
  have no debt; filings before ~2011 have no R pages.
- **Several share classes cost one request per filing** (cover pages, ~10 s on first load). Unlisted classes
  count as one share each, so V (class B/C convert into more A shares) is ~4% short; filings before ~2011
  (no R1.htm) and, for BRK, cover pages that do not name their classes (before 2015) have no share count.
- **Restarting the server forgets every company**; the first page per company then waits ~2-3 s for SEC.
- **Yahoo first trading day is not always the IPO**: Yahoo's records start 1962-01-02, so older listings
  show "before 1962". Dividends are by calendar year, the SEC figures by fiscal year.

## Capital expenditures filed in parts (2026-12-23)

`figures.trailing_capex` (DCF and ratios): the whole line, unless aircraft or drilling exceed it (SKYW's is ground equipment only);
else aircraft or drilling plus "other" property added up (VZ and LLY file "other" only; DAL, EOG, AR, FANG). No figure when a sizable
part is missing in a quarter or the parts miss a whole line filed in the same quarter (ALK, MTDR, MGY). Purchases of oil and gas
properties count as acquisitions. Property companies are not covered (PLD). Without a main part filed, the DCF then falls back to
its wider list, which can still pick the non-cash line (CAPEX-TAGS: LNT, WEC, VNO, NEE, WTI).

## Layout

```
pyproject.toml           # deps, `draupnir` console script, pytest config
.env.example             # settings template; real .env is gitignored
data/                    # tables the code reads (utils/helpers.data_file); packed into the wheel as draupnir/data
  tag_map.csv            #   which SEC tags are loaded, on which statement, under which display name
  industry_pe.csv        #   highest sale P/E per industry (SIC ranges), meant to be edited
src/draupnir/
  cli.py                 # THE entry point (`draupnir <command>` / `python -m draupnir`). Wires everything.
  __main__.py            # enables `python -m draupnir`
  config.py              # Settings from env. Only module that reads env vars.
  models/                # data shapes (dataclasses). No I/O, no logic beyond derived properties.
    company.py           #   Company
    financial.py         #   FinancialRow (one statement line item value)
    valuation.py         #   ValuationResult, Step
    errors.py            #   AnalysisError: expected "no answer" failures shown to the user
    graham.py            #   Criterion, GrahamCategory, GrahamRating, Outcome (Pass / Fail / Not enough data)
    ratios.py            #   Ratio, RatioGroup, RatioReport
    financial_summary.py #   Figure, FinancialSummary (chapter 18 table rows)
    fund.py              #   FundId, Holding, FundHoldings, FundProfile, FundSummary
    search.py            #   SearchHit
    portfolio.py         #   Position, Portfolio, Metrics, Holding, PortfolioWarning, PortfolioReport
  bot.py                 # Discord bot: chat commands over the same services; answers DRAUPNIR_DISCORD_USERS only
  api/                   # localhost Flask JSON API behind frontend/: app factory (create_app) + blueprint
    pages.py             #   what each page shows, gathered from the services
    endpoints.py         #   JSON API under /api: the pages as data; errors are {"error"} with a status
    serializers.py       #   models -> JSON (fields + properties) / CSV
  services/              # business logic. Receives data and clients as arguments.
    ingest.py            #   SEC companyfacts JSON -> company row + FinancialRows; to_quarterly. Pure.
    lookups.py           #   the callables services get in place of clients (price on a date, today's quote, consensus, CAPM)
    figures.py           #   reading statement rows: shared line names, fiscal-year (10-K) figures, period end, total debt (pure)
    eps.py               #   EPS history: quarterly diluted EPS, yearly sums, growth from 10-K EPS (pure)
    growth.py            #   growth limits (0-20%) and analysts' expected EPS growth (pure)
    returns.py           #   yearly return of a price for a stream of cash (Excel's RATE) and the growth a price assumes (bisection; pure)
    storage.py           #   in-memory company and fund stores (fetch on demand, 12 h freshness, LRU); no disk
    graham.py            #   Graham defensive/enterprising criteria and grade (pure; page /stock/<t>/graham)
    industry.py          #   SIC code -> GICS-style sector name, and the highest sale P/E of its industry (pure)
    share_classes.py     #   several classes of common stock: cover-page counts per class, ticker-class equivalents (pure)
    rendered_reports.py  #   SEC's rendered XBRL pages (R*.htm, FilingSummary.xml): rows, scales, segment sums (pure)
    market.py            #   beta vs SPY and the CAPM cost of equity (pure; prices come in as callables)
    nport.py             #   SEC Form N-PORT XML -> a fund's holdings (pure)
    fund.py              #   a fund's holdings summarized: largest, asset mix, countries; stock/bond/other kind (pure; pages /fund/<t>/<tool>)
    bonds.py             #   a bond fund's yield to maturity, duration, maturities, issuers (pure)
    portfolio.py         #   positions export -> holdings, concentration warnings, Sharpe/beta/alpha... (pure; page /portfolio)
    ratios.py            #   key ratios + market-wide benchmarks (Graham, practice) at today's price (pure; page /stock/<t>/ratios, bot !ratios)
    financials.py        #   whom a financial company is compared with, and on which measures (pure; /stock/<t>/financials)
    search.py            #   stocks and ETFs by ticker or name: Yahoo's matches held to SEC's lists (pure)
    financial_summary.py #   Intelligent Investor ch. 18 comparison table, one column per ticker (pure; page /stock/<t>/summary)
    valuation/           #   the valuation calculator. Pure: no DB, no network.
      base.py            #     ValuationModel ABC, consensus_growth, CAPM discount (lookup types: services/lookups.py)
      buffett.py, dcf.py, pe.py  # concrete models; register new ones in MODELS (valuation/__init__.py)
  clients/               # external services. The only package that does network I/O.
    sec.py               #   SEC EDGAR: ticker lists (companies, funds), submissions + companyfacts JSON, filing files (R pages, N-PORT), rate limit, User-Agent
    fred.py              #   FRED API: Moody's Aaa corporate bond yield (Graham's growth formula)
    openfigi.py          #   OpenFIGI: CUSIP/ISIN -> ticker for a fund's largest holdings
    yahoo.py             #   Yahoo Finance (yfinance): closes, today's price, dividend history, first trade date, analysts' EPS consensus, fund profile
    mail.py              #   SMTP (STARTTLS) for `!email`
  utils/
    helpers.py           # generic helpers with no domain knowledge; only when shared by 2+ modules

Shared helpers live in their own small modules (above), never in one feature's file: Graham, the ratios and the
Graham comparison load no valuation model (tests/services/test_imports.py).
tests/                   # mirrors src/draupnir/ (tests/api/, tests/services/, tests/models/)
frontend/                # Next.js web UI (App Router, TypeScript, Tailwind) over the JSON API
  app/                   #   pages (`<route>/page.tsx`), components/, styles/globals.css
  lib/                   #   api.ts (fetch + ApiError), useApi.ts, types.ts (API shapes), format.ts, tools.ts (sub-navs), releases.ts
  tests/                 #   Vitest
  next.config.ts         #   proxies /api/* to DRAUPNIR_API_URL (default http://127.0.0.1:5001): no CORS
```

When a module in `services/` grows too large, turn it into a subpackage (as `valuation/` is).
Add `docs/` or `scripts/` at the root only when there is something to put in them.

Dependency direction: `cli` -> `api` / `bot` -> `services` -> `models`; `cli` wires `clients` into `services`.
`models` imports nothing from the project. `services/ingest.py` and `services/valuation/` never
import `clients`, `storage`, or `api`: they receive data and callables (e.g. `PriceLookup`) as
arguments, so they stay pure, testable, and portable (e.g. to a serverless function later).

To add or replace a valuation model: subclass `services.valuation.base.ValuationModel`, implement
`default_params` and `calculate`, add an instance to `MODELS` in `services/valuation/__init__.py`;
it gets an API page at `/api/valuation/<name>` automatically; for the web page, add it to `MODELS` in
`frontend/app/components/stock/Valuation.tsx` (the Valuation page's switch) and, if it needs them, its own hints there.

Frontend split (owner, 2026-12-13): the web UI is a Next.js app in `frontend/` (App Router, TypeScript,
Tailwind; a few Vitest tests) over the JSON API in `api/endpoints.py`. The old Flask/Jinja pages, their templates and
cookies were removed on 2026-12-20 (owner) once every page had moved; Flask serves only `/api`. The Discord bot is unaffected.
Site pages beside the analysis: `/portfolio` (upload, POST /api/portfolio), `/data-manual`, `/compounding` (footer links).
Layout (owner, 2026-12-15): `/` = search plus the latest release notes (`lib/releases.ts`, add an entry per release);
`/stock/<ticker>/<tool>` and `/fund/<ticker>/<tool>` = one sub-nav per kind, built from `lib/tools.ts` (a new analysis is an
entry there plus its component in `[tool]/page.tsx`). `/api/search` = Yahoo's search held to what SEC lists (services/search.py).
The Graham page shows one investor at a time (owner, 2026-12-16): defensive, or `?investor=enterprising`.
Financials comparison (owner, 2026-12-15): a sub-nav page for Financials only, beside JPM, C, BAC, WFC, AXP, V (V shown
but not in the peer median: owner, 2026-12-16). Which measures
(`GROUPS`) and which peers (`peer_set`) are decided in services/financials.py only; the page shows any groups it is given.
Planned: small banks against banks of similar market value; a factor model that takes valuation into account. Each column is its
own request and shows its period: SEC's companyfacts has none of Citigroup's 2026 10-Qs (seen 2026-12-15), so C stops at FY2025.
Visa, Mastercard and other payment companies are Financials by CIK (services/industry._COMPANIES; GICS since March 2023).
Before the public Vercel deploy (owner's decisions open: login, rate limits): `/api/industry` waits at most 50 s and is asked
again while "loading", but the loading itself goes on in a background thread (services/peers.py), which a serverless host
may freeze or lose: it needs a shared cache, precomputed medians or one request per peer. Every search is a Yahoo request and
an industry up to 20 SEC loads, with no rate limit or cache headers yet. Some error messages name server settings (the FRED key).

## Commands

```sh
uv sync                    # install (Python >=3.11 managed by uv)
uv run --env-file .env draupnir serve   # JSON API on http://127.0.0.1:5001/api; companies are fetched on demand
uv run --env-file .env draupnir discord # Discord bot (needs DRAUPNIR_DISCORD_TOKEN and _USERS; Message Content intent on)
uv run --env-file .env draupnir all     # both in one process, sharing the company cache
uv run pytest
cd frontend && npm install && npm run dev   # web UI on http://localhost:5000 (the old UI's address), over `draupnir serve`
cd frontend && npm test && npm run lint && npm run build
```

## Conventions

- Python 3.11+, packaged with `pyproject.toml`, `src/` layout.
- SEC User-Agent comes from `DRAUPNIR_SEC_USER_AGENT` (e.g. `"Draupnir you@example.com"`); fail loudly if unset.
  Never hardcode anyone's email.
- Monetary values are floats, never text. Valuation step tables show company-wide amounts in millions
  of USD (`Step.unit`); per-share figures in plain USD; rates with the PERCENT unit as percentages.
- No local data store: everything is fetched (SEC, Yahoo) and kept in memory.
- Tests: `pytest`. Valuation functions get worked-example tests.

## Deployment note

SEC endpoints (`data.sec.gov`, `www.sec.gov`) send no CORS headers, so a browser cannot fetch
them directly. Serving this from the owner's Vercel site would need a thin server-side proxy
(a Vercel serverless function); the math itself can run anywhere. For now: localhost only.
