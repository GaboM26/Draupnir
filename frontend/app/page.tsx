import StatementsPage from "./components/StatementsPage";

// The statements page: ?ticker=&period= (blank period: the latest loaded).
export default async function Home({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const { ticker = "", period = "" } = await searchParams;
  return <StatementsPage ticker={ticker.trim().toLowerCase()} period={period.trim().toUpperCase()} />;
}
