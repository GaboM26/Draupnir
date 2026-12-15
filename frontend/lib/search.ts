import { getJson } from "./api";
import type { SearchHit } from "./types";

export const search = (text: string) => getJson<SearchHit[]>("search", { q: text });

const normal = (ticker: string) => ticker.trim().toLowerCase().replaceAll(".", "-");

/** Where Enter goes for what was typed: the ticker typed exactly, else the best match, else the text itself when it
 * could be a ticker (its page says whether it is). */
export function pick(hits: SearchHit[], text: string): SearchHit | null {
  const exact = hits.find((hit) => normal(hit.ticker) === normal(text));
  if (exact ?? hits[0]) return exact ?? hits[0];
  return /^[a-z0-9.-]{1,8}$/i.test(text.trim()) ? { ticker: normal(text), name: "", kind: "stock" } : null;
}
