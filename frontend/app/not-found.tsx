import Link from "next/link";

export default function NotFound() {
  return (
    <>
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. <Link href="/">Search for a stock or ETF</Link>.
      </p>
    </>
  );
}
