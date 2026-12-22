import { createContext, use } from "react";

import type { HarnessApi } from "./client";

export const ApiContext = createContext<HarnessApi | null>(null);

export function useApi(): HarnessApi {
  const api = use(ApiContext);
  if (!api) throw new Error("useApi needs an ApiContext above it");
  return api;
}
