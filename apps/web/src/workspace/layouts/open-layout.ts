import { toast } from "sonner";

import type { Layout } from "@/api/types";

import { applyLayout } from "./layout";

/** Opens a layout and says what it had to leave out. */
export function openLayout(layout: Layout): void {
  const skipped = applyLayout(layout);
  if (!skipped.length) {
    toast.success(`Opened the layout ${layout.name}.`);
    return;
  }
  const names = skipped.map((id) => id.slice(0, 40)).join(", ");
  toast.warning(`Opened the layout ${layout.name} without all its panels.`, {
    description: `This version of the app doesn't have: ${names}.`,
  });
}
