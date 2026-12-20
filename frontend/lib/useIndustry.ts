"use client";
import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";
import type { IndustryComparison } from "./types";
import { type ApiState, useApi } from "./useApi";

const PAUSE_MS = 2_000; // the server already waits before it answers "loading"
const MAX_ASKS = 10;

/** The company's industry medians. The server answers "loading" when an industry takes longer than one request may:
 * asked again until it is ready, up to MAX_ASKS times; then it counts as failed, and the function asks anew. */
export function useIndustry(ticker: string): [ApiState<IndustryComparison>, retry: () => void] {
  const [state, retry, asks] = useApi<IndustryComparison>("industry", { ticker });
  const loading = state.status === "done" && state.data.state === "loading";
  const [from, setFrom] = useState(0); // asks made before the last retry by hand
  const again = loading && asks - from < MAX_ASKS;
  useEffect(() => {
    if (!again) return;
    const timer = setTimeout(retry, PAUSE_MS);
    return () => clearTimeout(timer);
  }, [again, asks, retry]);
  const retryByHand = useCallback(() => {
    setFrom(asks);
    retry();
  }, [asks, retry]);
  if (again) return [{ status: "loading" }, retryByHand];
  if (loading) return [{ status: "failed", error: new ApiError("they are taking too long to load", 0) }, retryByHand];
  return [state, retryByHand];
}
