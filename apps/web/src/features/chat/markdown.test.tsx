import { cleanup, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { Markdown } from "./markdown-view";

it("draws paragraphs, lists, bold text, code and tables", () => {
  render(
    <Markdown
      text={
        "The **index** rose.\n\n- one\n- two\n\n3. third\n\n`x = 1`\n\n```py\nprint(1)\n```\n\n| Stock | Close |\n|---|---:|\n| TCS | 4,000 |"
      }
    />,
  );
  expect(screen.getByText("index").closest("strong")).not.toBeNull();
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "one",
    "two",
    "third",
  ]);
  expect(screen.getAllByRole("list")[1]).toHaveAttribute("start", "3");
  expect(screen.getByText("print(1)").closest("pre")).not.toBeNull();
  expect(screen.getByRole("columnheader", { name: "Close" })).toBeVisible();
  expect(screen.getByRole("cell", { name: "4,000" })).toBeVisible();
});

it("keeps HTML as text and loads no pictures", () => {
  const { container } = render(
    <Markdown text={'<img src=x onerror="alert(1)">\n\n![a chart](https://evil.example/p.png)'} />,
  );
  expect(container.querySelector("img")).toBeNull();
  expect(container).toHaveTextContent('<img src=x onerror="alert(1)">');
  expect(container).toHaveTextContent("a chart");
  expect(container).not.toHaveTextContent("evil.example");
});

it.each([
  "[click](javascript:alert(1))",
  "[click](JaVaScRiPt:alert`1`)",
  "[click](data:text/html,<script>alert(1)</script>)",
  "[click](http://plain.example)",
  "[click](//evil.example)",
  "[click](https://nse.com@evil.example/)",
])("does not link %s", (text) => {
  render(<Markdown text={text} />);
  expect(screen.queryByRole("link")).toBeNull();
});

it("links https and says where the link goes", () => {
  render(<Markdown text="See [the NSE site](https://www.nseindia.com/x)." />);
  const link = screen.getByRole("link", { name: "the NSE site (www.nseindia.com)" });
  expect(link).toHaveAttribute("href", "https://www.nseindia.com/x");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
});

it("shows the real host when the label looks like another address", () => {
  render(<Markdown text="[https://www.nseindia.com/go//evil.example](https://evil.example/)" />);
  expect(screen.getByRole("link")).toHaveTextContent(/\(evil\.example\)$/);
  cleanup();
  render(<Markdown text="https://www.nseindia.com/x" />);
  expect(screen.getByRole("link")).toHaveTextContent(/^https:\/\/www\.nseindia\.com\/x$/);
});

it.each([
  "[https://evil.example/ (sign in at zerodha.com)](https://evil.example/)",
  "[zerodha.com\u202e](https://evil.example/)",
])("always ends a worded link with its real host: %s", (text) => {
  render(<Markdown text={text} />);
  const link = screen.getByRole("link");
  expect(link).toHaveTextContent(/\(evil\.example\)$/);
  expect(link.textContent).not.toContain("\u202e");
});

it("draws text that is still arriving, and stays quick on hostile input", () => {
  const { container, rerender } = render(<Markdown text={"```\nhalf a bl"} />);
  expect(container.querySelector("pre")).toHaveTextContent("half a bl");
  const started = performance.now();
  rerender(<Markdown text={"[".repeat(20_000) + "**".repeat(10_000)} />);
  expect(performance.now() - started).toBeLessThan(2000);
});
