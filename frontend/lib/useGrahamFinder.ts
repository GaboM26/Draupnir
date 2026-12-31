"use client";
import { useCallback, useEffect, useState } from "react";
import { ApiError, getJson, postForm } from "./api";
import type { FinderStatus } from "./types";

const PATH = "graham/finder";
const PAUSE_MS = 5_000;

/** The Graham finder's status, asked again every few seconds while a search runs. The last answer stays while the next
 * is on its way. After an error it is not asked again until `retry` or `start`. */
export function useGrahamFinder() {
  const [status, setStatus] = useState<FinderStatus | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [asks, setAsks] = useState(0);

  const settle = useCallback((answer: Promise<FinderStatus>, wanted: () => boolean = () => true) => {
    answer
      .then((next) => {
        if (!wanted()) return;
        setStatus(next);
        setError(null);
      })
      .catch((failure: unknown) => {
        if (wanted()) setError(failure instanceof ApiError ? failure : new ApiError("The server could not be reached.", 0));
      });
  }, []);

  useEffect(() => {
    let current = true;
    settle(getJson<FinderStatus>(PATH), () => current);
    return () => {
      current = false;
    };
  }, [asks, settle]);

  const retry = useCallback(() => setAsks((n) => n + 1), []);
  useEffect(() => {
    if (!status?.running || error) return;
    const timer = setTimeout(retry, PAUSE_MS);
    return () => clearTimeout(timer);
  }, [status, error, retry]);

  const start = useCallback(() => settle(postForm<FinderStatus>(PATH, new FormData())), [settle]);
  return { status, error, retry, start };
}
