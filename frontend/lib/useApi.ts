"use client";
import { useEffect, useState } from "react";
import { ApiError, apiUrl, getJson } from "./api";

export type ApiState<T> =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; data: T }
  | { status: "failed"; error: ApiError };

type Settled<T> = { url: string } & ({ data: T; error?: never } | { error: ApiError; data?: never });

/** An API page for a client component; `path` null = nothing to ask yet. A newer request replaces an older one. */
export function useApi<T>(path: string | null, query: Record<string, string | undefined> = {}): ApiState<T> {
  const url = path === null ? null : apiUrl(path, query);
  const [settled, setSettled] = useState<Settled<T> | null>(null);

  useEffect(() => {
    if (path === null || url === null) return;
    let current = true;
    getJson<T>(path, query)
      .then((data) => current && setSettled({ url, data }))
      .catch((error: unknown) => {
        if (!current) return;
        const failure = error instanceof ApiError ? error : new ApiError("The server could not be reached.", 0);
        setSettled({ url, error: failure });
      });
    return () => {
      current = false;
    };
    // `url` covers `path` and `query`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);

  if (url === null) return { status: "idle" };
  if (settled === null || settled.url !== url) return { status: "loading" };
  return settled.error ? { status: "failed", error: settled.error } : { status: "done", data: settled.data as T };
}
