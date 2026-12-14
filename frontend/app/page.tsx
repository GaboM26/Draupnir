import type { Metadata } from "next";
import { param, type SearchParams } from "@/lib/params";
import StatementsPage from "./components/StatementsPage";

export async function generateMetadata({ searchParams }: { searchParams: SearchParams }): Promise<Metadata> {
  const query = await searchParams;
  const title = [param(query.ticker).toUpperCase(), param(query.period).toUpperCase()].filter(Boolean).join(" ");
  return { title: title ? `${title} · Draupnir` : "Draupnir" };
}

// The statements page: ?ticker=&period= (blank period: the latest loaded).
export default async function Home({ searchParams }: { searchParams: SearchParams }) {
  const query = await searchParams;
  return <StatementsPage ticker={param(query.ticker).toLowerCase()} period={param(query.period).toUpperCase()} />;
}
