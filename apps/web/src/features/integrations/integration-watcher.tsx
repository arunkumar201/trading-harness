import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { keys, useIntegrations } from "@/api/queries";

/** Reads every screen again once an integration is turned on or off, by whoever did it. */
export function IntegrationWatcher() {
  const client = useQueryClient();
  const { data } = useIntegrations();
  const now = data?.map(({ id, on }) => `${id}:${on}`).join();
  const before = useRef(now);
  useEffect(() => {
    if (before.current !== undefined && now !== undefined && before.current !== now) {
      void client.invalidateQueries({
        predicate: ({ queryKey }) => queryKey[0] !== keys.integrations[0],
      });
    }
    before.current = now ?? before.current;
  }, [client, now]);
  return null;
}
