import { createParser, parseAsStringLiteral, useQueryStates } from "nuqs";
import { useCallback, useEffect, useRef } from "react";
import { create } from "zustand";

export const DRAWER_KINDS = [
  "symbol",
  "order",
  "backtest",
  "research",
  "broker",
  "alert",
  "help",
] as const;

export type DrawerKind = (typeof DRAWER_KINDS)[number];

const parseAsDrawerId = createParser({
  parse: (value) => (/^[A-Za-z0-9._:&-]{1,80}$/.test(value) ? value : null),
  serialize: String,
});

export const DRAWER_PARAMS = {
  drawer: parseAsStringLiteral(DRAWER_KINDS),
  drawer_id: parseAsDrawerId,
};

interface DrawerCommandState {
  kind: DrawerKind | null;
  id: string | null;
  seq: number;
}

const useDrawerCommand = create<DrawerCommandState>()(() => ({
  kind: null,
  id: null,
  seq: 0,
}));

/** Imperative helper so any panel or callback can open the contextual detail drawer. */
export function openDrawer(kind: DrawerKind, id: string): void {
  const cleanId = id.trim();
  if (!cleanId) return;
  useDrawerCommand.setState((state) => ({ kind, id: cleanId, seq: state.seq + 1 }));
}

export function closeDrawer(): void {
  useDrawerCommand.setState((state) => ({ kind: null, id: null, seq: state.seq + 1 }));
}

/** URL-synced drawer state (`?drawer=<kind>&drawer_id=<id>`). */
export function useDetailDrawer() {
  const [{ drawer, drawer_id }, setParams] = useQueryStates(DRAWER_PARAMS, { history: "push" });
  const isOpen = drawer !== null && drawer_id !== null;

  const open = useCallback(
    (kind: DrawerKind, id: string) => {
      const cleanId = id.trim();
      if (!cleanId) return;
      void setParams({ drawer: kind, drawer_id: cleanId });
    },
    [setParams],
  );

  const close = useCallback(() => {
    void setParams({ drawer: null, drawer_id: null });
  }, [setParams]);

  return {
    isOpen,
    kind: drawer,
    id: drawer_id,
    openDrawer: open,
    closeDrawer: close,
  };
}

/** Bridges imperative `openDrawer` / `closeDrawer` calls into the URL-synced drawer state. */
export function useDrawerCommandSync() {
  const { openDrawer: openUrl, closeDrawer: closeUrl } = useDetailDrawer();
  const seq = useDrawerCommand((state) => state.seq);
  const kind = useDrawerCommand((state) => state.kind);
  const id = useDrawerCommand((state) => state.id);
  const handledSeq = useRef(seq);

  useEffect(() => {
    if (seq === handledSeq.current) return;
    handledSeq.current = seq;
    if (kind && id) openUrl(kind, id);
    else closeUrl();
  }, [seq, kind, id, openUrl, closeUrl]);
}
