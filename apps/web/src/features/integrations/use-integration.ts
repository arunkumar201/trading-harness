import { useIntegrations } from "@/api/queries";
import type { IntegrationSummary } from "@/api/types";

export interface IntegrationNow {
  /** Its screens and tools work now. False while that isn't known yet. */
  isOn: boolean;
  isLoading: boolean;
  error: Error | null;
  /** Null for one that this backend doesn't have. */
  summary: IntegrationSummary | null;
  retry: () => void;
}

/** Whether an integration is on. For a whole panel, use `IntegrationGate`. */
export function useIntegration(id: string): IntegrationNow {
  const { data, error, isPending, refetch } = useIntegrations();
  const summary = data?.find((item) => item.id === id) ?? null;
  return {
    isOn: summary?.on ?? false,
    isLoading: isPending,
    error: data ? null : error,
    summary,
    retry: () => void refetch(),
  };
}
