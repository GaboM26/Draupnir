import { amount, dollars, multiple, percent } from "@/lib/format";
import type { Consensus, Reason } from "@/lib/types";
import Facts, { Fact } from "./Facts";

/** Analysts' consensus: EPS estimates, expected growth and forward P/E, or why there are none. */
export default function ConsensusLine({ consensus }: { consensus: Consensus | Reason }) {
  if ("error" in consensus) {
    return <p className="hint">Analysts&apos; consensus: not available ({consensus.error}).</p>;
  }
  const f = consensus.figures;
  return (
    <section aria-label="Analysts' consensus">
      <Facts>
        <Fact label="EPS estimate, this year">{amount(f.eps_this_year.value, dollars)}</Fact>
        <Fact label="EPS estimate, next year">{amount(f.eps_next_year.value, dollars)}</Fact>
        <Fact label="Expected EPS growth" note={f.expected_growth.note}>{amount(f.expected_growth.value, percent)}</Fact>
        <Fact label="Forward P/E">{amount(f.forward_pe.value, (v) => `${multiple(v)}x`)}</Fact>
      </Facts>
      <p className="hint">
        Consensus of {consensus.analysts} analysts (Yahoo Finance). Analysts count EPS before one-off items, so these can
        differ from the reported EPS.
      </p>
    </section>
  );
}
