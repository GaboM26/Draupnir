import type { Metadata } from "next";
import TickerList from "./TickerList";

export const metadata: Metadata = { title: "All companies · Draupnir" };

export default function Tickers() {
  return <TickerList />;
}
