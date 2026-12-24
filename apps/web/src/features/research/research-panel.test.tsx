import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { ResearchStatus, ToolResult } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ResearchPlanView } from "@/features/chat/cards/work";
import { ResearchPanel } from "./index";

const answer = (data: Record<string, unknown>, summary = "OK."): ToolResult => ({
  summary,
  data,
  source: "Research agents",
  as_of: null,
  synthetic: false,
});
const run = (run_id: string, status: ResearchStatus, symbol = "TCS") => ({
  run_id,
  symbol,
  question: "",
  status,
  created_at: "2026-12-22T05:00:00Z",
});
const source = (id: string, extra: object = {}) => ({
  id,
  title: `Title of ${id}`,
  quote: "Its own words",
  url: "https://news.example/a",
  as_of: "2026-12-21",
  available_at: "2026-12-22T05:00:00Z",
  provider: "Test Wire",
  content_sha256: null,
  synthetic: false,
  ...extra,
});
/** As packages/research wrote it before claims had a side. */
const report = (extra: object = {}) => ({
  run_id: "a",
  status: "done",
  symbol: "TCS",
  question: "Is it dear?",
  created_at: "2026-12-22T05:01:00Z",
  model: "test-model",
  claims: [
    {
      text: "TCS won a contract.",
      sources: ["news-1", "price-1"],
      agent: "news",
      opinion: true,
      note: "One paper only.",
    },
    {
      text: "TCS closed higher.",
      sources: ["price-1"],
      agent: "price",
      opinion: false,
      note: null,
    },
  ],
  sources: [source("news-1"), source("price-1", { url: null, as_of: null })],
  removed: ["The reviewer rejected it: TCS will double."],
  warnings: ["The market researcher did not finish."],
  synthetic: false,
  usage: { model_calls: 4 },
  ...extra,
});

type Tools = Record<string, (args: Record<string, unknown>) => ToolResult>;

/** A backend with these tools. Any other one is an error that says its name. */
function backend(tools: Tools) {
  const runTool = vi.fn<HarnessApi["runTool"]>(async (name, args) => {
    const tool = tools[name];
    if (!tool) throw new ApiError("tool_error", `No ${name} in this test.`, 400);
    return tool(args as Record<string, unknown>);
  });
  return { runTool };
}
const withReport = (extra?: object) =>
  backend({
    list_research_runs: () => answer({ runs: [run("a", "done")] }),
    get_research_report: () => answer(report(extra)),
  });

beforeEach(() => {
  usePreferences.setState({ ...usePreferences.getInitialState(), symbol: "TCS" }, true);
  useIntents.setState(useIntents.getInitialState(), true);
});

it("starts research on the selected stock and opens it", async () => {
  const runs: ReturnType<typeof run>[] = [];
  const api = backend({
    list_research_runs: () => answer({ runs: [...runs] }),
    start_research: () => {
      runs.push(run("new", "queued"));
      return answer({ run_id: "new", status: "queued" });
    },
    get_research_report: () =>
      answer({ run_id: "new", status: "queued" }, "Research on TCS is queued."),
  });
  const { user } = renderPanel(<ResearchPanel />, api);
  expect(await screen.findByText("No research to show")).toBeVisible();
  expect(await screen.findByText("Research you start is listed here.")).toBeVisible();

  await user.type(
    screen.getByRole("textbox", { name: /^Question about TCS/ }),
    " Is it dear? {Enter}",
  );
  expect(api.runTool).toHaveBeenCalledWith(
    "start_research",
    { symbol: "TCS", question: "Is it dear?" },
    expect.anything(),
  );
  expect(await screen.findByText("Research on TCS is queued.")).toBeVisible();
  expect(await screen.findByRole("button", { name: /^TCS NSE\s*Waiting/ })).toHaveAttribute(
    "aria-current",
    "true",
  );
  expect(screen.getByRole("textbox", { name: /^Question/ })).toHaveValue("");
});

it("says why the backend refused to start, and keeps the question", async () => {
  const api = backend({
    list_research_runs: () => answer({ runs: [] }),
    start_research: () => {
      throw new ApiError("tool_error", "Today's limit of 20 research runs is used up.", 400);
    },
  });
  const { user } = renderPanel(<ResearchPanel />, api);
  await user.type(screen.getByRole("textbox", { name: /^Question/ }), "Why?");
  await user.click(screen.getByRole("button", { name: "Research TCS" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("limit of 20 research runs");
  expect(screen.getByRole("textbox", { name: /^Question/ })).toHaveValue("Why?");
});

it("shows claims with their sources and dates, what was taken out, and the limits", async () => {
  const { user } = renderPanel(<ResearchPanel />, withReport());
  const claims = within(await screen.findByRole("list", { name: "Other claims" })).getAllByRole(
    "listitem",
  );
  expect(claims).toHaveLength(2);
  expect(claims[0]).toHaveTextContent("TCS won a contract.");
  expect(claims[0]).toHaveTextContent("Opinion");
  expect(claims[0]).toHaveTextContent("Note: One paper only.");
  expect(claims[1]).toHaveTextContent("Shown by its sources");
  expect(claims[1]).toHaveTextContent("Source 2, no date given");
  expect(screen.getByRole("list", { name: "Taken out" })).toHaveTextContent("TCS will double.");
  expect(screen.getByRole("list", { name: "Limits" })).toHaveTextContent(
    "The market researcher did not finish.",
  );
  expect(screen.queryByText("Sample data")).toBeNull();

  const sources = within(screen.getByRole("list", { name: "Sources" })).getAllByRole("listitem");
  const links = within(screen.getByRole("list", { name: "Sources" })).getAllByRole("link");
  expect(sources[0]).toHaveTextContent("Dated 21 Dec 2026");
  expect(sources[0]).toHaveTextContent("First seen 22 Dec 2026");
  expect(sources[0]).toHaveTextContent("news.example");
  expect(links.map((link) => link.getAttribute("href"))).toEqual(["https://news.example/a"]);

  screen.getByRole("button", { name: "Source 1, 21 Dec 2026" }).focus();
  await user.keyboard("{Enter}");
  expect(sources[0]).toHaveFocus();
});

it("sets the claims against the stock beside those for it, and ends with points to weigh", async () => {
  const claim = { sources: ["price-1"], agent: "price", opinion: false, note: null };
  renderPanel(
    <ResearchPanel />,
    withReport({
      claims: [
        { ...claim, text: "TCS fell in May.", side: "against", confidence: "medium" },
        { ...claim, text: "TCS rose in June.", side: "for", confidence: "high" },
      ],
      points_to_weigh: ["What speaks against TCS: TCS fell in May."],
    }),
  );
  const against = await screen.findByRole("list", { name: "Claims against the stock" });
  expect(against).toHaveTextContent("TCS fell in May.");
  expect(against).toHaveTextContent("Confidence: medium");
  expect(against).not.toHaveTextContent("June");
  const speaksFor = screen.getByRole("list", { name: "Claims for the stock" });
  expect(speaksFor).toHaveTextContent("TCS rose in June.");
  expect(speaksFor).toHaveTextContent("Confidence: high");
  expect(screen.queryByRole("list", { name: "Other claims" })).toBeNull();
  expect(screen.getByRole("list", { name: "Points to weigh" })).toHaveTextContent(
    "What speaks against TCS: TCS fell in May.",
  );
});

it("shows outside text as text, and links only to https", async () => {
  const hostile = `<img src=x onerror="alert(1)"> [buy](https://evil.example)`;
  const { container } = renderPanel(
    <ResearchPanel />,
    withReport({
      claims: [
        { text: hostile, sources: ["s", "gone"], agent: "news", opinion: true, note: hostile },
      ],
      sources: [source("s", { title: hostile, quote: hostile, url: "javascript:alert(1)" })],
      removed: [hostile],
      warnings: [hostile],
      synthetic: true,
    }),
  );
  expect(await screen.findAllByText(hostile)).toHaveLength(5);
  expect(container.querySelector("img")).toBeNull();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByText("Source missing")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
});

it("stops a run that is under way", async () => {
  let status: ResearchStatus = "running";
  const api = backend({
    list_research_runs: () => answer({ runs: [run("a", status)] }),
    get_research_report: () => answer({ run_id: "a", status }, `Research on TCS is ${status}.`),
    cancel_research: () => {
      status = "cancelled";
      return answer({ run_id: "a", status });
    },
  });
  const { user } = renderPanel(<ResearchPanel />, api);
  await user.click(await screen.findByRole("button", { name: "Stop research" }));
  expect(api.runTool).toHaveBeenCalledWith("cancel_research", { run_id: "a" }, expect.anything());
  expect(await screen.findByText("Research on TCS is cancelled.")).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Stop/ })).toBeNull();
  expect(screen.getByRole("status")).toHaveTextContent("Research: Stopped");
});

it("opens the run that the person picks, and says why one failed", async () => {
  const api = backend({
    list_research_runs: () => answer({ runs: [run("a", "done"), run("b", "failed", "INFY")] }),
    get_research_report: ({ run_id }) =>
      run_id === "a"
        ? answer(report())
        : answer({ run_id, status: "failed" }, "Research on INFY failed. No claim had a source."),
  });
  const { user } = renderPanel(<ResearchPanel />, api);
  await screen.findByRole("list", { name: "Other claims" });
  screen.getByRole("button", { name: /^TCS NSE\s*Done/ }).focus();
  await user.keyboard("{Tab}{Enter}");
  expect(await screen.findByText(/failed\. No claim had a source\.$/)).toBeVisible();
  expect(screen.queryByRole("list", { name: "Other claims" })).toBeNull();
});

it("keeps the open report when a newer run appears in the list", async () => {
  const runs = [run("a", "running")];
  const api = backend({
    list_research_runs: () => answer({ runs: [...runs] }),
    get_research_report: ({ run_id }) =>
      answer({ run_id, status: "running" }, `This is run ${String(run_id)}.`),
    cancel_research: () => {
      runs.unshift(run("b", "queued", "INFY"));
      return answer({ run_id: "a", status: "running" });
    },
  });
  const { user } = renderPanel(<ResearchPanel />, api);
  // Stopping reads the list again, and it now has someone else's run on top.
  await user.click(await screen.findByRole("button", { name: "Stop research" }));
  expect(await screen.findByRole("button", { name: /^INFY NSE/ })).toBeVisible();
  expect(screen.getByText("This is run a.")).toBeVisible();
});

it("lets a viewer read reports but not start or stop a run", async () => {
  const api = backend({
    list_research_runs: () => answer({ runs: [run("a", "running"), run("b", "done")] }),
    get_research_report: ({ run_id }) =>
      run_id === "b" ? answer(report()) : answer({ run_id, status: "running" }),
  });
  const { user } = renderPanel(<ResearchPanel />, { ...api, ...signedInAs("viewer") });
  const start = await screen.findByRole("button", { name: "Research TCS" });
  expect(await screen.findByText(/^Starting research needs a trader/)).toBeVisible();
  expect(start).toBeDisabled();
  const stop = await screen.findByRole("button", { name: "Stop research" });
  expect(stop).toBeDisabled();
  expect(stop).toHaveAccessibleDescription(/^Stopping research needs a trader/);
  await user.click(screen.getByRole("button", { name: /^TCS NSE\s*Done/ }));
  expect(await screen.findByRole("list", { name: "Other claims" })).toBeVisible();
});

it("offers a retry when the list or a report fails to load", async () => {
  const { user, unmount } = renderPanel(<ResearchPanel />, backend({}));
  expect(await screen.findByRole("alert")).toHaveTextContent("No list_research_runs in this test.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  unmount();

  useIntents.setState({ researchId: "a" });
  renderPanel(<ResearchPanel />, backend({ list_research_runs: () => answer({ runs: [] }) }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "No get_research_report in this test.",
  );
});

it("says when the backend has no research, or sends what this app can't read", async () => {
  const { unmount } = renderPanel(<ResearchPanel />, {
    runTool: () => Promise.reject(new ApiError("not_found", "There is no such tool.", 404)),
  });
  expect(await screen.findByText("Research isn't available here yet.")).toBeVisible();
  unmount();

  renderPanel(<ResearchPanel />, withReport({ claims: "none" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("field data.claims");
});

it("shows the newest run, and says so, when the one of a link isn't there", async () => {
  useIntents.setState({ researchId: "gone" });
  const api = backend({
    list_research_runs: () => answer({ runs: [run("a", "done")] }),
    get_research_report: ({ run_id }) => {
      if (run_id === "a") return answer(report());
      throw new ApiError("tool_error", "There is no research run with the id gone.", 400);
    },
  });
  renderPanel(<ResearchPanel />, api);
  expect(await screen.findByText(/TCS will double/)).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent(
    "There is no research run with the id gone. Below is the newest one.",
  );
});

it("says when no AI model wrote the report, and which one did", async () => {
  const facts = renderPanel(<ResearchPanel />, withReport({ model: "facts only (no AI model)" }));
  expect(await screen.findByRole("note")).toHaveTextContent("No AI model wrote this.");
  // Both columns stay, so that a case for or against can't be missed.
  expect(screen.getByRole("heading", { name: "For the stock" })).toBeVisible();
  expect(screen.getByRole("heading", { name: "Against the stock" })).toBeVisible();
  expect(screen.getAllByText("Nothing was found.")).toHaveLength(2);
  facts.unmount();
  renderPanel(<ResearchPanel />, withReport());
  expect(await screen.findByText(/Written by the AI model/)).toHaveTextContent("test-model");
  expect(screen.queryByRole("note")).toBeNull();
});

it("lists headlines apart, as not checked, and never as findings", async () => {
  renderPanel(
    <ResearchPanel />,
    withReport({
      claims: [
        { text: "A headline", sources: ["news-1"], agent: "news", opinion: true, side: "neutral" },
      ],
    }),
  );

  const headlines = await screen.findByRole("list", { name: "Related headlines" });
  expect(headlines).toHaveTextContent("A headline");
  expect(screen.getByRole("heading", { name: "Related headlines, not checked" })).toBeVisible();
  expect(screen.queryByRole("list", { name: "Other claims" })).not.toBeInTheDocument();
});

it("shows how far each researcher is while a run is under way", async () => {
  renderPanel(
    <ResearchPanel />,
    backend({
      list_research_runs: () => answer({ runs: [run("a", "running")] }),
      get_research_report: () =>
        answer({
          run_id: "a",
          status: "running",
          progress: [
            { name: "price", state: "done" },
            { name: "news", state: "working" },
          ],
        }),
    }),
  );

  const steps = await screen.findByRole("list", { name: "Researchers" });
  expect(steps).toHaveTextContent("priceDone");
  expect(steps).toHaveTextContent("newsAt work");
});

it("starts only the researchers ticked on a plan, and only on the press", async () => {
  const start = vi.fn(() => answer({ run_id: "a", status: "queued" }));
  const { user } = renderPanel(
    <ResearchPlanView
      plan={{
        symbol: "TCS",
        question: "",
        steps: ["price", "news"].map((name) => ({
          name,
          title: name,
          does: "Reads",
          sources: ["Prices"],
          optional: name === "news",
        })),
        reviewer: "A reviewer then checks every claim.",
        gaps: [],
        cost: "Free: no AI model is used.",
      }}
    />,
    backend({ start_research: start, list_research_runs: () => answer({ runs: [] }) }),
  );
  expect(screen.getByRole("checkbox", { name: /price/ })).toBeDisabled();
  await user.click(screen.getByRole("checkbox", { name: /news/ }));
  expect(start).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: "Start research" }));

  expect(start).toHaveBeenCalledWith({ symbol: "TCS", question: "", researchers: ["price"] });
});
