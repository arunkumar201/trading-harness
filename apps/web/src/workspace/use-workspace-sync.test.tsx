import { act, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { SavedWorkspace, WorkspaceState } from "@/api/types";
import { renderPanel } from "@/test/render";

import { usePreferences } from "./preferences";
import { DEFAULT_ARRANGEMENT, hideSection, moveSection } from "./sections";
import { useWorkspaceSync } from "./use-workspace-sync";

const MOVED = moveSection(DEFAULT_ARRANGEMENT, "ai", "left");
const THEIRS: SavedWorkspace = {
  arrangement: { sections: { ...MOVED, dock: ["orders", "positions"] }, sizes: {} },
  columns: { screener: ["sector"] },
  watchlists: [{ name: "Banks", symbols: ["SBIN"] }],
  screens: [],
  display: { time_zone: "America/New_York", numbers: "western", first_market: null },
};

function Sync() {
  useWorkspaceSync();
  return null;
}

/** An account on the backend, with the rule about versions. */
function open(first: SavedWorkspace | null, version = first ? 1 : 0) {
  let account: WorkspaceState = { workspace: first, version };
  const save = vi.fn(async (workspace: SavedWorkspace, from: number) => {
    if (from !== account.version) throw new ApiError("conflict", "Changed elsewhere.", 409);
    account = { workspace, version: from + 1 };
    return account;
  });
  const methods: Partial<HarnessApi> = {
    kind: "api",
    getWorkspace: async () => account,
    saveWorkspace: save,
  };
  renderPanel(<Sync />, methods);
  return { save, account: () => account, elsewhere: (to: WorkspaceState) => (account = to) };
}
const now = () => usePreferences.getState();

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("brings the lists, columns and sections of the account to a new computer", async () => {
  const { save } = open(THEIRS);
  await waitFor(() => expect(now().watchlists).toEqual(THEIRS.watchlists));
  expect(now()).toMatchObject({
    columns: { screener: ["sector"] },
    display: THEIRS.display,
    sections: MOVED,
    dockPinned: ["orders", "positions"],
  });
  expect(save).not.toHaveBeenCalled();
});

it("saves a change, and joins it with one from elsewhere", async () => {
  const { account, elsewhere } = open(THEIRS);
  await waitFor(() => expect(now().watchlists).toHaveLength(1));
  const other = [...THEIRS.watchlists, { name: "Oil", symbols: ["ONGC"] }];
  elsewhere({ workspace: { ...THEIRS, watchlists: other }, version: 2 });
  act(() => {
    now().setOpenList("Banks");
    now().addToWatchlist("HDFCBANK");
    now().arrange((sections) => hideSection(sections, "movers"));
  });
  await waitFor(() => expect(account().version).toBe(3), { timeout: 5_000 });
  expect(account().workspace?.watchlists).toEqual([
    { name: "Banks", symbols: ["SBIN", "HDFCBANK"] },
    { name: "Oil", symbols: ["ONGC"] },
  ]);
  expect(account().workspace?.arrangement?.sections["left"]).toEqual(["markets", "ai"]);
  await waitFor(() => expect(now().isArranged).toBe(false));
  expect(now().watchlists).toHaveLength(2);
});

it("lets a link with hidden sections win over the account", async () => {
  window.history.replaceState(null, "", "/?hide=ai");
  usePreferences.setState({ sections: hideSection(DEFAULT_ARRANGEMENT, "ai") });
  const { save } = open(THEIRS);
  await waitFor(() => expect(now().watchlists).toHaveLength(1));
  expect(now().sections.left).toEqual(["markets", "movers"]);
  expect(now().sections.right).toEqual(["trade"]);
  expect(save).not.toHaveBeenCalled();
});

it("saves how someone reads times, and nothing for someone who chose nothing", async () => {
  // As an account from before people could choose these has it.
  const { account, save } = open({ ...THEIRS, display: null });
  await waitFor(() => expect(now().watchlists).toHaveLength(1));
  expect(save).not.toHaveBeenCalled();
  act(() => now().setDisplay({ time_zone: "Europe/London" }));
  await waitFor(() => expect(account().version).toBe(2), { timeout: 5_000 });
  expect(account().workspace?.display).toEqual({
    time_zone: "Europe/London",
    numbers: null,
    first_market: null,
  });
});
