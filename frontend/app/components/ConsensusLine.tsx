import { amount, dollars, multiple, percent } from "@/lib/format";
import type { Consensus, Reason } from "@/lib/types";

/** Analysts' consensus line: EPS estimates, expected growth and forward P/E, or why there are none. */
export default function ConsensusLine({ consensus }: { consensus: Consensus | Reason }) {
  if ("error" in consensus) {
    return <p>Analysts&apos; consensus: not available ({consensus.error}).</p>;
  }
  const f = consensus.figures;
  return (
    <p>
      Analysts&apos; consensus ({consensus.analysts} analysts, Yahoo Finance): EPS estimate{" "}
      <strong>{amount(f.eps_this_year.value, dollars)}</strong> for the current fiscal year and{" "}
      <strong>{amount(f.eps_next_year.value, dollars)}</strong> for the next; expected EPS growth{" "}
      <strong>{amount(f.expected_growth.value, percent)}</strong> ({f.expected_growth.note}); forward P/E{" "}
      <strong>{amount(f.forward_pe.value, multiple)}</strong> at today&apos;s price.
      <br />
      <small>Analysts count EPS before one-off items, so these can differ from the reported EPS on this page.</small>
    </p>
  );
}
