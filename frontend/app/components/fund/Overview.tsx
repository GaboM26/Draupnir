"use client";
import { billions, dollars, number, share } from "@/lib/format";
import Facts, { Fact } from "../Facts";
import { useFund } from "./FundShell";
import ShareTable from "./ShareTable";

export default function Overview() {
  const { kind, holdings, summary, profile, profile_note, premium, capm } = useFund();
  return (
    <>
      {kind === "other" && (
        <p className="message" role="note">
          <strong>Basic information only.</strong> Draupnir analyzes stock funds and bond funds.{" "}
          {holdings === null
            ? "This is a trust that holds a commodity or a crypto asset directly (it files 10-Ks, not holdings reports)."
            : `This fund is ${profile?.category ? `in the "${profile.category}" category` : "neither mostly stocks nor mostly bonds"}.`}
        </p>
      )}
      <Facts>
        {profile ? (
          <>
            <Fact label="Expense ratio" note="a year">{share(profile.expense_ratio, 2)}</Fact>
            <Fact
              label="Net asset value"
              note={premium !== null && `price is ${share(Math.abs(premium), 2)} ${premium >= 0 ? "above" : "below"} it`}
            >
              {profile.nav ? dollars(profile.nav) : "n/a"}
            </Fact>
            <Fact label="Total assets">{billions(profile.total_assets)}</Fact>
            <Fact label="Distribution yield" note="trailing twelve months">{share(profile.distribution_yield, 2)}</Fact>
            {kind !== "other" && <Fact label="Turnover" note="of holdings a year">{share(profile.turnover, 0)}</Fact>}
          </>
        ) : (
          <Fact label="Fund profile" note={profile_note}>n/a</Fact>
        )}
        {capm &&
          ("error" in capm ? (
            <Fact label="Beta" note={capm.error}>n/a</Fact>
          ) : (
            <Fact label="Beta vs S&P 500" note={`adjusted ${number(capm.beta.adjusted)}; ${capm.beta.months} monthly returns`}>
              {number(capm.beta.raw)}
            </Fact>
          ))}
        {summary && <Fact label="Positions" note={`ten largest: ${share(summary.top_ten_weight)}`}>{number(summary.count, 0)}</Fact>}
      </Facts>
      {kind === "stock" && profile && (
        <>
          <h2>What the holdings cost</h2>
          <Facts>
            {profile.multiples.map(([name, value]) => (
              <Fact key={name} label={name}>{value ? `${number(value, 1)}x` : "n/a"}</Fact>
            ))}
          </Facts>
          <p className="hint">Morningstar via Yahoo Finance, weighted over the stock holdings.</p>
          <ShareTable title="Sectors" of="Share of stocks" rows={profile.sectors} />
        </>
      )}
      {holdings && (
        <p className="hint">
          Holdings as of {holdings.report_date} (SEC Form N-PORT {holdings.accession}
          {holdings.filed && `, filed ${holdings.filed}`}): public about two months after each quarter ends. Profile from
          Yahoo Finance.
        </p>
      )}
    </>
  );
}
