// Shapes of the JSON API (src/draupnir/api/endpoints.py). A value that may be missing for a reason is either its
// data or {error: reason}.

export interface Reason {
  error: string;
}

export interface Company {
  cik_id: number;
  ticker: string;
  name: string;
  ein: string | null;
  sic: number | null;
  sic_description: string | null;
  sector: string | null;
}

export interface Quote {
  price: number;
  date: string;
}

export interface Figure {
  key: string;
  label: string;
  value: number | null;
  kind: string;
  section: string;
  note: string;
}

export interface Consensus {
  figures: Record<"eps_this_year" | "eps_next_year" | "expected_growth" | "forward_pe", Figure>;
  analysts: number;
}

export interface StatementRow {
  tag_sec: string | null;
  label_sec: string | null;
  report: string | null;
  line: string | null; // zero-padded position on the statement ("012"), "999" for the cover page's shares outstanding
  stmt: "BS" | "IS" | "CF";
  data_date: string;
  fy: string;
  fq: string;
  qtrs: string;
  uom: string | null;
  tag_renamed: string;
  value: number | null;
  line_item: string | null;
  url: string | null;
}

export type Basis = "annual" | "quarterly";

/** A column of the statements page: a fiscal year (fq "FY") or quarter; `end` is null when nothing was filed for it. */
export interface StatementPeriod {
  fy: string;
  fq: string;
  end: string | null;
}

export interface StatementsPage {
  company: Company;
  ticker: string;
  basis: Basis;
  period: string;
  periods: StatementPeriod[]; // newest first
  quote: Quote | Reason;
  consensus: Consensus | Reason;
  tables: Record<"BS" | "IS" | "CF", StatementRow[]>;
}

export interface TickerRow {
  ticker: string;
  name: string;
}

export interface SearchHit {
  ticker: string;
  name: string;
  kind: "stock" | "fund";
}

/** What every page of a company shows at its top (/api/company). */
export interface CompanyOverview {
  company: Company;
  ticker: string;
  latest_period: string;
  latest_year: string;
  quote: Quote | Reason;
}

export interface Ratio {
  name: string;
  value: number | null;
  kind: string; // how `value` is shown: lib/format.ts `ratio`
  formula: string;
  missing: string; // why `value` is null
  benchmark: string;
  meets: boolean | null;
  literature: string;
}

export interface RatioGroup {
  name: string;
  ratios: Ratio[];
}

export interface Warrants {
  warrants: number;
  as_of: string;
  shares: number | null;
  value: number | null;
  source: string;
  quoted_price: number;
  per_share: number | null;
  adjusted_price: number | null;
}

export interface RatiosPage {
  company: Company;
  consensus: Consensus | Reason;
  report: {
    ticker: string;
    fiscal_period: string;
    period_end: string;
    price: number;
    price_date: string;
    groups: RatioGroup[];
    notes: string[];
    standard: "modern" | "graham";
    warrants: Warrants | null;
  };
}

export interface IndustryComparison {
  state: "loading" | "ready" | "unavailable";
  industry: string | null;
  peers: string[];
  medians: Record<string, [median: number, count: number]>; // by ratio name
  message: string;
}

/** One company's column of the Financials comparison (/api/financials). */
export interface FinancialsColumn {
  ticker: string;
  name: string;
  fiscal_period: string;
  period_end: string;
  groups: RatioGroup[];
}

export interface PeerSet {
  name: string;
  tickers: string[];
  outside_median: string[]; // shown, but not counted in the peer median
}

export interface Step {
  label: string;
  shown_value: number;
  in_millions: boolean;
  formula: string;
  unit: string;
  key: string; // on the inputs a value rests on: the setting's name when it is one ("discount"); "" on other steps
  fallback: boolean; // a general figure, used because the company's own could not be worked out
}

export interface ValuationModel {
  name: string;
  label: string;
  params: Record<string, number | null>; // null: worked out from the company when left blank
  blank: Record<string, string>; // what a parameter left blank becomes, in a few words
}

export interface Scenario {
  label: string;
  exit_price: number;
  value: number;
  period_return: number | null;
}

export interface Caution {
  title: string;
  text: string;
}

/** What a model projects, per share (src/draupnir/models/valuation.py has the rest). */
export interface Projection {
  what: string; // "EPS" or "free cash flow"
  start_from: string;
  growth_years: number;
  discount: number;
  paid_out: number; // the part of it paid to holders each year
  after: string;
}

export interface ValuationPage {
  model: ValuationModel;
  company: Company;
  result: {
    fiscal_period: string;
    price_date: string;
    current_price: number;
    intrinsic_value: number;
    verdict: string;
    steps: Step[];
    warnings: Caution[];
    projection: Projection | null;
    dividends: number[];
    scenarios: Scenario[]; // Buffettology: the sale at each exit P/E
  };
  quote:
    | (Quote & {
        verdict: string;
        returns: (number | null)[]; // one per scenario
        assumes: string | null; // the growth the price needs, in words
        growth: Record<"needed" | "own" | "past", number | null> | null; // the same as rates, yearly
      })
    | Reason;
}

export type Outcome = "Pass" | "Fail" | "Not enough data" | "Not applicable";

export interface Criterion {
  number: string;
  rule: string;
  benchmark: string;
  observed: string;
  outcome: Outcome;
}

export interface GrahamCategory {
  name: string;
  quality: Criterion[];
  price: Criterion[];
  quality_outcome: Outcome;
  price_outcome: Outcome;
  intrinsic_value_name: string;
  intrinsic_value: number | null;
  intrinsic_value_formula: string;
  current_price: number | null;
  verdict: string | null;
}

export interface MarginOfSafety {
  basis: "past10" | "past5";
  basis_text: string;
  earning_power: number | null;
  price: number | null;
  bond_yield: number | null;
  bond_date: string | null;
  reason: string;
  earnings_yield: number | null;
  margin: number | null;
  ten_year_margin: number | null;
  target_margin: number;
  target_price: number | null;
  target_pe: number | null;
  target_gap: number | null;
}

export interface GrahamPage {
  company: Company;
  listing_note: string | null;
  rating: {
    fiscal_year: number;
    years_loaded: number[];
    price_date: string | null;
    current_price: number | null;
    grade: string;
    defensive: GrahamCategory;
    enterprising: GrahamCategory;
    growth_value: { value: number | null; formula: string; growth: string; verdict: string | null };
    notes: string[];
    listing: { first_trade_date: string; records_start_before_listing: boolean } | null;
    warrants: Warrants | null;
    margin_of_safety: MarginOfSafety | null;
    target_quoted_price: number | null;
  };
}

export interface GrahamMatch {
  ticker: string;
  company_name: string;
  sector: string | null;
  grade: string;
  fiscal_year: number;
  price: number | null;
  price_date: string | null;
  value_name: string;
  value: number | null;
  price_passes: boolean | null; // null: not known
  discount: number | null; // price below value, as a share of the value
}

export interface FinderReport {
  finished: string;
  listed: number;
  rated: number;
  without_10k: number;
  failed: number; // SEC or Yahoo Finance gave no answer
  matches: GrahamMatch[];
}

export interface FinderStatus {
  running: boolean;
  checked: number;
  total: number | null; // null until the candidates are known
  found: number;
  error: string;
  report: FinderReport | null; // the last finished search
}

export interface SummaryPage {
  summaries: { ticker: string; company_name: string; fiscal_year: number; figures: Figure[]; notes: string[] }[];
  related_to: Record<string, string>; // ticker -> why it is there
  rows: { key: string; label: string; section: string }[];
  errors: string[];
}

export type Share = [name: string, fraction: number];

export interface Holding {
  name: string;
  security: string;
  ticker: string | null;
  asset_type: string;
  is_common_stock: boolean;
  coupon: number | null;
  maturity: string | null;
  value_usd: number;
  weight: number;
}

export interface FundPage {
  kind: "stock" | "bond" | "other";
  holdings: { fund_name: string; report_date: string; net_assets: number; accession: string; filed: string | null } | null;
  summary: {
    count: number;
    top_ten_weight: number;
    largest: Holding[];
    shown_asset_mix: Share[];
    shown_countries: Share[];
  } | null;
  bond: {
    yield_to_maturity: number | null;
    priced_weight: number;
    debt_weight: number;
    average_coupon: number | null;
    average_maturity: number | null;
    duration: number | null;
    duration_source: "fund" | "holdings" | null;
    maturities: Share[];
    issuers: Share[];
    in_default: number;
  } | null;
  expected: number | null;
  profile: {
    name: string | null;
    category: string | null;
    family: string | null;
    expense_ratio: number | null;
    turnover: number | null;
    total_assets: number | null;
    nav: number | null;
    distribution_yield: number | null;
    multiples: [name: string, value: number | null][];
    sectors: Share[];
    credit_quality: Share[];
    us_government: number | null;
  } | null;
  profile_note: string | null;
  quote: Quote | Reason;
  premium: number | null;
  capm: { beta: Beta } | Reason | null;
}

export interface Beta {
  raw: number;
  adjusted: number;
  months: number;
  market: string;
}

export interface Position {
  symbol: string | null; // null = cash
  description: string;
  quantity: number | null;
  price: number | null;
  value: number;
  cost_basis: number | null;
  is_cash: boolean;
  gain: number | null;
  gain_rate: number | null;
}

// Annual fractions unless the name says monthly; null where the window does not define one (to_json sends NaN as null).
export interface PortfolioMetrics {
  annual_return: number | null;
  volatility: number | null;
  sharpe: number | null;
  sortino: number | null;
  max_drawdown: number | null;
  beta: Beta;
  alpha: number | null;
  treynor: number | null;
  correlation: number | null;
  tracking_error: number | null;
  information_ratio: number | null;
  var_95: number | null;
  r_squared: number | null;
}

/** A slice of a portfolio and its holdings, [symbol, weight of the portfolio], largest first. */
export interface PortfolioPart {
  name: string;
  weight: number;
  holdings: [symbol: string, weight: number][];
}

export interface PortfolioSector {
  name: string;
  weight: number;
  industries: PortfolioPart[]; // its stocks by SEC industry
  funds: [symbol: string, weight: number][]; // the funds' share in it
}

export interface PortfolioBreakdown {
  sectors: PortfolioSector[]; // largest first, "Cash", "Bonds", "Other assets" and "No sector data" among them
  market: [sector: string, weight: number][]; // the S&P 500's (SPY's); empty when Yahoo has none
  stocks: number;
  funds: number;
  cash: number;
}

export interface Backtest {
  portfolio_metrics: PortfolioMetrics; // a fund's own on its risk page
  market_metrics: PortfolioMetrics;
  months: number;
  first: string;
  last: string;
  risk_free: number;
  excluded: [symbol: string, why: string][];
}

/** Two securities' monthly total returns and how closely they moved together. */
export interface Correlation {
  ticker: string;
  other: string;
  coefficient: number; // -1 to 1
  returns: { month: string; ticker: number; other: number }[]; // oldest first
  months: number;
  first: string;
  last: string;
}

export interface FundBreakdown {
  sectors: PortfolioSector[]; // Yahoo's weights; the industries are its largest holdings', then "Other holdings"
  market: [sector: string, weight: number][];
  as_of: string; // the holdings report
  largest: number; // stocks among the largest holdings
  largest_weight: number;
  placed_weight: number; // of them, with a known industry
}

export interface PortfolioPage {
  filename: string;
  report: {
    portfolio: {
      positions: Position[];
      as_of: string | null;
      skipped: Position[]; // options and other contracts, left out of every measure
      value: number;
      cost_basis: number;
      gain: number;
      gain_rate: number | null;
    };
    holdings: {
      position: Position;
      weight: number;
      is_fund: boolean;
      beta: Beta | Reason | null; // null for cash
      risk_share: number | null;
    }[];
    cash_weight: number;
    herfindahl: number;
    top_five_weight: number;
    warnings: { level: "high" | "note"; text: string }[];
    backtest: Backtest | null;
    backtest_note: string;
    breakdown: PortfolioBreakdown | null;
    effective_positions: number | null;
  };
}
