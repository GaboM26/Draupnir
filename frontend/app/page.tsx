import Link from "next/link";
import { RELEASES } from "@/lib/releases";
import ReleaseNotes from "./components/ReleaseNotes";
import SearchBox from "./components/SearchBox";

export default function Home() {
  return (
    <div className="home">
      <section className="hero">
        <h1>What is it worth?</h1>
        <p className="lead">Statements, valuations and ratios for any US-listed stock or ETF, from its own SEC filings.</p>
        <SearchBox large />
      </section>
      <section aria-labelledby="latest">
        <h2 id="latest">Latest release</h2>
        <ReleaseNotes release={RELEASES[0]} />
        <p>
          <Link href="/releases">All release notes</Link>
        </p>
      </section>
    </div>
  );
}
