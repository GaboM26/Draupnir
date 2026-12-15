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

export interface StatementsPage {
  company: Company;
  ticker: string;
  fiscal_period: string;
  period_end: string;
  quote: Quote | Reason;
  consensus: Consensus | Reason;
  tables: Record<"BS" | "IS" | "CF", StatementRow[]>;
}

export interface TickerRow {
  ticker: string;
  name: string;
}
