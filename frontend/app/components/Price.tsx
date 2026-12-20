import { dollars } from "@/lib/format";
import type { Quote, Reason } from "@/lib/types";

/** Today's price in a page's title block. */
export default function Price({ quote }: { quote: Quote | Reason }) {
  if ("error" in quote) return <p className="price muted">No price today: {quote.error}</p>;
  return (
    <p className="price">
      <strong>{dollars(quote.price)}</strong> <small>{quote.date}</small>
    </p>
  );
}
