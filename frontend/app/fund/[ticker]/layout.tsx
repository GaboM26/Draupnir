import { notFound } from "next/navigation";
import FundShell from "@/app/components/fund/FundShell";
import { tickerParam } from "@/lib/tools";

export default async function FundLayout({ children, params }: LayoutProps<"/fund/[ticker]">) {
  const ticker = tickerParam((await params).ticker);
  if (!ticker) notFound();
  return <FundShell ticker={ticker}>{children}</FundShell>;
}
