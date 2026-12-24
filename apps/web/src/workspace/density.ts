import { useEffect } from "react";

import { usePreferences } from "./preferences";
import { useMediaQuery } from "./use-media-query";

/** In pixels, as `--row` in styles/index.css. */
const ROW_HEIGHT = { compact: 24, comfortable: 32 } as const;

function useWanted(): "compact" | "comfortable" {
  const density = usePreferences((state) => state.density);
  const touch = useMediaQuery("(pointer: coarse)");
  if (density !== "auto") return density;
  return touch ? "comfortable" : "compact";
}

/** For a list that draws only the rows that fit, and so has to know their height. */
export const useRowHeight = (): number => ROW_HEIGHT[useWanted()];

/** Puts the chosen density on the page, where styles/index.css reads it. */
export function useDensity(): void {
  const wanted = useWanted();
  useEffect(() => {
    document.documentElement.dataset.density = wanted;
  }, [wanted]);
}
