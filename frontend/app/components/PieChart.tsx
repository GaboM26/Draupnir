import type { KeyboardEvent } from "react";
import { share } from "@/lib/format";

export interface PieSlice {
  name: string;
  weight: number;
  color: string;
  onSelect?: () => void;
}

/** A pie of the slices with a positive weight; a slice with `onSelect` is a button. The figures belong in a table beside it. */
export default function PieChart({ slices, label }: { slices: PieSlice[]; label: string }) {
  const shown = slices.filter((slice) => slice.weight > 0);
  const total = shown.reduce((sum, slice) => sum + slice.weight, 0);
  const bounds = shown.reduce((ends, slice) => [...ends, ends[ends.length - 1] + slice.weight / total], [0]);
  return (
    <svg className="pie" viewBox="-1.05 -1.05 2.1 2.1" role="group" aria-label={label}>
      {shown.map((slice, i) => {
        const select = slice.onSelect;
        const onKeyDown = (event: KeyboardEvent) => {
          if (select && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            select();
          }
        };
        return (
          <path
            key={slice.name}
            d={arc(bounds[i], bounds[i + 1])}
            fill={slice.color}
            role={select ? "button" : "img"}
            tabIndex={select ? 0 : undefined}
            aria-label={`${slice.name} ${share(slice.weight)}`}
            onClick={select}
            onKeyDown={onKeyDown}
          >
            <title>{`${slice.name}: ${share(slice.weight)}`}</title>
          </path>
        );
      })}
    </svg>
  );
}

/** The path of a slice from `from` to `to`, fractions of the circle clockwise from the top. */
function arc(from: number, to: number): string {
  if (to - from >= 0.9999) return "M 0 -1 A 1 1 0 1 1 0 1 A 1 1 0 1 1 0 -1 Z";
  const point = (fraction: number) => {
    const angle = 2 * Math.PI * fraction - Math.PI / 2;
    return `${Math.cos(angle).toFixed(4)} ${Math.sin(angle).toFixed(4)}`;
  };
  return `M 0 0 L ${point(from)} A 1 1 0 ${to - from > 0.5 ? 1 : 0} 1 ${point(to)} Z`;
}
