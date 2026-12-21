"use client";
import { type ReactNode, useState } from "react";
import { share, signed } from "@/lib/format";
import type { PortfolioBreakdown, PortfolioSector } from "@/lib/types";
import Facts, { Fact } from "../components/Facts";
import PieChart, { type PieSlice } from "../components/PieChart";

const COLORS = 7; // the palette's validated slots, repeated; the labels on the pie name each slice

interface Row {
  name: string;
  weight: number;
  cells?: ReactNode;
  onSelect?: () => void;
}

/** The portfolio by sector, each sector opening onto its industries. */
export default function Breakdown({ breakdown }: { breakdown: PortfolioBreakdown }) {
  const [open, setOpen] = useState<string | null>(null);
  const sector = breakdown.sectors.find((s) => s.name === open);
  return (
    <>
      {sector ? <SectorDetail sector={sector} back={() => setOpen(null)} /> : <Sectors breakdown={breakdown} open={setOpen} />}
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

function Sectors({ breakdown, open }: { breakdown: PortfolioBreakdown; open: (name: string) => void }) {
  const market = new Map(breakdown.market);
  const held = new Set(breakdown.sectors.map((s) => s.name));
  const unheld = breakdown.market.filter(([name]) => !held.has(name)).map(([name]) => ({ name, weight: 0, industries: [], funds: [] }));
  const rows: Row[] = [...breakdown.sectors, ...unheld].map((s) => {
    const benchmark = market.get(s.name);
    return {
      name: s.name,
      weight: s.weight,
      onSelect: s.industries.length || s.funds.length ? () => open(s.name) : undefined,
      cells: (
        <>
          <td className="num">{benchmark === undefined ? "" : share(benchmark)}</td>
          <td className="num">{benchmark === undefined ? "" : `${signed((s.weight - benchmark) * 100, 1)}%`}</td>
        </>
      ),
    };
  });
  return (
    <>
      <h3>By sector</h3>
      <PieAndTable label="Portfolio by sector" rows={rows} head={<><th className="num">S&amp;P 500</th><th className="num">Difference</th></>} />
      <p className="hint">
        Click a sector to see its industries.{" "}
        {breakdown.market.length ? "S&P 500: SPY's sector weights (Yahoo)." : "Yahoo has no S&P 500 sector weights to compare."}
      </p>
    </>
  );
}

function SectorDetail({ sector, back }: { sector: PortfolioSector; back: () => void }) {
  const holdings = (list: [string, number][]) => list.map(([symbol, weight]) => `${symbol} ${share(weight)}`).join(", ");
  const rows: Row[] = sector.industries.map((industry) => ({
    name: industry.name,
    weight: industry.weight,
    cells: <td>{holdings(industry.holdings)}</td>,
  }));
  const funds = sector.funds.reduce((sum, [, weight]) => sum + weight, 0);
  if (sector.funds.length) rows.push({ name: "Through funds", weight: funds, cells: <td>{holdings(sector.funds)}</td> });
  rows.sort((a, b) => b.weight - a.weight);
  return (
    <>
      <h3>
        {sector.name} <small>{share(sector.weight)} of the portfolio</small>
      </h3>
      <p>
        <button type="button" className="link" onClick={back}>
          Back to sectors
        </button>
      </p>
      <PieAndTable label={`${sector.name} by industry`} rows={rows} head={<th>Holdings</th>} />
      <p className="hint">Industries are SEC&apos;s titles. Yahoo gives no industries for a fund, so funds are one line.</p>
    </>
  );
}

/** The pie and the table that carries its figures, side by side. */
function PieAndTable({ label, rows, head }: { label: string; rows: Row[]; head: ReactNode }) {
  const drawn = rows.filter((row) => row.weight > 0);
  const colors = new Map(drawn.map((row, i) => [row.name, `var(--series-${slot(i, drawn.length) + 1})`]));
  const slices: PieSlice[] = drawn.map((row) => ({ name: row.name, weight: row.weight, color: colors.get(row.name)!, onSelect: row.onSelect }));
  const shorts = rows.some((row) => row.weight < 0);
  return (
    <div className="breakdown">
      <div className="pie-scroll">
        <PieChart slices={slices} label={label} />
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th className="num">Weight</th>
              {head}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <th scope="row">
                  {colors.has(row.name) && <span className="swatch" style={{ background: colors.get(row.name) }} aria-hidden />}
                  {row.onSelect ? (
                    <button type="button" className="link" onClick={row.onSelect}>
                      {row.name}
                    </button>
                  ) : (
                    row.name
                  )}
                </th>
                <td className="num">{share(row.weight)}</td>
                {row.cells}
              </tr>
            ))}
          </tbody>
        </table>
        {shorts && <p className="hint">Negative weights (short positions, cash a fund borrowed) are in the table only.</p>}
      </div>
    </div>
  );
}

/** The color slot of the `i`th of `count` slices: in order, repeated, never the same as the first slice's when it ends beside it. */
export function slot(i: number, count: number): number {
  const repeated = i % COLORS;
  return i === count - 1 && i > 0 && repeated === 0 ? 1 : repeated;
}
