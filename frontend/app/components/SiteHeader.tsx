"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import SearchBox from "./SearchBox";

const NAV = [
  { label: "Home", href: "/" },
  { label: "Companies", href: "/tickers" },
  { label: "Graham finder", href: "/graham-finder" },
  { label: "Portfolio", href: "/portfolio" },
  { label: "Release notes", href: "/releases" },
];

/** Brand, site pages and, away from the home page (which has its own), the search. */
export default function SiteHeader() {
  const path = usePathname();
  return (
    <header className="site">
      <Link className="brand" href="/">
        Draupnir
      </Link>
      <nav aria-label="Site">
        {NAV.map((item) => (
          <Link key={item.href} href={item.href} aria-current={path === item.href ? "page" : undefined}>
            {item.label}
          </Link>
        ))}
      </nav>
      {path !== "/" && <SearchBox />}
    </header>
  );
}
