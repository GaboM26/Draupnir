import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useIndustry } from "@/lib/useIndustry";
import { answers } from "./answers";

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

afterEach(() => {
  vi.useRealTimers();
});

describe("useIndustry", () => {
  it("stops asking after ten tries, says so, and asks anew by hand", async () => {
    vi.useFakeTimers();
    const pages: Record<string, unknown> = { industry: { state: "loading" } };
    const fetch = answers(pages);
    const { result } = renderHook(() => useIndustry("jpm"));
    for (let i = 0; i < 15; i++) await wait(2_000);
    expect(fetch).toHaveBeenCalledTimes(10);
    expect(result.current[0]).toMatchObject({ status: "failed" });

    pages.industry = { state: "ready", industry: "Banks" };
    act(() => result.current[1]());
    await wait(0);
    expect(result.current[0]).toMatchObject({ status: "done", data: { industry: "Banks" } });
    await wait(60_000);
    expect(fetch).toHaveBeenCalledTimes(11);
  });
});
