import { dollars, number } from "@/lib/format";
import type { Warrants } from "@/lib/types";
import { Fact } from "../Facts";

/** Graham's adjustment of the price for outstanding warrants (The Intelligent Investor, ch. 16), inside Facts. */
export function WarrantFacts({ warrants }: { warrants: Warrants | null }) {
  if (!warrants) return null;
  return (
    <>
      <Fact label="Warrants outstanding" note={`balance sheet of ${warrants.as_of}`}>{number(warrants.warrants, 0)}</Fact>
      {warrants.adjusted_price === null ? (
        <Fact label="Warrant-adjusted price" note={warrants.source}>not adjusted</Fact>
      ) : (
        <Fact
          label="Warrant-adjusted price"
          note={`${dollars(warrants.quoted_price)} quoted + ${dollars(warrants.per_share ?? 0)} of warrants per share (${warrants.source}); Graham's price tests use it`}
        >
          {dollars(warrants.adjusted_price)}
        </Fact>
      )}
    </>
  );
}
