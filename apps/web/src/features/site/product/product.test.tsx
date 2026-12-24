import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderPanel } from "@/test/render";

import { FEATURES, SOLUTIONS } from "../catalog";
import { FeaturePage, FeaturesPage, IntegrationsPage, SolutionPage } from "./index";

vi.mock("../resources", () => ({ NotFoundPage: () => <p>No such page</p> }));

const outside = { getSession: async () => ({ required: true, authenticated: false }) };

describe("product pages", () => {
  it("lists every feature, and says which are coming", () => {
    const soon = FEATURES.filter(({ status }) => status === "soon");
    renderPanel(<FeaturesPage />, outside);
    for (const { slug, title } of FEATURES) {
      expect(screen.getByRole("link", { name: new RegExp(title) })).toHaveAttribute(
        "href",
        `/features/${slug}`,
      );
    }
    const coming = screen.queryByRole("region", { name: "Coming" });
    if (!soon.length) expect(coming).toBeNull();
    else if (coming) expect(within(coming).getAllByRole("link")).toHaveLength(soon.length);
  });

  it.each(FEATURES.map((feature) => [feature.slug, feature] as const))(
    "has a page with a sample preview for %s",
    (slug, { title, status }) => {
      renderPanel(<FeaturePage slug={slug} />, outside);
      expect(screen.getByRole("heading", { level: 1, name: title })).toBeVisible();
      expect(screen.getByRole("figure")).toHaveTextContent("Sample data");
      expect(screen.getByRole("heading", { name: "What it does not do" })).toBeVisible();
      expect(screen.queryByText("Not released yet.") !== null).toBe(status === "soon");
    },
  );

  it.each(SOLUTIONS.map(({ slug }) => slug))("has a page for %s", (slug) => {
    renderPanel(<SolutionPage slug={slug} />, outside);
    expect(screen.getByRole("heading", { level: 1 })).toBeVisible();
    expect(screen.getByRole("region", { name: "What answers it" })).toBeVisible();
  });

  it("answers an unknown address with the missing page", () => {
    renderPanel(<FeaturePage slug="nothing" />, outside);
    expect(screen.getByText("No such page")).toBeVisible();
  });

  it("claims no real broker", () => {
    renderPanel(<IntegrationsPage />, outside);
    expect(screen.getByText(/No real broker is connected/)).toBeVisible();
  });

  it("shows the views of the daily leads preview without any return figure", async () => {
    const { user } = renderPanel(<FeaturePage slug="daily-leads" />, outside);
    const preview = screen.getByRole("figure");
    expect(preview).toHaveTextContent("What would prove it wrong");
    await user.click(screen.getByRole("button", { name: "Evening brief" }));
    expect(preview).toHaveTextContent("Speaks against");
    await user.click(screen.getByRole("button", { name: "Past leads" }));
    expect(preview).toHaveTextContent("Too few results to judge");
    expect(preview).not.toHaveTextContent("%");
  });

  it("switches the share of the timeline preview", async () => {
    const { user } = renderPanel(<FeaturePage slug="stock-timeline" />, outside);
    await user.click(screen.getByRole("button", { name: "KAVERIN" }));
    expect(screen.getByRole("list", { name: "What happened" })).toHaveTextContent("Kaverin");
  });

  it("sends nothing from the assistant preview", async () => {
    const { user } = renderPanel(<FeaturePage slug="assistant" />, outside);
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(screen.getByText(/In this preview nothing is sent/)).toBeVisible();
  });
});
