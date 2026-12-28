"use client";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { securityHref, type SecurityKind, type Tool } from "@/lib/tools";

/** The analysis pages of one stock or fund, the utilities in a menu of their own. A fiscal period chosen on one page is
 * kept on the others. */
export default function ToolNav<Subject>({ kind, ticker, tools, subject }: {
  kind: SecurityKind;
  ticker: string;
  tools: Tool<Subject>[];
  subject: Subject;
}) {
  const path = usePathname();
  const period = useSearchParams().get("period");
  const links = (utility: boolean, onClick?: () => void) =>
    tools
      .filter((tool) => (tool.utility ?? false) === utility && (tool.appliesTo?.(subject) ?? true))
      .map((tool) => {
        const href = securityHref(kind, ticker, tool.slug);
        return (
          <Link
            key={tool.slug}
            href={period ? `${href}?period=${encodeURIComponent(period)}` : href}
            aria-current={path === href ? "page" : undefined}
            onClick={onClick}
          >
            {tool.label}
          </Link>
        );
      });
  const onUtility = tools.some((tool) => tool.utility && path === securityHref(kind, ticker, tool.slug));
  return (
    <nav className="tools" aria-label="Analysis">
      <div className="pages">{links(false)}</div>
      <Utilities current={onUtility}>{(close) => links(true, close)}</Utilities>
    </nav>
  );
}

/** The Utils button and, while open, its links. Closes on a choice, Escape, a click elsewhere or when the focus leaves. */
function Utilities({ current, children }: { current: boolean; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => setOpen(false);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!menu.current?.contains(event.target as Node)) setOpen(false);
    };
    // on the document: Safari gives a clicked button no focus, so the key would not pass through the menu
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div
      className="utilities"
      ref={menu}
      onBlur={(event) => {
        // no new focus: a click on something that takes none, which the pointer listener judges
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) close();
      }}
    >
      <button ref={button} type="button" className={current ? "current" : undefined} aria-expanded={open} onClick={() => setOpen(!open)}>
        Utils <span aria-hidden="true">▾</span>
      </button>
      {open && <div className="menu">{children(close)}</div>}
    </div>
  );
}
