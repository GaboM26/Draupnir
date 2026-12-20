/** The address's query with one parameter set (or taken out, with null) and the others kept. */
export function withParam(query: URLSearchParams, key: string, value: string | null): string {
  const next = new URLSearchParams(query);
  if (value === null) next.delete(key);
  else next.set(key, value);
  return `?${next}`;
}
