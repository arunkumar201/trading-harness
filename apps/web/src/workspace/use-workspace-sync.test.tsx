import { act, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { readLayout } from "@/api/layout";
import type { SavedWorkspace, SharedLayout, WorkspaceState } from "@/api/types";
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
};

function Sync() {
  useWorkspaceSync();
  return null;
}

/** An account on the backend, with the rule about versions. */
function open(first: SavedWorkspace | null, version = first ? 1 : 0, shared: SharedLayout[] = []) {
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
    listSharedLayouts: async () => shared,
  };
  renderPanel(<Sync />, methods);
  return { save, account: () => account, elsewhere: (to: WorkspaceState) => (account = to) };
}
const now = () => usePreferences.getState();

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  window.history.replaceState(null, "", "/");
});

it("brings the lists, columns and sections of the account to a new computer", async () => {
  const { save } = open(THEIRS);
  await waitFor(() => expect(now().watchlists).toEqual(THEIRS.watchlists));
  expect(now()).toMatchObject({
    columns: { screener: ["sector"] },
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

const START: SharedLayout = {
  id: "s1",
  made_by: "asha",
  is_mine: false,
  is_start: true,
  shared_at: "2026-12-24T06:00:00Z",
  layout: readLayout({ version: 1, name: "Team", panels: ["news"], sections: { ...MOVED } }),
};

it("starts a new person with the layout that an admin chose, and keeps it as theirs", async () => {
  const { account } = open(null, 0, [{ ...START, id: "s0", is_start: false }, START]);
  await waitFor(() => expect(now()).toMatchObject({ sections: MOVED, dockTab: "news" }));
  await waitFor(() => expect(account().version).toBe(1), { timeout: 5_000 });
  expect(account().workspace?.arrangement?.sections["left"]).toEqual(MOVED.left);
});

it.each([
  ["someone with a workspace of their own", { ...THEIRS, arrangement: null }, "/"],
  ["someone who follows a link to a view", null, "/?dock=orders"],
])("leaves the screen of %s as it is", async (_, workspace, address) => {
  window.history.replaceState(null, "", address);
  const { account } = open(workspace, workspace ? 1 : 0, [START]);
  await act(() => new Promise((done) => setTimeout(done, 1_200)));
  expect(now().sections).toEqual(DEFAULT_ARRANGEMENT);
  expect(account().workspace).toEqual(workspace);
});

it("leaves the screen alone that someone arranged before the answer came", async () => {
  usePreferences.setState({ sections: hideSection(DEFAULT_ARRANGEMENT, "ai"), isArranged: true });
  const { account } = open(null, 0, [START]);
  await waitFor(() => expect(account().version).toBe(1), { timeout: 5_000 });
  expect(now().sections).toEqual(hideSection(DEFAULT_ARRANGEMENT, "ai"));
});
