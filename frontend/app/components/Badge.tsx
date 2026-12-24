import type { ReactNode } from "react";

export type Tone = "pass" | "fail" | "neutral";

export default function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

/** What a verdict ("Undervalued by 7.2%.") says of the price. */
export function verdictTone(text: string): Tone {
  return text.startsWith("Undervalued") ? "pass" : text.startsWith("Overvalued") ? "fail" : "neutral";
}

/** A verdict ("Undervalued by 7.2%.") coloured by what it says. */
export function Verdict({ text }: { text: string }) {
  return <Badge tone={verdictTone(text)}>{text.replace(/\.$/, "")}</Badge>;
}
