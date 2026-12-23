import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { ApiContext } from "@/api/context";
import { keys, useSession } from "@/api/queries";
import type { Session } from "@/api/types";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LoadingState } from "@/components/panel-states";
import { SignIn } from "@/features/session/sign-in";
import { LiveFeed } from "@/live/feed";
import { FeedContext } from "@/live/hooks";
import { useDark } from "@/workspace/theme";
import { Workspace } from "@/workspace/workspace";

const MAX_RETRIES = 2;

/** Trying again can fix a dropped connection, never a refusal. */
const shouldRetry = (count: number, error: Error): boolean =>
  count < MAX_RETRIES && !(error instanceof ApiError && error.status >= 400 && error.status < 500);

function createQueries(): QueryClient {
  const queries: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error) => {
        if (!(error instanceof ApiError && error.code === "unauthorized")) return;
        // Many calls can be refused at once, and one question answers them all.
        void queries.refetchQueries({ queryKey: keys.session }, { cancelRefetch: false });
      },
    }),
    mutationCache: new MutationCache({
      onError: (error) => {
        // Someone may have changed this person's role since the page asked for it.
        if (!(error instanceof ApiError && error.code === "forbidden")) return;
        void queries.refetchQueries({ queryKey: keys.session }, { cancelRefetch: false });
      },
    }),
    defaultOptions: { queries: { retry: shouldRetry } },
  });
  return queries;
}

const SIGNED_OUT: Session = { required: true, authenticated: false, role: null, name: null };

/** The sign-in or the workspace, whichever the backend asks for. */
function Screen() {
  const queries = useQueryClient();
  const { data, isFetched } = useSession();
  const setSession = (session: Session) => queries.setQueryData(keys.session, session);
  if (!isFetched) return <LoadingState label="Opening the workspace" />;
  // With no answer the workspace opens all the same, where each panel says what is wrong.
  if (!data?.required || data.authenticated) {
    return <Workspace onSignedOut={() => setSession(SIGNED_OUT)} />;
  }
  return (
    <SignIn
      onSignedIn={(session) => {
        queries.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== keys.session[0] });
        setSession(session);
      }}
    />
  );
}

export function App({ api }: { api: HarnessApi }) {
  const [queries] = useState(createQueries);
  const [feed] = useState(() => new LiveFeed(api));
  const dark = useDark();
  // A feed that was closed opens again with the next symbol a panel asks for.
  useEffect(() => () => feed.close(), [feed]);

  return (
    <ApiContext value={api}>
      <QueryClientProvider client={queries}>
        <FeedContext value={feed}>
          <TooltipProvider delayDuration={400}>
            <Screen />
          </TooltipProvider>
          <Toaster theme={dark ? "dark" : "light"} />
        </FeedContext>
      </QueryClientProvider>
    </ApiContext>
  );
}
