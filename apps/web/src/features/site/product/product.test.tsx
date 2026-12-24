import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderPanel } from "@/test/render";

import { FEATURES, SOLUTIONS } from "../catalog";
import { FeaturePage, FeaturesPage, IntegrationsPage, SolutionPage } from "./index";

vi.mock("../resources", () => ({ NotFoundPage: () => <p>No such page</p> }));

const outside = { getSession: async () => ({ required: true, authenticated: false }) };

describe("product pages", () => {
  it("lists every feature, and says which are coming", () => {
    renderPanel(<FeaturesPage />, outside);
    for (const { slug, title } of FEATURES) {
      expect(screen.getByRole("link", { name: new RegExp(title) })).toHaveAttribute(
        "href",
        `/features/${slug}`,
      );
    }
    const coming = screen.getByRole("region", { name: "Coming" });
    expect(within(coming).getAllByRole("link")).toHaveLength(
      FEATURES.filter(({ status }) => status === "soon").length,
    );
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

  it("sends nothing from the assistant preview", async () => {
    const { user } = renderPanel(<FeaturePage slug="assistant" />, outside);
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(screen.getByText(/In this preview nothing is sent/)).toBeVisible();
  });
});
