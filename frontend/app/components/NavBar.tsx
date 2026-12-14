"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { NAV_ITEMS, navHref } from "@/lib/nav";

export default function NavBar() {
  const params = useSearchParams();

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
