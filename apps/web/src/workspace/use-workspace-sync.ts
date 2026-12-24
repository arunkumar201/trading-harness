import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";

import { ApiError, type HarnessApi } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useSharedLayouts } from "@/api/queries";
import type { SavedWorkspace } from "@/api/types";

import { applyLayout, readTabs } from "./layouts/layout";
import { applySizes } from "./layouts/sizes";
import { PINNED_TABS, usePreferences } from "./preferences";
import { DEFAULT_ARRANGEMENT, readArrangement } from "./sections";
import { mergeSettings, NO_SETTINGS, sameSettings } from "./shared-settings";

const EVERY_MS = 60_000;
/** Several changes in a row are saved as one. */
const SETTLE_MS = 800;

const savedWorkspace = (api: HarnessApi) =>
  queryOptions({
    queryKey: keys.workspace,
    queryFn: ({ signal }) => api.getWorkspace({ signal }),
    // The sample market lives in this browser, and so does everything a person sets up in it.
    enabled: api.kind === "api",
    refetchInterval: EVERY_MS,
    refetchOnWindowFocus: "always",
  });

/** The sections, tabs and sizes of this window, as the account keeps them. */
function arrangementNow(): NonNullable<SavedWorkspace["arrangement"]> {
  const { sections, dockPinned, sizes } = usePreferences.getState();
  return { sections: { ...sections, dock: dockPinned }, sizes };
}

const USUAL = JSON.stringify({ ...DEFAULT_ARRANGEMENT, dock: PINNED_TABS });

function showArrangement({ sections, sizes }: NonNullable<SavedWorkspace["arrangement"]>): void {
  const arrangement = readArrangement(sections);
  if (!arrangement) return;
  const dockPinned = readTabs(sections["dock"]);
  usePreferences.setState({
    sections: arrangement,
    sizes,
    ...(dockPinned.length && { dockPinned }),
  });
  // Sections that were moved or shown are drawn first, and take their sizes after that.
  requestAnimationFrame(() => applySizes(sizes));
}

/**
 * Keeps what a person set up the same on each computer they use. Watchlists, saved screens and
 * columns follow at once. The arrangement is taken from the account only when the page opens: with a
 * window on each of two screens, one must not rearrange the other. The last one arranged is kept.
 */
export function useWorkspaceSync(): void {
  const api = useApi();
  const client = useQueryClient();
  const { data: account, dataUpdatedAt } = useQuery(savedWorkspace(api));
  const mine = usePreferences(
    useShallow(({ columns, watchlists, screens }) => ({ columns, watchlists, screens })),
  );
  const arranged = usePreferences(
    useShallow(({ sections, dockPinned, sizes, isArranged }) => ({
      sections,
      dockPinned,
      sizes,
      isArranged,
    })),
  );
  // A link that names the hidden sections wins, like everything else in the address.
  const [isLinked] = useState(() => new URLSearchParams(window.location.search).has("hide"));
  // A link to a view shows that view, also to someone who opens the app for the first time.
  const [isView] = useState(() =>
    ["interval", "left", "dock", "right", "panel", "hide"].some((name) =>
      new URLSearchParams(window.location.search).has(name),
    ),
  );
  const isFirst = useRef(true);
  const isSaving = useRef(false);

  const { mutate } = useMutation({
    mutationFn: async ({ to, version }: { to: SavedWorkspace; version: number }) => {
      try {
        return await api.saveWorkspace(to, version);
      } catch (error) {
        // Another computer was first. Its settings come back, and the effect joins the two.
        if (error instanceof ApiError && error.status === 409) return api.getWorkspace();
        throw error;
      }
    },
    onSuccess: async (saved) => {
      // An answer from before this change must not land on top of it.
      await client.cancelQueries({ queryKey: keys.workspace });
      isSaving.current = false;
      const now = arrangementNow();
      const kept = saved.workspace?.arrangement;
      if (kept && sameArrangement(kept, now)) usePreferences.setState({ isArranged: false });
      client.setQueryData(keys.workspace, saved);
    },
    onError: () => {
      isSaving.current = false;
    },
  });

  // Someone who never arranged a screen starts with the layout that an admin chose, once.
  const isUsual = JSON.stringify({ ...arranged.sections, dock: arranged.dockPinned }) === USUAL;
  const isNewPerson = account?.workspace === null && isUsual && !arranged.isArranged && !isView;
  const { data: shared } = useSharedLayouts(isNewPerson);
  const hasStarted = useRef(false);
  useEffect(() => {
    if (!isNewPerson || !shared || hasStarted.current) return;
    hasStarted.current = true;
    const start = shared.find((item) => item.is_start);
    if (start) applyLayout(start.layout);
  }, [isNewPerson, shared]);

  useEffect(() => {
    // Every look at the account runs this again: the last save may have failed.
    if (!account || dataUpdatedAt === 0 || isSaving.current || document.hidden) return;
    const theirs = account.workspace;
    const { settingsSaved } = usePreferences.getState();
    const { isArranged } = arranged;
    const show = theirs ? mergeSettings(settingsSaved ?? NO_SETTINGS, mine, theirs) : mine;
    const base = theirs
      ? { columns: theirs.columns, watchlists: theirs.watchlists, screens: theirs.screens }
      : NO_SETTINGS;
    if (!sameSettings(show, mine)) usePreferences.setState(show);
    if (!settingsSaved || !sameSettings(base, settingsSaved)) {
      usePreferences.setState({ settingsSaved: base });
    }

    const kept = theirs?.arrangement ?? null;
    if (isFirst.current && kept && !isArranged && !isLinked) showArrangement(kept);
    isFirst.current = false;
    // Someone who arranged this browser before accounts kept it.
    const isNew = !kept && !isUsual;
    const isMine = isArranged || (isNew && !isLinked);
    if (!isMine && sameSettings(show, base)) return;
    const save = setTimeout(() => {
      isSaving.current = true;
      const arrangement = isMine ? arrangementNow() : kept;
      mutate({ to: { ...show, arrangement }, version: account.version });
    }, SETTLE_MS);
    return () => clearTimeout(save);
  }, [account, dataUpdatedAt, mine, arranged, isUsual, isLinked, mutate]);
}

type Kept = NonNullable<SavedWorkspace["arrangement"]>;

/** The database may answer with the names in another order. */
const inOrder = (value: Record<string, unknown>): string =>
  JSON.stringify(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)));

function sameArrangement(a: Kept, b: Kept): boolean {
  const sizes = (of: Kept) =>
    inOrder(
      Object.fromEntries(Object.entries(of.sizes).map(([key, parts]) => [key, inOrder(parts)])),
    );
  return inOrder(a.sections) === inOrder(b.sections) && sizes(a) === sizes(b);
}
