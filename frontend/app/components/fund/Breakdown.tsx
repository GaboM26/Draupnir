"use client";
import { share } from "@/lib/format";
import type { FundBreakdown } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import Answer from "../Answer";
import SectorViews from "../SectorViews";
import { useFund } from "./FundShell";

/** A stock fund by sector, each sector opening onto the industries of the fund's largest holdings. */
export default function Breakdown() {
  const { ticker } = useFund();
  const [state, retry] = useApi<FundBreakdown>("fund/breakdown", { ticker });
  return (
    <Answer state={state} retry={retry} loading="Looking up the largest holdings' industries…">
      {(breakdown) => (
        <>
          <SectorViews
            sectors={breakdown.sectors}
            market={breakdown.market}
            whole="fund"
            industriesNote={'Industries are Yahoo\'s, for the fund\'s largest holdings. "Other holdings" is the rest of the sector.'}
          />
          <p className="hint">
            Sector weights are Yahoo&apos;s latest. Industries cover the {breakdown.largest} stocks among the 25 largest holdings
            of the {breakdown.as_of} report ({share(breakdown.largest_weight)} of the fund); those found on Yahoo are{" "}
            {share(breakdown.placed_weight)} of the fund. A sector with none of them does not open. The report is
            older than the sector weights, so a sector&apos;s holdings can add up to more than its weight.
          </p>
        </>
      )}
    </Answer>
  );
}
