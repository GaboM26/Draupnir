import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiUrl, getJson } from "@/lib/api";

function answer(status: number, body: unknown) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  vi.stubGlobal("fetch", vi.fn(async () => new Response(text, { status })));
}

afterEach(() => vi.unstubAllGlobals());

describe("apiUrl", () => {
  it("leaves blank parameters out", () => {
    expect(apiUrl("statements", { ticker: "ko", period: "" })).toBe("/api/statements?ticker=ko");
    expect(apiUrl("tickers")).toBe("/api/tickers");
  });
});

describe("getJson", () => {
  it("returns the page", async () => {
    answer(200, [{ ticker: "ko", name: "COCA COLA CO" }]);
    await expect(getJson("tickers")).resolves.toEqual([{ ticker: "ko", name: "COCA COLA CO" }]);
  });

  it("throws the API's message, and the fund ticker when the ticker is a fund", async () => {
    answer(404, { error: "SPY is a fund, not an operating company.", fund_ticker: "spy" });
    const error = await getJson("statements", { ticker: "spy" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ message: "SPY is a fund, not an operating company.", status: 404, fundTicker: "spy" });
  });

  it("says so when the answer is not the API's (proxy error page)", async () => {
    answer(502, "<html>Bad gateway</html>");
    await expect(getJson("tickers")).rejects.toMatchObject({ message: "The server answered 502.", status: 502 });
  });
});
