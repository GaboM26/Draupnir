import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useApi } from "@/lib/useApi";

afterEach(() => vi.unstubAllGlobals());

describe("useApi", () => {
  it("drops an older answer that arrives after a newer one", async () => {
    const pending: Record<string, (body: unknown) => void> = {};
    vi.stubGlobal("fetch", vi.fn((url: string) => new Promise<Response>((resolve) => {
      pending[url] = (body) => resolve(new Response(JSON.stringify(body)));
    })));
    const { result, rerender } = renderHook(({ ticker }) => useApi<string>("statements", { ticker }), {
      initialProps: { ticker: "ko" },
    });
    rerender({ ticker: "pep" });
    await act(async () => pending["/api/statements?ticker=pep"]("PEP page"));
    await act(async () => pending["/api/statements?ticker=ko"]("KO page"));
    expect(result.current[0]).toEqual({ status: "done", data: "PEP page" });
  });

  it("asks again on retry, after a failure", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(new Response("<html>Bad gateway</html>", { status: 502 }))
      .mockResolvedValueOnce(new Response(JSON.stringify("KO page")));
    vi.stubGlobal("fetch", fetch);
    const { result } = renderHook(() => useApi<string>("statements", { ticker: "ko" }));
    await waitFor(() => expect(result.current[0].status).toBe("failed"));
    act(() => result.current[1]());
    await waitFor(() => expect(result.current[0]).toEqual({ status: "done", data: "KO page" }));
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
