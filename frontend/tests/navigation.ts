import { vi } from "vitest";

/** What the next/navigation mock answers, set by each test. */
export const navigation = { path: "/", query: "", push: vi.fn(), replace: vi.fn() };
