import type { Metadata } from "next";
import Calculator from "./Calculator";

export const metadata: Metadata = { title: "Compounding · Draupnir" };

export default function Compounding() {
  return (
    <>
      <h1>Compounding and discounting</h1>
      <p>Every valuation model rests on one idea: money grows at a rate, and money expected later is worth less today.</p>
      <h2>Growing a value</h2>
      <p>
        A value <var>V</var> growing at rate <var>r</var> per year for <var>n</var> years becomes{" "}
        <code>
          V × (1 + r)<sup>n</sup>
        </code>
        . At 9% a year, 100 becomes about 154 in five years and 237 in ten.
      </p>
      <h2>Discounting a future value</h2>
      <p>
        Run backwards, the same formula gives a present value:{" "}
        <code>
          V<sub>today</sub> = V<sub>future</sub> ÷ (1 + r)<sup>n</sup>
        </code>
        . The rate <var>r</var> is the return you require. A higher required return makes future cash worth less now.
      </p>
      <h2>How the models use it</h2>
      <ul>
        <li>
          <strong>DCF</strong> grows free cash flow for several years, discounts each year back to today, and adds a
          terminal value for every year after: <code>CF × (1 + g) ÷ (r − g)</code>, which needs <var>r</var> greater than{" "}
          <var>g</var>.
        </li>
        <li>
          <strong>P/E</strong> grows earnings per share, multiplies by a typical P/E ratio to get a future price, and
          discounts that price back to today.
        </li>
      </ul>
      <h2>Try it</h2>
      <Calculator />
    </>
  );
}
