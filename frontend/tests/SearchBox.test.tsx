import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SearchBox from "@/app/components/SearchBox";
import { pick } from "@/lib/search";
import { answers } from "./answers";
import { navigation } from "./navigation";

const JPM = { ticker: "jpm", name: "JPMorgan Chase & Co.", kind: "stock" as const };
const JEPI = { ticker: "jepi", name: "JPMorgan Equity Premium Income ETF", kind: "fund" as const };

const type = (text: string) => fireEvent.change(screen.getByRole("combobox"), { target: { value: text } });
const submit = () => fireEvent.submit(screen.getByRole("search"));

describe("SearchBox", () => {
  it("suggests as you type and opens a fund on its own pages", async () => {
    answers({ search: [JPM, JEPI] });
    render(<SearchBox />);
    type("jpmorgan");
    fireEvent.click(await screen.findByRole("option", { name: /JEPI/ }));
    expect(navigation.push).toHaveBeenCalledWith("/fund/jepi/overview");
  });

  it("opens the highlighted suggestion with the keyboard", async () => {
    answers({ search: [JPM, JEPI] });
    render(<SearchBox />);
    type("jp");
    await screen.findAllByRole("option");
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "ArrowUp" }); // wraps to the last one
    submit();
    expect(navigation.push).toHaveBeenCalledWith("/fund/jepi/overview");
  });

  it("opens the best match on Enter, before any suggestion is shown", async () => {
    answers({ search: [JEPI, JPM] });
    render(<SearchBox />);
    type("JPM");
    submit();
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/stock/jpm/statements"));
  });

  it("opens nothing when the answer comes after leaving the page", async () => {
    let answer: (response: Response) => void = () => {};
    vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => (answer = resolve)));
    const { rerender } = render(<SearchBox />);
    type("JPM");
    submit();
    navigation.path = "/releases";
    rerender(<SearchBox />);
    expect(screen.getByRole<HTMLInputElement>("combobox").readOnly).toBe(false);
    navigation.path = "/"; // back on the same page: still a later visit
    rerender(<SearchBox />);
    await act(async () => answer(new Response(JSON.stringify([JPM]))));
    expect(navigation.push).not.toHaveBeenCalled();
  });

  it("says when nothing matches", async () => {
    answers({ search: [] });
    render(<SearchBox />);
    type("no such company");
    submit();
    expect((await screen.findByRole("alert")).textContent).toContain("no such company");
    expect(navigation.push).not.toHaveBeenCalled();
  });
});

describe("pick", () => {
  it("falls back to the text as a ticker when the search is down", () => {
    expect(pick([], "BRK.B")).toMatchObject({ ticker: "brk-b", kind: "stock" });
    expect(pick([], "two words")).toBeNull();
  });
});
