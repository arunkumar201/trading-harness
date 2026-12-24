import { useMemo, useState } from "react";

import { useScreener } from "@/api/queries";

import { toItem } from "./screen";

/**
 * Holds one snapshot until the person asks for the next. The query may load again on its own, for
 * instance when the window gets focus, and rows must not move under someone who is reading them.
 */
export function useSnapshot() {
  const { data, dataUpdatedAt, error, isRefetchError, isFetching, refetch } = useScreener();
  const [held, setHeld] = useState<{ data: typeof data; loadedAt: number } | null>(null);
  const shown = held ?? (data ? { data, loadedAt: dataUpdatedAt } : null);
  if (!held && shown) setHeld(shown);

  const refresh = async () => {
    const next = await refetch();
    if (next.isSuccess) setHeld({ data: next.data, loadedAt: next.dataUpdatedAt });
  };

  const rows = shown?.data?.rows;
  const items = useMemo(() => rows?.map(toItem), [rows]);
  return {
    items,
    flows: shown?.data?.flows ?? null,
    meta: shown?.data?.meta,
    loadedAt: shown?.loadedAt ?? 0,
    error,
    refreshFailed: isRefetchError,
    refreshing: isFetching,
    refresh: () => void refresh(),
  };
}
