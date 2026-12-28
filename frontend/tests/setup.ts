import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { navigation } from "./navigation";

vi.mock("next/navigation", () => ({
  useRouter: () => navigation,
  usePathname: () => navigation.path,
  useParams: () => ({ ticker: navigation.path.split("/")[2] }),
  useSearchParams: () => new URLSearchParams(navigation.query),
}));

// Testing Library cleans up by itself only when the test runner's globals are on; they are not here.
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  Object.assign(navigation, { path: "/", query: "" });
  navigation.push.mockReset();
  navigation.replace.mockReset();
});
