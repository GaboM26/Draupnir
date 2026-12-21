import type { KeyboardEvent } from "react";
import { share } from "@/lib/format";

export interface PieSlice {
  name: string;
  weight: number;
  color: string;
  onSelect?: () => void;
}

const WIDTH = 770;
const RADIUS = 115;
const ELBOW = 14; // how far past the rim a label's line bends
const LABEL_X = RADIUS + 40; // labels' distance from the centre, either side
const LINE = 15; // label line height
const LONGEST = 22; // characters of a name shown; the full name is in the tooltip
const SMALL = 0.03; // slices under this share of the pie are turned to face left, where their labels have room

interface Label {
  slice: PieSlice;
  from: number;
  to: number;
  right: boolean;
  rim: [number, number];
  elbow: [number, number];
  y: number;
}

/** A pie of the slices with a positive weight, each named beside it with an arrow to its slice; a slice with `onSelect` is a button. */
export default function PieChart({ slices, label }: { slices: PieSlice[]; label: string }) {
  const shown = slices.filter((slice) => slice.weight > 0);
  const total = shown.reduce((sum, slice) => sum + slice.weight, 0);
  let first = shown.length; // of the trailing small slices
  while (first > 0 && shown[first - 1].weight / total < SMALL) first--;
  const tail = shown.slice(first).reduce((sum, slice) => sum + slice.weight / total, 0);
  const start = 0.75 + tail / 2; // the trailing small slices end up either side of nine o'clock
  const bounds = shown.reduce((ends, slice) => [...ends, ends[ends.length - 1] + slice.weight / total], [start]);
  const labels: Label[] = shown.map((slice, i) => {
    const middle = ((bounds[i] + bounds[i + 1]) / 2) % 1;
    const elbow = at(middle, RADIUS + ELBOW);
    return { slice, from: bounds[i], to: bounds[i + 1], right: middle < 0.5, rim: at(middle, RADIUS), elbow, y: elbow[1] };
  });
  const sides = [labels.filter((l) => l.right), labels.filter((l) => !l.right)];
  const half = Math.max(RADIUS + ELBOW + LINE, ...sides.map((side) => (side.length * LINE) / 2 + LINE));
  sides.forEach((side) => spread(side, half));
  return (
    <svg className="pie" viewBox={`${-WIDTH / 2} ${-half} ${WIDTH} ${2 * half}`} role="group" aria-label={label}>
      <defs>
        <marker id="pie-arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M 0 0 L 6 3 L 0 6 Z" className="arrow" />
        </marker>
      </defs>
      {labels.map(({ slice, from, to, right, rim, elbow, y }) => {
        const select = slice.onSelect;
        const onKeyDown = (event: KeyboardEvent) => {
          if (select && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            select();
          }
        };
        const x = right ? LABEL_X : -LABEL_X;
        const start = right ? x - 4 : x + 4;
        const name = slice.name.length > LONGEST ? `${slice.name.slice(0, LONGEST - 1)}…` : slice.name;
        return (
          <g
            key={slice.name}
            role={select ? "button" : "img"}
            tabIndex={select ? 0 : undefined}
            aria-label={`${slice.name} ${share(slice.weight)}`}
            onClick={select}
            onKeyDown={onKeyDown}
          >
            <title>{`${slice.name}: ${share(slice.weight)}`}</title>
            <path className="slice" d={arc(from, to)} fill={slice.color} />
            <polyline className="leader" points={`${start},${y} ${elbow[0]},${y} ${rim.join(",")}`} markerEnd="url(#pie-arrow)" />
            <text x={x} y={y} dominantBaseline="middle" textAnchor={right ? "start" : "end"}>
              {name} <tspan className="figure">{share(slice.weight)}</tspan>
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/** A point `distance` from the centre, `fraction` of the circle clockwise from the top. */
function at(fraction: number, distance: number): [number, number] {
  const angle = 2 * Math.PI * fraction - Math.PI / 2;
  return [round(Math.cos(angle) * distance), round(Math.sin(angle) * distance)];
}

const round = (value: number) => Math.round(value * 100) / 100;

/** Moves one side's labels apart, at least a line each, keeping them within ±half. */
function spread(side: Label[], half: number) {
  side.sort((a, b) => a.y - b.y);
  side.forEach((label, i) => {
    label.y = Math.max(label.y, -half + LINE / 2, i ? side[i - 1].y + LINE : -Infinity);
  });
  for (let i = side.length - 1; i >= 0; i--) {
    side[i].y = Math.min(side[i].y, half - LINE / 2, i < side.length - 1 ? side[i + 1].y - LINE : Infinity);
  }
}

/** The path of a slice from `from` to `to`, fractions of the circle clockwise from the top. */
function arc(from: number, to: number): string {
  if (to - from >= 0.9999) return `M 0 ${-RADIUS} A ${RADIUS} ${RADIUS} 0 1 1 0 ${RADIUS} A ${RADIUS} ${RADIUS} 0 1 1 0 ${-RADIUS} Z`;
  return `M 0 0 L ${at(from, RADIUS).join(" ")} A ${RADIUS} ${RADIUS} 0 ${to - from > 0.5 ? 1 : 0} 1 ${at(to, RADIUS).join(" ")} Z`;
}
