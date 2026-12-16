"use client";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { securityHref, type SecurityKind, type Tool } from "@/lib/tools";

/** The analysis pages of one stock or fund. A fiscal period chosen on one page is kept on the others. */
export default function ToolNav<Subject>({ kind, ticker, tools, subject }: {
  kind: SecurityKind;
  ticker: string;
  tools: Tool<Subject>[];
  subject: Subject;
}) {
  const path = usePathname();
  const period = useSearchParams().get("period");
  return (
    <nav className="tools" aria-label="Analysis">
      {tools
        .filter((tool) => tool.appliesTo?.(subject) ?? true)
        .map((tool) => {
          const href = securityHref(kind, ticker, tool.slug);
          return (
            <Link
              key={tool.slug}
              href={period ? `${href}?period=${encodeURIComponent(period)}` : href}
              aria-current={path === href ? "page" : undefined}
            >
              {tool.label}
            </Link>
          );
        })}
    </nav>
  );
}
