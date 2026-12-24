import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { renderPanel } from "@/test/render";

import { ExportButton, readPages } from "./export-button";

it("reads a list to its end", async () => {
  const pages = [
    { rows: [3, 2], next: 2 },
    { rows: [1], next: null },
  ];
  const read = vi.fn(async (_cursor: number | null) => pages.shift() ?? { rows: [], next: null });
  expect(await readPages(read)).toEqual({ rows: [3, 2, 1], isWhole: true });
  expect(read.mock.calls).toEqual([[null], [2]]);
});

it("saves the rows as a file with today's date in its name", async () => {
  const saved: Blob[] = [];
  vi.stubGlobal(
    "URL",
    Object.assign(URL, {
      createObjectURL: (blob: Blob) => (saved.push(blob), "blob:test"),
      revokeObjectURL: () => {},
    }),
  );
  const names: string[] = [];
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    names.push(this.download);
  });
  const { user } = renderPanel(
    <ExportButton
      what="orders"
      fileName="orders"
      columns={[{ title: "Reason", value: (row: string) => row }]}
      load={async () => ({ rows: ["=1+1"], isWhole: true })}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Export orders as CSV" }));
  await waitFor(() => expect(names).toHaveLength(1));
  expect(names[0]).toMatch(/^orders-\d{4}-\d{2}-\d{2}\.csv$/);
  expect(await saved[0]?.text()).toContain(`Reason\r\n"'=1+1"\r\n`);
});
