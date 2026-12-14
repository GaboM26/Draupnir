"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { NAV_ITEMS, navHref } from "@/lib/nav";

/** The header: brand and page links, carrying over the loaded company. */
export function NavLinks({ query }: { query: string }) {
  const params = new URLSearchParams(query);
  return (
    <header>
      <Link className="brand" href="/">
        Draupnir
      </Link>
      <nav>
        {NAV_ITEMS.map((item) => (
          <Link key={item.href} href={navHref(item, params)}>
            {item.label}
          </Link>
        ))}
      </nav>
    </header>
  );
}

export default function NavBar() {
  const params = useSearchParams();
  return <NavLinks query={params.toString()} />;
}
