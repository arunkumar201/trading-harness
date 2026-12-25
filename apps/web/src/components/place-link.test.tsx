import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { PlaceLink } from "./place-link";

it("has the color for text, not the fill of a button, which is too pale to read", () => {
  render(<PlaceLink to="/start">Show me</PlaceLink>);
  expect(screen.getByRole("link", { name: "Show me" })).toHaveClass("text-link", "underline");
});

it("takes another color from the place that shows it", () => {
  render(
    <PlaceLink to="/legal/terms" className="text-muted-foreground">
      Terms
    </PlaceLink>,
  );
  const link = screen.getByRole("link", { name: "Terms" });
  expect(link).toHaveClass("text-muted-foreground");
  expect(link).not.toHaveClass("text-link");
});
