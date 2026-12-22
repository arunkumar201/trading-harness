import { create } from "zustand";

export const HORIZONS = [5, 20] as const;
export type Horizon = (typeof HORIZONS)[number];

/** Kept while the page is open, so another tab doesn't undo it. A new visit starts without experimental models. */
export const usePredictionSettings = create<{ horizon: Horizon; allowExperimental: boolean }>()(
  () => ({ horizon: 5, allowExperimental: false }),
);
