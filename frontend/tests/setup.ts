import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Testing Library cleans up by itself only when the test runner's globals are on; they are not here.
afterEach(cleanup);
