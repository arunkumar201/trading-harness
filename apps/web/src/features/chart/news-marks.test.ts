import { expect, it } from "vitest";

import { ist, makeBar } from "./fixtures";
import { newsByBar } from "./news-marks";

it("puts news on the bar where the price could first react, and leaves out the rest", () => {
  const [first, second] = [ist("2026-12-21T15:25"), ist("2026-12-22T09:15")];
  const bars = [makeBar(first, 100), makeBar(second, 100)];
  const news = [
    { title: "In the session", at: "2026-12-21T15:27:00+05:30" },
    { title: "At night", at: "2026-12-21T23:00:00+05:30" },
    { title: "At dawn", at: "2026-12-22T06:00:00+05:30" },
    { title: "Before the chart", at: "2026-12-01T10:00:00+05:30" },
    { title: "No bar yet", at: "2026-12-22T18:00:00+05:30" },
    { title: "No date", at: "soon" },
  ];
  expect([...newsByBar(news, bars, "5m")]).toEqual([
    [first, ["In the session"]],
    [second, ["At night", "At dawn"]],
  ]);
});
