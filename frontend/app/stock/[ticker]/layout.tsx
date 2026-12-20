import { notFound } from "next/navigation";
import StockShell from "@/app/components/stock/StockShell";
import { tickerParam } from "@/lib/tools";

export default async function StockLayout({ children, params }: LayoutProps<"/stock/[ticker]">) {
  const ticker = tickerParam((await params).ticker);
  if (!ticker) notFound();
  return <StockShell ticker={ticker}>{children}</StockShell>;
}
