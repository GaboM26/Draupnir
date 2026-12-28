import { type PointerEvent, useState } from "react";
import { signed } from "@/lib/format";

export interface ScatterPoint {
  name: string;
  x: number; // fractions, shown as percentages
  y: number;
}

const WIDTH = 640;
const HEIGHT = 420;
const LEFT = 64;
const RIGHT = 32;
const TOP = 16;
const BOTTOM = 60;
const REACH = 24; // how close to a dot the pointer has to be, in the chart's units
const TICKS = 6; // about how many per axis

const percentage = (value: number) => `${signed(value * 100, 1)}%`;

/** Dots of two returns, with lines at zero; the dot nearest the pointer is named above the chart. */
export default function ScatterChart({ points, x, y, label }: { points: ScatterPoint[]; x: string; y: string; label: string }) {
  const [nearest, setNearest] = useState<number | null>(null);
  const across = scale(points.map((point) => point.x), LEFT, WIDTH - RIGHT);
  const up = scale(points.map((point) => point.y), HEIGHT - BOTTOM, TOP);

  function find(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * WIDTH;
    const py = ((event.clientY - box.top) / box.height) * HEIGHT;
    const distances = points.map((point) => Math.hypot(across.at(point.x) - px, up.at(point.y) - py));
    const closest = distances.indexOf(Math.min(...distances));
    setNearest(distances[closest] <= REACH ? closest : null);
  }

  // a finger leaves when it lifts, which would take the name away as soon as it shows
  const leave = (event: PointerEvent) => event.pointerType !== "touch" && setNearest(null);

  const named = nearest === null ? undefined : points[nearest];
  return (
    <figure className="scatter">
      <figcaption className="hint">
        {named ? `${named.name}: ${x} ${percentage(named.x)}, ${y} ${percentage(named.y)}` : "Each dot is one month. Point at one to see it."}
      </figcaption>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={label} onPointerMove={find} onPointerDown={find} onPointerLeave={leave}>
        {across.ticks.map((tick) => (
          <g key={`x${tick}`}>
            <line className={tick === 0 ? "zero" : "grid"} x1={across.at(tick)} x2={across.at(tick)} y1={TOP} y2={HEIGHT - BOTTOM} />
            <text x={across.at(tick)} y={HEIGHT - BOTTOM + 26} textAnchor="middle">{tickLabel(tick)}</text>
          </g>
        ))}
        {up.ticks.map((tick) => (
          <g key={`y${tick}`}>
            <line className={tick === 0 ? "zero" : "grid"} x1={LEFT} x2={WIDTH - RIGHT} y1={up.at(tick)} y2={up.at(tick)} />
            <text x={LEFT - 8} y={up.at(tick)} textAnchor="end" dominantBaseline="middle">{tickLabel(tick)}</text>
          </g>
        ))}
        <text x={(LEFT + WIDTH - RIGHT) / 2} y={HEIGHT - 8} textAnchor="middle">{x} monthly return</text>
        <text transform={`translate(14 ${(TOP + HEIGHT - BOTTOM) / 2}) rotate(-90)`} textAnchor="middle">{y} monthly return</text>
        {points.map((point, i) => (
          <circle key={point.name} cx={across.at(point.x)} cy={up.at(point.y)} r={i === nearest ? 7 : 5} />
        ))}
      </svg>
    </figure>
  );
}

const tickLabel = (value: number) => `${Number((value * 100).toFixed(2))}%`;

/** An axis from `from` to `to` that holds every value and zero, with ticks at round steps. */
function scale(values: number[], from: number, to: number) {
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const rough = (high - low || 0.01) / TICKS;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((size) => size >= rough) ?? 10 * power;
  const first = Math.floor(low / step);
  const last = Math.max(Math.ceil(high / step), first + 1);
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
  return { ticks, at: (value: number) => from + ((value / step - first) / (last - first)) * (to - from) };
}
