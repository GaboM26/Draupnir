"use client";
import { useCallback, useEffect, useState } from "react";
import { ApiError, getJson } from "./api";
import type { ApiState } from "./useApi";

/** The same API page for several tickers, one request each, so a slow or failing one does not hold up the others.
 * The states are in the tickers' order; the function asks again for the ones that failed. */
export function useApis<T>(path: string, tickers: string[]): [states: ApiState<T>[], retryFailed: () => void] {
  const [settled, setSettled] = useState<Record<string, ApiState<T>>>({});
  const [attempt, setAttempt] = useState(0);
  const wanted = tickers.join(" ");

  useEffect(() => {
    let current = true;
    for (const ticker of wanted.split(" ").filter(Boolean)) {
      if (settled[ticker]) continue;
      const settle = (state: ApiState<T>) => current && setSettled((before) => ({ ...before, [ticker]: state }));
      getJson<T>(path, { ticker })
        .then((data) => settle({ status: "done", data }))
        .catch((error: unknown) =>
          settle({
            status: "failed",
            error: error instanceof ApiError ? error : new ApiError("The server could not be reached.", 0),
          }),
        );
    }
    return () => {
      current = false;
    };
    // `settled` is read as it was when the tickers or the attempt changed: answers coming in must not ask again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, wanted, attempt]);

  const retryFailed = useCallback(() => {
    setSettled((before) => Object.fromEntries(Object.entries(before).filter(([, state]) => state.status !== "failed")));
    setAttempt((n) => n + 1);
  }, []);

  return [tickers.map((ticker) => settled[ticker] ?? { status: "loading" }), retryFailed];
}
