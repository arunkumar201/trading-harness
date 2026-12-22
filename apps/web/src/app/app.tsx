import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { ApiContext } from "@/api/context";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SignIn } from "@/features/session/sign-in";
import { LiveFeed } from "@/live/feed";
import { FeedContext } from "@/live/hooks";
import { useDark } from "@/workspace/theme";
import { Workspace } from "@/workspace/workspace";

const MAX_RETRIES = 2;

/** Trying again can fix a dropped connection, never a refusal. */
const shouldRetry = (count: number, error: Error): boolean =>
  count < MAX_RETRIES && !(error instanceof ApiError && error.status >= 400 && error.status < 500);

export function App({ api }: { api: HarnessApi }) {
  const [signedOut, setSignedOut] = useState(false);
  const [queries] = useState(
    () =>
      new QueryClient({
        queryCache: new QueryCache({
          onError: (error) => {
            if (error instanceof ApiError && error.code === "unauthorized") setSignedOut(true);
          },
        }),
        defaultOptions: { queries: { retry: shouldRetry } },
      }),
  );
  const [feed] = useState(() => new LiveFeed(api));
  const dark = useDark();
  // A feed that was closed opens again with the next symbol a panel asks for.
  useEffect(() => () => feed.close(), [feed]);

  return (
    <ApiContext value={api}>
      <QueryClientProvider client={queries}>
        <FeedContext value={feed}>
          <TooltipProvider delayDuration={400}>
            {signedOut ? (
              <SignIn
                onSignedIn={() => {
                  queries.clear();
                  setSignedOut(false);
                }}
              />
            ) : (
              <Workspace onSignedOut={() => setSignedOut(true)} />
            )}
          </TooltipProvider>
          <Toaster theme={dark ? "dark" : "light"} />
        </FeedContext>
      </QueryClientProvider>
    </ApiContext>
  );
}
