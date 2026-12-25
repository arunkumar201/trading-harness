import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import { researchAnswer } from "@/api/http/analyst-shapes";
import type { ResearchEvent, ResearchOptions, ResearchStep, ToolResult } from "@/api/types";
import { renderPanel, signedInAs, signedInAsOperator } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ResearchPanel } from "./index";

const answer = (data: Record<string, unknown>): ToolResult => ({
  summary: "OK.",
  data,
  source: "Research agents",
  as_of: null,
  synthetic: false,
});
const step = (id: number, name: string, state: ResearchStep["state"], at: string, detail = "") =>
  ({ type: "step", step: { id, step: name, state, detail, at } }) satisfies ResearchEvent;
const RUN = { run_id: "a", symbol: "TCS", question: "", created_at: "2026-12-22T05:00:00Z" };
const OPTIONS: ResearchOptions = {
  model: "gemini",
  depths: [
    { depth: "standard", open: true, reason: null, max_cost_usd: 0.25, rounds: 1, runs_per_day: 9 },
    { depth: "committee", open: true, reason: null, max_cost_usd: 0.6, rounds: 1, runs_per_day: 5 },
  ],
};
const claim = { sources: ["p"], agent: "price", opinion: false, note: null, confidence: "high" };
const REPORT = {
  ...RUN,
  status: "done",
  depth: "committee",
  model: "gemini",
  claims: [
    { ...claim, text: "TCS rose.", side: "for" },
    { ...claim, text: "TCS fell in May.", side: "against" },
  ],
  sources: [
    { id: "p", title: "Prices", provider: "NSE", url: null, as_of: null, available_at: null },
  ].map((source) => ({ ...source, quote: "", synthetic: false })),
  synthetic: false,
  debate: {
    points: [
      { id: "bull-1", side: "for", text: "The rise holds.", claims: [1], answers: null },
      { id: "bear-1", side: "against", text: "May shows a risk.", claims: [2], answers: "bull-1" },
    ],
    risks: [{ text: "It moves a lot.", claims: [] }],
    unsettled: [{ text: "How long the rise lasts.", claims: [1, 2] }],
    invalidation: [{ text: "A new low.", claims: [2] }],
    balance: "mixed",
  },
};

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  usePreferences.setState({ ...usePreferences.getInitialState(), symbol: "TCS" }, true);
  useIntents.setState(useIntents.getInitialState(), true);
});

it("shows each step as it happens, and comes back after a lost connection", async () => {
  let calls = 0;
  async function* streamResearch(): AsyncGenerator<ResearchEvent> {
    calls += 1;
    const steps = ["price", "news", "review"];
    yield { type: "run", status: "running", steps };
    yield step(1, "price", "working", "2026-12-22T05:00:00Z");
    yield step(2, "price", "done", "2026-12-22T05:00:06Z", "5 claims");
    yield step(3, "news", "working", "2026-12-22T05:00:01Z");
    if (calls === 1) throw new ApiError("stream_ended", "Gone.");
    yield step(4, "news", "failed", "2026-12-22T05:00:09Z", "It took longer than 60 seconds.");
    await new Promise(() => {});
  }
  renderPanel(<ResearchPanel />, {
    streamResearch,
    runTool: async (name) =>
      name === "list_research_runs"
        ? answer({ runs: [{ ...RUN, status: "running" }] })
        : answer({ run_id: "a", status: "running" }),
  });
  const items = within(await screen.findByRole("list", { name: "Steps" })).getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "Price researcherDone, 6 s5 claims",
    "News researcherWorking",
    "ReviewerWaiting",
  ]);
  expect(await screen.findByText(/The connection was lost/)).toBeVisible();
  expect(
    await screen.findByText("It took longer than 60 seconds.", {}, { timeout: 3000 }),
  ).toBeVisible();
  expect(screen.getByText("2 of 3 steps are over.")).toBeVisible();
  expect(calls).toBe(2);
});

it("starts a committee with the most it can cost in view", async () => {
  const asked: unknown[] = [];
  const { user } = renderPanel(<ResearchPanel />, {
    getResearchOptions: async () => OPTIONS,
    runTool: async (name, args) => {
      if (name === "start_research") asked.push(args);
      return name === "list_research_runs"
        ? answer({ runs: [] })
        : answer({ run_id: "a", status: "queued" });
    },
  });
  expect(await screen.findByText(/costs \$0\.25 at most/)).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Committee" }));
  expect(screen.getByText(/costs \$0\.60 at most/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Research TCS" }));
  expect(asked).toEqual([{ symbol: "TCS", question: "", depth: "committee" }]);
});

it("says that research is off, and gives only an operator the way to turn it on", async () => {
  const reason = "AI research is switched off. Whoever runs this server can turn it on.";
  const off: ResearchOptions = {
    model: null,
    depths: OPTIONS.depths.map((item) => ({ ...item, open: false, reason })),
  };
  const methods = {
    getResearchOptions: async () => off,
    runTool: async () => answer({ runs: [] }),
  };
  const { unmount } = renderPanel(<ResearchPanel />, { ...methods, ...signedInAs("trader") });
  expect(await screen.findByText(reason)).toBeVisible();
  expect(screen.getByRole("button", { name: "Research TCS" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Turn on AI research" })).toBeNull();
  unmount();
  renderPanel(<ResearchPanel />, { ...methods, ...signedInAsOperator() });
  expect(await screen.findByRole("button", { name: "Turn on AI research" })).toBeVisible();
});

it("shows both sides, the verdict and what would change it, and opens the claim of a point", async () => {
  const { user } = renderPanel(<ResearchPanel />, {
    getResearchOptions: async () => OPTIONS,
    runTool: async (name) =>
      answer(name === "list_research_runs" ? { runs: [{ ...RUN, status: "done" }] } : REPORT),
  });
  expect(await screen.findByRole("note")).toHaveTextContent(
    "The evidence is mixed. This weighs the evidence. It is not advice to buy or sell.",
  );
  expect(screen.getByRole("list", { name: "Bear's points" })).toHaveTextContent(
    "Bear 1, in answer to Bull 1",
  );
  expect(screen.getByRole("list", { name: "What would change this" })).toHaveTextContent(
    "A new low.",
  );
  await user.click(
    within(screen.getByRole("list", { name: "Bear's points" })).getByRole("button", {
      name: "Claim 2",
    }),
  );
  await waitFor(() => expect(document.activeElement).toHaveTextContent("TCS fell in May."));
  expect(window.location.search).toContain("research_view=evidence");

  await user.click(screen.getByRole("button", { name: "Paper sell ticket" }));
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL" });
  expect(useIntents.getState().ticket?.quantity).toBeUndefined();
});

it("reads a report from before there was a committee", () => {
  const { debate: _, depth: __, ...old } = REPORT;
  expect(researchAnswer(old, "").report?.debate).toBeNull();
});
