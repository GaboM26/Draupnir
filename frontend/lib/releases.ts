// Release notes, newest first: the home page shows the first one, /releases all of them. Add an entry per release.

export interface Release {
  date: string; // ISO
  title: string;
  notes: string[];
}

export const RELEASES: Release[] = [
  {
    date: "2026-12-31",
    title: "Graham finder",
    notes: [
      "The new Graham finder page searches the companies on US exchanges for those that meet Graham's criteria for the defensive or the enterprising investor. Those whose price he would also pay come first.",
      "A search takes about 40 minutes and runs in the background. Its results are kept until the next one, also after a restart.",
    ],
  },
  {
    date: "2026-12-30",
    title: "Missing and wrong sales corrected",
    notes: [
      "Some companies report sales for each product or business but no total, so theirs were missing from the Graham comparison and the key ratios. Meritage Homes (MTH) has done so since 2018. The parts are now added up from the income statement, without counting subtotals twice.",
      "Sales were also missing for companies that file them under two tags we did not read, such as TJX, Kraft Heinz, Duke Energy and NextEra. A few utilities (New Jersey Resources, IDACORP) showed only part of theirs, and now show the total.",
      "Banks' sales are now their revenue: net interest income plus noninterest income. About 30 banks, such as M&T and Huntington, showed only their service fees, and others, such as JPMorgan and Wells Fargo, had no sales in the key ratios. A few banks and brokers that count revenue before interest expense, such as Raymond James, are now on the same basis as the rest.",
      "When a filing gives several figures for sales, the one on its income statement counts. EnerSys showed one product line as all its sales, and Hasbro sales between its own divisions. Some past years of Procter & Gamble, General Mills and others also showed a part, and now show the total.",
      "Sales and earnings of the last four quarters no longer mix figures from before and after a company splits off a business, and are no longer missing when one quarter is (IDACORP, MGE Energy).",
    ],
  },
  {
    date: "2026-12-29",
    title: "The values behind a valuation",
    notes: [
      "The Valuation page now lists the values it used right under the result: growth, starting earnings or cash flow, the P/E at the sale and more, in all three models. Those marked default are the same for every company; those marked yours you typed.",
      "Buffettology now asks for your Expected return above the value: what you want to earn a year until the sale. It was the discount in the settings, and still starts at 12% for every company.",
      "Hover over a setting, or click into it, to see what it is, the value used, and whether that is a default, specific to the company or its industry, or yours.",
    ],
  },
  {
    date: "2026-12-29",
    title: "Fiscal years corrected",
    notes: [
      "Some companies file a report under the wrong fiscal year. Salesforce's latest 10-K did, so its fourth quarter was worked out from the wrong year and its P/E in the key ratios read 12.6 instead of 13.9. Such reports are now numbered like the company's other recent ones.",
      "A company that changed how it numbers its fiscal years (TJX) now has every year numbered the way it does today.",
      "The two P/Es now say which earnings they use: \"P/E (TTM)\" in the key ratios is on the last four quarters, \"Price/earnings (fiscal year)\" in Graham's comparison table on the last full year.",
    ],
  },
  {
    date: "2026-12-28",
    title: "Correlation between two tickers",
    notes: [
      "Stock and fund pages have a new Utils menu. Its first entry, Correlation, says how closely the stock or ETF moves with any other one you type.",
      "It compares monthly returns over the last five years, dividends included, and draws every month as a dot. Both need at least three years of prices in common.",
    ],
  },
  {
    date: "2026-12-24",
    title: "A clearer Valuation page and a new look",
    notes: [
      "The Valuation page starts with the value, beside today's price on one line. What the price assumes is now shown as figures instead of a paragraph.",
      "Warnings are short titles under \"Read with care\"; click one for the full explanation.",
      "Settings open at the top of the page, and the step by step calculation is folded under \"How it was calculated\".",
      "\"What the assumptions mean\", in the settings, is now a list: each setting, the value used for this company and what it does.",
      "Every page has a new typeface, calmer colors and lighter tables.",
    ],
  },
  {
    date: "2026-12-24",
    title: "What today's price assumes",
    notes: [
      "The Valuation page now says how fast earnings (or free cash flow) would have to grow for today's price to be fair, beside the steady growth the model's own value stands for and the company's own past. It works in all three models, and in Discord's `!buffett`, `!dcf` and `!pe`.",
      "Buffettology no longer lets a company grow at its full rate for 15 years: the rate holds for 5 years, then slides to 4%. Both can be changed in the settings.",
      "Buffettology and the price / earnings model sell at no more than a highest P/E for the company's industry (software 35, large banks 14), however high its past P/Es. Type your own Max P/E in the settings, or `max_pe=30` in Discord. Values of fast growers with high past P/Es are much lower.",
    ],
  },
  {
    date: "2026-12-23",
    title: "Buffettology starts from today's equity",
    notes: [
      "Buffettology now starts from what the latest balance sheet's equity earns at the company's average return on equity, instead of last year's EPS: one odd year no longer sets the whole projection, and a company with a single loss year gets a value.",
      "The payout is the last fiscal year's instead of a ten-year average, and can be typed. After a one-off low year the longer record's is used. The page warns when it is far from the record, or when the first dividend or the starting EPS is far from last year's.",
      "Companies whose equity was negative in the past (Sirius XM) are valued on the years since, with a warning when there are few; when that is not possible, the message says why.",
      "Fixed: some annual reports were missing from every page (Johnson & Johnson's fiscal year 2020), and so were dividends filed as ordinary dividends (Sirius XM).",
      "The discounted cash flow model now values Verizon and Eli Lilly, whose capital spending is filed under other names, and airlines and oil producers that file it in parts (Delta, EOG).",
    ],
  },
  {
    date: "2026-12-21",
    title: "Buffettology valuation",
    notes: [
      "A stock's DCF and P/E pages are now one Valuation page, with a model dropdown: Buffettology (new, the default), discounted cash flow, or price / earnings.",
      "Buffettology grows earnings by return on equity x the share the company keeps, adds the dividends, and sells at the company's past low, median and high P/E: it shows the most you can pay for a 12% yearly return and the return at today's price.",
      "The gear button opens each model's settings: Buffettology holds for 15 years by default (type 10 for the classic spreadsheet), and takes your own fair P/E or growth rate.",
      "In Discord: `!buffett TICKER`; the emailed report includes it.",
    ],
  },
  {
    date: "2026-12-21",
    title: "Breakdown and risk of funds",
    notes: [
      "Stock funds have a Breakdown page: their sectors beside the S&P 500's; click one to see the industries of the fund's 25 largest holdings in it.",
      "Every fund has a Risk page: volatility, Sharpe, beta, drawdown and more from up to five years of its own prices, beside the S&P 500.",
    ],
  },
  {
    date: "2026-12-21",
    title: "Portfolio breakdown",
    notes: [
      "The portfolio page has three tabs: Holdings, Breakdown and Risk.",
      "Breakdown: a pie and a table of your sectors beside the S&P 500's; click a sector to see its industries and the holdings in each. Funds are split into their sectors, bonds, cash and other assets; what has no sector data is its own slice.",
    ],
  },
  {
    date: "2026-12-20",
    title: "Statements over five periods",
    notes: [
      "Statements show five fiscal years side by side, newest first, each column with its period end; switch to five single quarters.",
      "Pick the year or quarter to start from; a period with no filing stays blank. The CSV holds every period shown.",
    ],
  },
  {
    date: "2026-12-20",
    title: "One web app",
    notes: [
      "The portfolio page moves to the new site: upload a Fidelity positions export from Portfolio at the top of every page.",
      "The data manual and the compounding calculator are linked at the foot of every page; the data manual now describes where the figures come from today.",
      "The old pages are retired: the whole site is now this one.",
    ],
  },
  {
    date: "2026-12-15",
    title: "A new home for the analysis",
    notes: [
      "Search US stocks and ETFs by ticker or name from the home page, or from the top of every other page. Foreign companies that file no 10-K or 10-Q are not covered yet.",
      "Each stock and each fund has its own menu with the analysis that applies to it.",
      "Financial companies get a comparison page: leverage, ROA, ROE and loan losses beside JPMorgan, Citigroup, Bank of America, Wells Fargo, American Express and Visa (Visa is not counted in the peer median).",
      "The Graham rating shows the defensive and the enterprising investor on separate tabs.",
      "Cleaner statements: a fiscal year's last quarter and the full year sit side by side.",
      "Visa, Mastercard and other payment companies now count as Financials.",
    ],
  },
  {
    date: "2026-12-15",
    title: "Ratios for financial companies",
    notes: ["Leverage, ROA, ROE, the loan loss provision and provision / loans for banks, insurers and brokers, judged on bank benchmarks."],
  },
  {
    date: "2026-12-13",
    title: "Bond funds and Graham's target price",
    notes: [
      "Bond ETFs: yield to maturity, duration, maturities, issuers, credit quality and Bogle's expected return.",
      "The price that would leave Graham's margin of safety.",
    ],
  },
  {
    date: "2026-12-08",
    title: "ETFs and Graham's margin of safety",
    notes: [
      "Fund pages from SEC holdings reports: largest holdings, sectors, countries, costs and price multiples.",
      "Graham's margin of safety: earning power on the price against the Aaa bond yield.",
    ],
  },
];
