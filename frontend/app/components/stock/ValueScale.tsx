import { amount, dollars } from "@/lib/format";

/** The model's value and today's price on one line from zero (so a small gap looks small), over the band its
 * scenarios span. The price is named above the
 * line and the value below, so the two never collide. */
export default function ValueScale({ price, value, range }: { price: number; value: number; range: number[] }) {
  const points = [0, price, value, ...range];
  const low = Math.min(...points);
  const width = Math.max(...points) - low || 1;
  const at = (amount: number) => (98 * (amount - low)) / width; // percent, with room for the dot at the end
  const band = [at(Math.min(value, ...range)), at(Math.max(value, ...range))];
  const place = (amount: number) => ({ left: `${at(amount)}%`, transform: `translateX(-${at(amount)}%)` });
  return (
    <div className="scale" role="img" aria-label={`Value ${amount(value, dollars)} against a price of ${dollars(price)}`}>
      <span className="price" style={place(price)}>Price {dollars(price)}</span>
      <div className="line">
        {range.length > 1 && <span className="band" style={{ left: `${band[0]}%`, width: `${band[1] - band[0]}%` }} />}
        <span className="tick" style={{ left: `${at(price)}%` }} />
        <span className="dot" style={{ left: `${at(value)}%` }} />
      </div>
      <span className="worth-label" style={place(value)}>Value {amount(value, dollars)}</span>
    </div>
  );
}
