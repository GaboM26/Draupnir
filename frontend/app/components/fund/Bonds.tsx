"use client";
import { number, share } from "@/lib/format";
import Facts, { Fact } from "../Facts";
import { useFund } from "./FundShell";
import ShareTable from "./ShareTable";

export default function Bonds() {
  const { bond, expected, profile } = useFund();
  if (!bond) return <p>This is not a bond fund, so it has no yield or duration here.</p>;
  const years = (value: number | null) => (value === null ? "n/a" : `${number(value, 1)} years`);
  return (
    <>
      <Facts>
        <Fact label="Yield to maturity" note={`over the ${share(bond.priced_weight)} of net assets that could be priced`}>
          {share(bond.yield_to_maturity, 2)}
        </Fact>
        <Fact label="Expected return (Bogle)" note="a year: the starting yield less the expense ratio">{share(expected, 2)}</Fact>
        <Fact
          label="Duration"
          note={
            bond.duration !== null &&
            `a 1-point rise in rates lowers its value about ${number(bond.duration, 1)}%; ${bond.duration_source === "fund" ? "the fund's own figure (DV01)" : "computed bond by bond"}`
          }
        >
          {years(bond.duration)}
        </Fact>
        <Fact label="Average maturity">{years(bond.average_maturity)}</Fact>
        <Fact label="Average coupon">{share(bond.average_coupon, 2)}</Fact>
        <Fact label="Debt" note="of net assets">{share(bond.debt_weight)}</Fact>
        {bond.in_default > 0 && <Fact label="In default" note="of net assets">{share(bond.in_default, 2)}</Fact>}
        {profile?.us_government ? <Fact label="US government" note="of the bonds (Yahoo)">{share(profile.us_government)}</Fact> : null}
      </Facts>
      <div className="columns">
        {profile && <ShareTable title="Credit quality" of="Share of bonds" rows={profile.credit_quality} />}
        <ShareTable title="Years to maturity" of="Share of net assets" rows={bond.maturities} />
        <ShareTable title="Issuers" of="Share of net assets" rows={bond.issuers} />
      </div>
      <p className="hint">
        From the holdings report: each bond priced from its reported value and principal and held to its stated maturity, with
        no calls. Mortgage- and asset-backed pools are left out of the yield: they repay principal along the way, and some
        funds report their original principal. Their final dates count in the average maturity, which overstates it. Figures
        are value-weighted. Credit quality is Yahoo Finance&apos;s, since holdings reports give no ratings.
      </p>
    </>
  );
}
