import type { Metadata } from "next";
import { notFound } from "next/navigation";
import type { ComponentType } from "react";
import Correlation from "@/app/components/Correlation";
import Bonds from "@/app/components/fund/Bonds";
import Breakdown from "@/app/components/fund/Breakdown";
import Holdings from "@/app/components/fund/Holdings";
import Overview from "@/app/components/fund/Overview";
import Risk from "@/app/components/fund/Risk";
import { FUND_TOOLS } from "@/lib/tools";

const PAGES: Record<string, ComponentType> = {
  overview: Overview,
  bonds: Bonds,
  holdings: Holdings,
  breakdown: Breakdown,
  risk: Risk,
  correlation: Correlation,
};

export async function generateMetadata({ params }: PageProps<"/fund/[ticker]/[tool]">): Promise<Metadata> {
  const { ticker, tool } = await params;
  const label = FUND_TOOLS.find((entry) => entry.slug === tool)?.label;
  return { title: label ? `${ticker.toUpperCase()} ${label} · Draupnir` : "Draupnir" };
}

export default async function FundTool({ params }: PageProps<"/fund/[ticker]/[tool]">) {
  const { tool } = await params;
  if (!Object.hasOwn(PAGES, tool)) notFound();
  const Page = PAGES[tool];
  return <Page />;
}
