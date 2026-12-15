"use client";
import { useCallback, useEffect, useState } from "react";
import { ApiError, apiUrl, getJson } from "./api";

export type ApiState<T> =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; data: T }
  | { status: "failed"; error: ApiError };

type Settled<T> = { request: string } & ({ data: T; error?: never } | { error: ApiError; data?: never });

/** An API page for a client component, a function that asks again and how many times it was
 * asked; `path` null = nothing to ask yet. A newer
 * request replaces an older one: an older answer that arrives late is dropped. */
export function useApi<T>(
  path: string | null,
  query: Record<string, string | undefined> = {},
): [state: ApiState<T>, retry: () => void, asks: number] {
  const url = path === null ? null : apiUrl(path, query);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const request = `${attempt} ${url}`;
  const [settled, setSettled] = useState<Settled<T> | null>(null);

  useEffect(() => {
    if (path === null) return;
    let current = true;
    getJson<T>(path, query)
      .then((data) => current && setSettled({ request, data }))
      .catch((error: unknown) => {
        if (!current) return;
        const failure = error instanceof ApiError ? error : new ApiError("The server could not be reached.", 0);
        setSettled({ request, error: failure });
      });
    return () => {
      current = false;
    };
    // `request` covers `path`, `query` and `attempt`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  if (url === null) return [{ status: "idle" }, retry, 0];
  if (settled === null || settled.request !== request) return [{ status: "loading" }, retry, attempt + 1];
  const state: ApiState<T> = settled.error
    ? { status: "failed", error: settled.error }
    : { status: "done", data: settled.data as T };
  return [state, retry, attempt + 1];
}
