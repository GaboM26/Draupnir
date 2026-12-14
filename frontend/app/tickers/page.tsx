import type { Metadata } from "next";
import TickerList from "./TickerList";

export const metadata: Metadata = { title: "Tickers · Draupnir" };

export default function Tickers() {
  return <TickerList />;
}
