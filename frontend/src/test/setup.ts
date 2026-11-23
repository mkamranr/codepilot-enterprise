import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, expect } from "vitest";
import { unmatchedRequests } from "./utils";

afterEach(() => {
  cleanup();
  const unmatched = unmatchedRequests.splice(0);
  expect(unmatched, "requests without a mocked route").toEqual([]);
});
