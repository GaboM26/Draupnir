import Facts, { Fact } from "../components/Facts";
import SectorViews from "../components/SectorViews";
import { share } from "@/lib/format";
import type { PortfolioBreakdown } from "@/lib/types";

/** The portfolio by sector, each sector opening onto its industries. */
export default function Breakdown({ breakdown }: { breakdown: PortfolioBreakdown }) {
  return (
    <>
      <SectorViews
        sectors={breakdown.sectors}
        market={breakdown.market}
        whole="portfolio"
        industriesNote="Industries are SEC's titles. Yahoo gives no industries for a fund, so funds are one line."
      />
      <h3>Mix</h3>
      <Facts>
        <Fact label="Single stocks">{share(breakdown.stocks)}</Fact>
        <Fact label="Funds">{share(breakdown.funds)}</Fact>
        <Fact label="Cash">{share(breakdown.cash)}</Fact>
      </Facts>
      <p className="hint">
        A stock&apos;s sector and industry come from the industry code it files under at SEC; a fund is spread over
        Yahoo&apos;s sector weights of its stocks and its bonds, cash and other assets (Yahoo&apos;s asset classes). No
        sector data: stocks SEC gives no sector for and funds, or parts of funds, Yahoo says nothing about.
      </p>
    </>
  );
}
