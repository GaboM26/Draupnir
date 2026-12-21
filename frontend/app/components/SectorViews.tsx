"use client";
import { type ReactNode, useState } from "react";
import { share, signed } from "@/lib/format";
import type { PortfolioSector } from "@/lib/types";
import PieChart, { type PieSlice } from "./PieChart";

const COLORS = 7; // the palette's validated slots, repeated; the labels on the pie name each slice

type Whole = "portfolio" | "fund";

interface Row {
  name: string;
  weight: number;
  cells?: ReactNode;
  onSelect?: () => void;
}

/** A portfolio or fund by sector beside the S&P 500, as a pie and a table; a sector opens onto its industries. */
export default function SectorViews({ sectors, market, whole, industriesNote }: {
  sectors: PortfolioSector[]; // largest first
  market: [sector: string, weight: number][];
  whole: Whole;
  industriesNote: string;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const sector = sectors.find((s) => s.name === open);
  return sector ? (
    <SectorDetail sector={sector} whole={whole} note={industriesNote} back={() => setOpen(null)} />
  ) : (
    <Sectors sectors={sectors} market={market} whole={whole} open={setOpen} />
  );
}

function Sectors({ sectors, market, whole, open }: {
  sectors: PortfolioSector[];
  market: [sector: string, weight: number][];
  whole: Whole;
  open: (name: string) => void;
}) {
  const benchmarks = new Map(market);
  const held = new Set(sectors.map((s) => s.name));
  const unheld = market.filter(([name]) => !held.has(name)).map(([name]) => ({ name, weight: 0, industries: [], funds: [] }));
  const rows: Row[] = [...sectors, ...unheld].map((s) => {
    const benchmark = benchmarks.get(s.name);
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
      <PieAndTable label={`${whole === "fund" ? "Fund" : "Portfolio"} by sector`} rows={rows} head={<><th className="num">S&amp;P 500</th><th className="num">Difference</th></>} />
      <p className="hint">
        Click a sector to see its industries.{" "}
        {market.length ? "S&P 500: SPY's sector weights (Yahoo)." : "Yahoo has no S&P 500 sector weights to compare."}
      </p>
    </>
  );
}

function SectorDetail({ sector, whole, note, back }: { sector: PortfolioSector; whole: Whole; note: string; back: () => void }) {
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
        {sector.name} <small>{share(sector.weight)} of the {whole}</small>
      </h3>
      <p>
        <button type="button" className="link" onClick={back}>
          Back to sectors
        </button>
      </p>
      <PieAndTable label={`${sector.name} by industry`} rows={rows} head={<th>Holdings</th>} />
      <p className="hint">{note}</p>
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
