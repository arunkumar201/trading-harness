import { expect, it } from "vitest";

import { safeUrl } from "./safe-url";

it("keeps only https links", () => {
  expect(safeUrl("https://example.com/a")).toBe("https://example.com/a");
  for (const url of [
    "http://example.com",
    "javascript:alert(1)",
    "data:text/html,x",
    "/a",
    "",
    null,
  ]) {
    expect(safeUrl(url)).toBeNull();
  }
});
