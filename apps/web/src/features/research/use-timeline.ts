import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import type { HarnessApi } from "@/api/client";
import { useApi } from "@/api/context";
import { isActive } from "@/api/research-queries";
import type { ResearchStatus, ResearchStep } from "@/api/types";

export interface Timeline {
  status: ResearchStatus;
  /** Every step that this run takes, in order. */
  order: string[];
  /** The newest news of each step, and when it began. */
  steps: ReadonlyMap<string, ResearchStep & { startedAt: string }>;
}

/** Null when the connection was lost. */
type Tell = (timeline: Timeline | null) => void;

const FIRST_RETRY_MS = 1000;
const LONGEST_RETRY_MS = 30_000;

/** Reads the stream once. True when the run is over. */
async function read(api: HarnessApi, id: string, signal: AbortSignal, tell: Tell) {
  let status: ResearchStatus = "queued";
  let order: string[] = [];
  let steps: Timeline["steps"] = new Map();
  for await (const event of api.streamResearch(id, { signal })) {
    if (signal.aborted) return false;
    if (event.type === "run") {
      ({ status, steps: order } = event);
    } else {
      const { step } = event;
      const before = steps.get(step.step);
      const startedAt = step.state === "working" || !before ? step.at : before.startedAt;
      steps = new Map(steps).set(step.step, { ...step, startedAt });
    }
    tell({ status, order, steps });
  }
  return !isActive(status);
}

/** Follows a run until it is over. Returns how to stop. */
function follow(api: HarnessApi, id: string, tell: Tell, onOver: () => void): () => void {
  const closing = new AbortController();
  const { signal } = closing;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const attempt = async (failures: number): Promise<void> => {
    // The report itself says what is wrong with a run. An error here is only the connection.
    const isOver = await read(api, id, signal, tell).catch(() => false);
    if (signal.aborted) return;
    if (isOver) return onOver();
    tell(null);
    const wait = Math.min(LONGEST_RETRY_MS, FIRST_RETRY_MS * 2 ** failures);
    retry = setTimeout(() => void attempt(failures + 1), wait);
  };
  void attempt(0);
  return () => {
    closing.abort();
    clearTimeout(retry);
  };
}

/** Follows a run. The stream starts with all that happened, so a lost connection loses nothing. */
export function useTimeline(id: string): { timeline: Timeline | null; isLost: boolean } {
  const api = useApi();
  const client = useQueryClient();
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [isLost, setIsLost] = useState(false);

  useEffect(
    () =>
      follow(
        api,
        id,
        (next) => {
          if (next) setTimeline(next);
          setIsLost(next === null);
        },
        // The report is there now, so don't wait for the next look at it.
        () => void client.invalidateQueries({ queryKey: ["research"] }),
      ),
    [api, client, id],
  );

  return { timeline, isLost };
}
