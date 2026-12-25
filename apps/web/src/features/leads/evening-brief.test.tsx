import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { testApi } from "@/api/sample/testing";
import type { Idea, IdeaBriefs } from "@/api/types";
import { renderPanel } from "@/test/render";

import { LeadsPanel } from "./index";

const makeIdea = (symbol: string, extra: Partial<Idea> = {}): Idea => ({
  rank: 1,
  lead_rank: 2,
  instrument_id: `NSE:${symbol}`,
  symbol,
  name: `${symbol} Limited`,
  close: "100.50",
  invalid_below: "95",
  reasons: ["Closed over its 20-day high."],
  against: ["It has risen for five days."],
  why_not: null,
  proven_for: 1,
  proven_against: 0,
  speaks_for: [
    {
      text: "Its sales <b>grew</b>.",
      opinion: true,
      synthetic: false,
      sources: [
        { title: "A filing", url: "https://example.com/one" },
        { title: "A script", url: "javascript:alert(1)" },
      ],
    },
  ],
  speaks_against: [{ text: "It fell 18% once.", opinion: false, synthetic: true, sources: [] }],
  facts: [],
  unknown: ["Its debt."],
  notes: [],
  synthetic: false,
  ...extra,
});

const makeBrief = (extra: Partial<IdeaBriefs> = {}, ideas = [makeIdea("AAA")]): IdeaBriefs => ({
  synthetic: false,
  stocks: 3,
  waiting_day: null,
  brief: {
    day: "2026-12-22",
    synthetic: false,
    made_at: "2026-12-22T14:00:00Z",
    analysed: true,
    ideas,
  },
  ...extra,
});

async function show(view: IdeaBriefs) {
  const shown = renderPanel(<LeadsPanel />, {
    ...testApi(),
    getIdeas: () => Promise.resolve(view),
  });
  await shown.user.click(await screen.findByRole("button", { name: "Evening brief" }));
  return shown;
}

it("shows what speaks for and against each stock, in the saved order", async () => {
  await show(
    makeBrief({}, [
      makeIdea("AAA"),
      makeIdea("BBB", { rank: 2, lead_rank: 1, why_not: "The AI budget is used up." }),
    ]),
  );
  const cards = await screen.findAllByRole("article");
  expect(cards.map((card) => card.getAttribute("aria-label"))).toEqual(["AAA", "BBB"]);
  const [first, second] = cards as [HTMLElement, HTMLElement];
  const reasons = within(first).getByRole("list", { name: "Research: for it" });
  expect(reasons).toHaveTextContent("Its sales <b>grew</b>.");
  expect(reasons).toHaveTextContent("Not proven.");
  expect(within(reasons).getByRole("link")).toHaveAttribute("href", "https://example.com/one");
  expect(within(first).getByRole("list", { name: "Research: against it" })).toHaveTextContent(
    "Sample data.",
  );
  expect(second).toHaveTextContent("Not researched. The AI budget is used up.");
  expect(screen.getByText("Brief of 22 Dec 2026")).toBeVisible();
});

it("says when there is no brief, none yet or none at all", async () => {
  const { unmount } = await show(makeBrief({ brief: null, waiting_day: "2026-12-23" }));
  expect(await screen.findByText("No brief is saved yet")).toBeVisible();
  expect(screen.getByText(/have no brief yet/)).toHaveTextContent("23 Dec 2026");
  unmount();
  const off = await show(makeBrief({ brief: null, stocks: 0 }));
  expect(await screen.findByText("The evening brief is turned off")).toBeVisible();
  off.unmount();
  await show(makeBrief({}, []));
  expect(await screen.findByText("Nothing to research that day")).toBeVisible();
});

it("works on the sample backend, is marked, and never tells anyone to buy or sell", async () => {
  const { user, container } = renderPanel(<LeadsPanel />, testApi());
  await user.click(await screen.findByRole("button", { name: "Evening brief" }));
  await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(3));
  expect(screen.getAllByText("Sample data").length).toBeGreaterThan(0);
  expect(container).not.toHaveTextContent(/\b(buy|sell|bought|sold|target)\b/i);
});
