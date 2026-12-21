import type { Metadata } from "next";

export const metadata: Metadata = { title: "Data manual · Draupnir" };

export default function DataManual() {
  return (
    <>
      <h1>Data manual</h1>
      <h2>Where the numbers come from</h2>
      <p>
        Every statement figure comes from the SEC&apos;s XBRL company facts: the tagged values each company files with its
        10-K and 10-Q reports, from 2009 on. A company is fetched from the SEC the first time it is asked for and kept for
        twelve hours, so its pages show its latest filing. Prices, dividends and analysts&apos; estimates come from Yahoo
        Finance.
      </p>
      <h2>Statements</h2>
      <dl>
        <dt>Line items</dt>
        <dd>
          Each line is one XBRL tag under a readable name. Only the tags Draupnir maps are shown, so a statement lists the
          lines the models and ratios use, not every line of the filing. Hover over a line to see the XBRL tag&apos;s
          standard label.
        </dd>
        <dt>Units</dt>
        <dd>Amounts and share counts in millions; per-share figures in dollars.</dd>
        <dt>Periods</dt>
        <dd>
          Fiscal periods follow each company&apos;s own fiscal year, which need not match the calendar year. A fiscal
          year&apos;s last filing shows both its fourth quarter and the full year.
        </dd>
        <dt>Quarters</dt>
        <dd>
          Companies report cash flows year to date and the fourth quarter only as the full year, so Draupnir derives
          single-quarter values by subtracting the previous filing&apos;s cumulative figure.
        </dd>
        <dt>Splits</dt>
        <dd>Per-share figures and share counts are restated to today&apos;s share basis, to match split-adjusted prices.</dd>
        <dt>Gaps</dt>
        <dd>A value missing from its own filing is taken from a later filing that reports the same period.</dd>
      </dl>
      <h2>Downloads</h2>
      <p>
        Each statements page can be downloaded as CSV, with exact values. The same figures are served as JSON at{" "}
        <code>/api/statements?ticker=&lt;ticker&gt;&amp;period=&lt;period&gt;</code>.
      </p>
    </>
  );
}
