/** A page's query parameter as one string: the first when repeated (?ticker=ko&ticker=pep), "" when missing. */
export function param(value: string | string[] | undefined): string {
  return ((Array.isArray(value) ? value[0] : value) ?? "").trim();
}

export type SearchParams = Promise<Record<string, string | string[] | undefined>>;
