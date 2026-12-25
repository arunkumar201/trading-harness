import {
  queryOptions,
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useInstruments, useSession } from "@/api/queries";

import { startingWatchlist, usePreferences } from "./preferences";
import { useUnpriced } from "./use-unpriced";
import { planWatchlist } from "./watchlist-plan";

const EVERY_MS = 60_000;

const savedWatchlist = (api: HarnessApi) =>
  queryOptions({
    queryKey: keys.watchlist,
    queryFn: ({ signal }) => api.getWatchlist({ signal }),
    // The sample market lives in this browser, and so does its watchlist.
    enabled: api.kind === "api",
    refetchInterval: EVERY_MS,
    refetchOnWindowFocus: "always",
  });

/**
 * Keeps the watchlist of this browser and the one of the account the same, so it follows the person
 * to another computer. The panels read and change the browser's list only. After a failure the next
 * look at the account, at most a minute later, tries again.
 */
export function useWatchlistSync(): void {
  const api = useApi();
  const client = useQueryClient();
  const session = useSession().data;
  const person = session?.name ?? "";
  const instruments = useInstruments().data?.instruments;
  const { data: account, dataUpdatedAt } = useQuery(savedWatchlist(api));
  const mine = usePreferences((state) => state.watchlist);
  const lastSaved = usePreferences((state) => state.watchlistSaved);
  const isSaving = useRef(false);
  const { found, waiting, failed } = useUnpriced(instruments, [
    ...(account?.symbols ?? []),
    ...mine,
    ...(lastSaved?.symbols ?? []),
  ]);

  const { mutate } = useMutation({
    mutationKey: keys.watchlist,
    mutationFn: async ({ symbols, version }: { symbols: string[]; version: number }) => {
      try {
        return await api.saveWatchlist(symbols, version);
      } catch (error) {
        // Another computer was first. Its list comes back, and the effect puts this change on top.
        if (error instanceof ApiError && error.status === 409) return api.getWatchlist();
        throw error;
      }
    },
    onSuccess: async (saved) => {
      // An answer from before this change must not land on top of it.
      await client.cancelQueries({ queryKey: keys.watchlist });
      isSaving.current = false;
      client.setQueryData(keys.watchlist, saved);
    },
    onError: () => {
      isSaving.current = false;
    },
  });

  useEffect(() => {
    // Every look at the account runs this again, also one that found the same list: a save may have failed.
    if (!account || dataUpdatedAt === 0) return;
    // Another tab in front does it, or this one once it is looked at again.
    if (!session || !instruments || isSaving.current || document.hidden) return;
    // Without its answer a list of unpriced shares would look like another market's, and be replaced.
    if (waiting || failed) return;
    const invented = found?.invented ?? [];
    const priced = instruments.map(({ symbol }) => symbol);
    if (!priced.length) {
      // Nothing to compare the lists with. Only the made-up companies can be told apart.
      const kept = account.symbols?.filter((symbol) => !invented.includes(symbol));
      if (kept && kept.length < (account.symbols?.length ?? 0)) {
        isSaving.current = true;
        mutate({
          symbols: kept.length ? kept : startingWatchlist(mine),
          version: account.version,
        });
      }
      return;
    }
    const symbols = [...priced, ...(found?.listings.map(({ symbol }) => symbol) ?? [])];
    const { watchlistSaved: saved } = usePreferences.getState();
    const starting = startingWatchlist(priced);
    const theirs = account.symbols;
    const plan = planWatchlist({ mine, saved, person, theirs, symbols, starting, invented });
    if (plan.push) {
      isSaving.current = true;
      mutate({ symbols: plan.show, version: account.version });
    }
    const isNew =
      plan.show.join() !== mine.join() ||
      saved?.owner !== person ||
      plan.base.join() !== saved.symbols.join();
    if (isNew) {
      usePreferences.setState({
        watchlist: plan.show.join() === mine.join() ? mine : plan.show,
        watchlistSaved: { owner: person, symbols: plan.base },
      });
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies -- each new look tries again
  }, [account, dataUpdatedAt, session, person, instruments, mine, mutate, found, waiting, failed]);
}

/** Whether the last try to save the watchlist, or to read it, failed. */
export function useWatchlistUnsaved(): boolean {
  const { isError } = useQuery(savedWatchlist(useApi()));
  const tries = useMutationState({
    filters: { mutationKey: keys.watchlist },
    select: ({ state }) => state.status,
  });
  return isError || tries.at(-1) === "error";
}
