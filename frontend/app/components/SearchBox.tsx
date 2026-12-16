"use client";
import { usePathname, useRouter } from "next/navigation";
import { type FormEvent, type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { pick, search } from "@/lib/search";
import { securityHref } from "@/lib/tools";
import type { SearchHit } from "@/lib/types";

const PAUSE_MS = 200; // between the last key and the search

/** Search for a stock or ETF: suggestions as you type, Enter opens the highlighted one or the best match. */
export default function SearchBox({ large = false }: { large?: boolean }) {
  const router = useRouter();
  const id = useId();
  const [text, setText] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  // the page the box is on, null once it is gone: an answer to Enter that comes after leaving it opens nothing
  const path = usePathname();
  const here = useRef<string | null>(null);
  useEffect(() => {
    here.current = path;
    return () => {
      here.current = null;
    };
  }, [path]);

  useEffect(() => {
    const typed = text.trim();
    if (!typed) return;
    let current = true;
    const timer = setTimeout(() => {
      search(typed)
        .catch(() => []) // no suggestions; Enter still works, and the page it opens says what is wrong
        .then((found) => {
          if (!current) return;
          setHits(found);
          setActive(-1);
        });
    }, PAUSE_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [text]);

  function type(value: string) {
    setText(value);
    setOpen(true);
    setActive(-1);
    setProblem("");
    if (!value.trim()) setHits([]);
  }

  function go(hit: SearchHit) {
    type("");
    setOpen(false);
    router.push(securityHref(hit.kind, hit.ticker));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const typed = text.trim();
    if (!typed || busy) return;
    if (open && hits[active]) return go(hits[active]);
    // the suggestions on screen may be for an earlier text: ask for this one
    setBusy(true);
    const asked = here.current;
    const hit = pick(await search(typed).catch(() => []), typed);
    setBusy(false);
    if (here.current !== asked) return;
    if (hit) go(hit);
    else setProblem(`No stock or ETF matches "${typed}".`);
  }

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape") setOpen(false);
    if (!hits.length || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
    event.preventDefault();
    setOpen(true);
    const step = event.key === "ArrowDown" ? 1 : -1;
    setActive(active < 0 && step < 0 ? hits.length - 1 : (active + step + hits.length) % hits.length);
  }

  const shown = open && hits.length > 0;
  return (
    <form className={large ? "search large" : "search"} role="search" onSubmit={submit}>
      <input
        type="text"
        role="combobox"
        aria-label="Search for a stock or ETF"
        aria-expanded={shown}
        aria-controls={`${id}-hits`}
        aria-autocomplete="list"
        aria-activedescendant={shown && active >= 0 ? `${id}-${active}` : undefined}
        placeholder={large ? "Ticker or name, e.g. JPM or Vanguard Total" : "Search stocks and ETFs"}
        autoComplete="off"
        autoCapitalize="off"
        spellCheck={false}
        maxLength={60}
        readOnly={busy}
        value={text}
        onChange={(event) => type(event.target.value)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {large && (
        <button type="submit" disabled={busy}>
          {busy ? "Searching…" : "Analyze"}
        </button>
      )}
      <ul id={`${id}-hits`} role="listbox" aria-label="Matches" hidden={!shown}>
        {hits.map((hit, i) => (
          <li
            key={hit.ticker}
            id={`${id}-${i}`}
            role="option"
            aria-selected={i === active}
            onMouseDown={(event) => event.preventDefault()} // keeps the focus, so the list is still there on click
            onClick={() => go(hit)}
          >
            <strong>{hit.ticker.toUpperCase()}</strong>
            <span>{hit.name}</span>
            <small>{hit.kind === "fund" ? "ETF" : "Stock"}</small>
          </li>
        ))}
      </ul>
      {problem && (
        <p className="message" role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}
