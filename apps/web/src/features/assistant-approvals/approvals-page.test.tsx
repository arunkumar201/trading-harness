import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import { useDrafts } from "@/features/chat/drafts";
import { renderPanel, signedInAs } from "@/test/render";

import { ApprovalsPage } from ".";

beforeEach(() => useDrafts.setState({ drafts: {} }));

const ticket = {
  symbol: "TCS",
  side: "BUY",
  quantity: 2,
  order_type: "MARKET",
  price: null,
  trigger_price: null,
} as const;

async function open(change: Partial<HarnessApi> = {}) {
  const api = createSampleApi({ latencyMs: 0, storage: null });
  const view = renderPanel(<ApprovalsPage />, { ...api, ...signedInAs("trader"), ...change });
  return view;
}

const card = (name: RegExp) => screen.findByRole("group", { name });

it("says when nothing waits", async () => {
  await open({ getDrafts: async () => ({ drafts: [], synthetic: true }) });
  expect(await screen.findByText("Nothing is waiting for you")).toBeVisible();
});

it("confirms a waiting draft once, and keeps the answer on the page", async () => {
  const draft = {
    id: "d1",
    ticket,
    currency: "INR",
    estimated_value: "7000",
    estimated_charges: "8",
    draft_hash: "h1",
    expires_at: new Date(Date.now() + 300_000).toISOString(),
  };
  let waiting = [draft];
  const confirmDraft = vi.fn<HarnessApi["confirmDraft"]>(async () => {
    waiting = [];
    return {
      id: "S-9",
      ...ticket,
      currency: "INR",
      filled_quantity: 0,
      status: "OPEN",
      average_price: null,
      charges: "0",
      reason: null,
      placed_at: new Date().toISOString(),
      filled_at: null,
    };
  });
  const getDrafts = vi.fn(async () => ({ drafts: waiting, synthetic: true }));
  const { user } = await open({ getDrafts, confirmDraft });
  const found = await card(/Buy 2 TCS/);
  await user.click(within(found).getByRole("button", { name: /^Confirm/ }));
  await waitFor(() => expect(found).toHaveTextContent("Order S-9"));
  expect(confirmDraft).toHaveBeenCalledExactlyOnceWith("d1", "h1");
});

it("dismisses through the same address as the chat card", async () => {
  const dismissDraft = vi.fn(async () => {});
  const draft = {
    id: "d2",
    ticket,
    currency: "INR",
    estimated_value: "7000",
    estimated_charges: "8",
    draft_hash: "h2",
    expires_at: new Date(Date.now() + 300_000).toISOString(),
  };
  const { user } = await open({
    getDrafts: async () => ({ drafts: [draft], synthetic: true }),
    dismissDraft,
  });
  await user.click(await screen.findByRole("button", { name: /^Dismiss/ }));
  expect(dismissDraft).toHaveBeenCalledExactlyOnceWith("d2");
  expect(await card(/Buy 2 TCS/)).toHaveTextContent("You dismissed this draft");
});
