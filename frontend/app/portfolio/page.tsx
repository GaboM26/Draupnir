import type { Metadata } from "next";
import Portfolio from "./Portfolio";

export const metadata: Metadata = { title: "Portfolio · Draupnir" };

export default function PortfolioPage() {
  return <Portfolio />;
}
