import type { ReactNode } from "react";

export type Tone = "pass" | "fail" | "neutral";

export default function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

/** A verdict ("Undervalued by 7.2%.") coloured by what it says. */
export function Verdict({ text }: { text: string }) {
  const tone = text.startsWith("Undervalued") ? "pass" : text.startsWith("Overvalued") ? "fail" : "neutral";
  return <Badge tone={tone}>{text.replace(/\.$/, "")}</Badge>;
}
