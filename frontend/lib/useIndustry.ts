"use client";
import { useEffect } from "react";
import type { IndustryComparison } from "./types";
import { type ApiState, useApi } from "./useApi";

const PAUSE_MS = 2_000; // the server already waits before it answers "loading"
const MAX_ASKS = 10;

/** The company's industry medians. The server answers "loading" when an industry takes longer than one request may:
 * asked again until it is ready, up to MAX_ASKS times. */
export function useIndustry(ticker: string): ApiState<IndustryComparison> {
  const [state, retry, asks] = useApi<IndustryComparison>("industry", { ticker });
  const loading = state.status === "done" && state.data.state === "loading";
  const again = loading && asks < MAX_ASKS;
  useEffect(() => {
    if (!again) return;
    const timer = setTimeout(retry, PAUSE_MS);
    return () => clearTimeout(timer);
  }, [again, asks, retry]);
  return again ? { status: "loading" } : state;
}
