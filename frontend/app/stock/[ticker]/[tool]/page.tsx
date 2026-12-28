import type { Metadata } from "next";
import { notFound } from "next/navigation";
import type { ComponentType } from "react";
import Correlation from "@/app/components/Correlation";
import Financials from "@/app/components/stock/Financials";
import Graham from "@/app/components/stock/Graham";
import Ratios from "@/app/components/stock/Ratios";
import Statements from "@/app/components/stock/Statements";
import Summary from "@/app/components/stock/Summary";
import Valuation from "@/app/components/stock/Valuation";
import { STOCK_TOOLS } from "@/lib/tools";

const PAGES: Record<string, ComponentType> = {
  statements: Statements,
  ratios: Ratios,
  financials: Financials,
  valuation: Valuation,
  graham: Graham,
  summary: Summary,
  correlation: Correlation,
};

export async function generateMetadata({ params }: PageProps<"/stock/[ticker]/[tool]">): Promise<Metadata> {
  const { ticker, tool } = await params;
  const label = STOCK_TOOLS.find((entry) => entry.slug === tool)?.label;
  return { title: label ? `${ticker.toUpperCase()} ${label} · Draupnir` : "Draupnir" };
}

export default async function StockTool({ params }: PageProps<"/stock/[ticker]/[tool]">) {
  const { tool } = await params;
  if (!Object.hasOwn(PAGES, tool)) notFound();
  const Page = PAGES[tool];
  return <Page />;
}
