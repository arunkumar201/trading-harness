import { useEffect, useSyncExternalStore } from "react";

import { usePreferences } from "./preferences";

const DARK = "(prefers-color-scheme: dark)";

const subscribe = (listener: () => void): (() => void) => {
  const query = matchMedia(DARK);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
};

/** Applies the chosen theme to the page and says whether it is dark. public/theme.js does the first paint. */
export function useDark(): boolean {
  const theme = usePreferences((state) => state.theme);
  const systemDark = useSyncExternalStore(subscribe, () => matchMedia(DARK).matches);
  const dark = theme === "system" ? systemDark : theme === "dark";
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);
  return dark;
}
