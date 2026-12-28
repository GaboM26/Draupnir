import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Correlation from "@/app/components/Correlation";
import { answers } from "./answers";
import { navigation } from "./navigation";

const found = (coefficient: number) => ({
  ticker: "ko", other: "pep", coefficient, months: 2, first: "2026-10-31", last: "2026-11-30",
  returns: [{ month: "2026-10-31", ticker: 0.021, other: -0.01 }, { month: "2026-11-30", ticker: -0.03, other: 0.04 }],
});
const open = (query: string) => Object.assign(navigation, { path: "/stock/ko/correlation", query });

describe("Correlation", () => {
  it("asks for a second ticker before asking the server", () => {
    open("");
    const fetch = answers({});
    render(<Correlation />);
    expect((screen.getByLabelText("Compare with") as HTMLInputElement).required).toBe(true);
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each([
    [0.71, "+0.71", "Strong: they mostly moved together"],
    [0.699, "+0.70", "Strong: they mostly moved together"],
    [-0.45, "-0.45", "Moderate: they tended to move in opposite directions"],
    [-0.1, "-0.10", "Weak: little link between their monthly moves"],
  ])("puts %f in words", async (coefficient, shown, words) => {
    open("with=pep");
    answers({ "correlation?ticker=ko&with=pep": found(coefficient) });
    render(<Correlation />);
    expect((await screen.findByText(words)).closest("dd")!.textContent).toBe(shown + words);
  });

  it("draws a dot per month, names the one pointed at and lists them all", async () => {
    open("with=pep");
    answers({ correlation: found(0.5) });
    render(<Correlation />);
    const chart = await screen.findByRole("img", { name: "Monthly returns of KO against PEP, correlation +0.50" });
    const dots = chart.querySelectorAll("circle");
    expect(dots).toHaveLength(2);
    chart.getBoundingClientRect = () => new DOMRect(0, 0, 640, 420); // the chart's own units
    // MouseEvent: jsdom's PointerEvent support varies; React only reads the type and position
    const at = { bubbles: true, clientX: Number(dots[0].getAttribute("cx")) + 3, clientY: Number(dots[0].getAttribute("cy")) };
    fireEvent(chart, new MouseEvent("pointermove", at));
    expect(screen.getByText("October 2026: KO +2.1%, PEP -1.0%")).toBeTruthy();
    fireEvent.pointerLeave(chart, { pointerType: "touch" }); // a tap's finger lifting
    expect(screen.getByText("October 2026: KO +2.1%, PEP -1.0%")).toBeTruthy();
    fireEvent.pointerLeave(chart, { pointerType: "mouse" });
    expect(screen.queryByText("October 2026: KO +2.1%, PEP -1.0%")).toBeNull();
    expect(screen.getByRole("rowheader", { name: "November 2026", hidden: true }).closest("tr")!.textContent).toBe("November 2026-3.0%4.0%");
  });

  it("keeps the fiscal period of the other pages", () => {
    open("period=2025Q4");
    answers({});
    const { container } = render(<Correlation />);
    expect(new FormData(container.querySelector("form")!).get("period")).toBe("2025Q4");
  });

  it("says why there is none", async () => {
    open("with=new");
    answers({ correlation: [404, { error: "KO and NEW share 5 months of prices" }] });
    render(<Correlation />);
    expect((await screen.findByRole("alert")).textContent).toContain("share 5 months");
  });
});
