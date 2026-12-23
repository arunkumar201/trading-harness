import { create } from "zustand";

import { useIntents } from "@/workspace/preferences";

export const MAX_COMPARED = 4;

interface ComparedRuns {
  /** Ticked in the list, in the order they were ticked. */
  ids: readonly string[];
  /** Whether the comparison is shown in place of one report. */
  open: boolean;
}

/** Kept here so that looking at another tab doesn't clear it. */
export const useComparedRuns = create<ComparedRuns>()(() => ({ ids: [], open: false }));

/** Takes `kept`, the runs that are still in the list, so one that is gone doesn't use up a place. */
export const toggleCompared = (id: string, kept: readonly string[]) =>
  useComparedRuns.setState({
    ids: kept.includes(id)
      ? kept.filter((item) => item !== id)
      : [...kept, id].slice(0, MAX_COMPARED),
  });

// A run that finishes, or that another panel asks for, is shown even while a comparison is open.
useIntents.subscribe((now, before) => {
  const asked = now.panel !== before.panel && now.panel?.id === "backtests";
  if (asked || now.backtestId !== before.backtestId) useComparedRuns.setState({ open: false });
});
