import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import { NuqsAdapter } from "nuqs/adapters/react";
import { useEffect, useState } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { ApiContext, useApi } from "@/api/context";
import { keys, useSession } from "@/api/queries";
import type { Session } from "@/api/types";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LoadingState } from "@/components/panel-states";
import { clearChatForSignIn } from "@/features/chat";
import { SignIn } from "@/features/session/sign-in";
import { LiveFeed } from "@/live/feed";
import { FeedContext } from "@/live/hooks";
import { useDark } from "@/workspace/theme";
import { Workspace } from "@/workspace/workspace";

const MAX_RETRIES = 2;
const SIGNED_OUT: Session = { required: true, authenticated: false, role: null, name: null };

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
      // The first answer after an outage. What failed meanwhile and isn't polled would stay failed.
      onSuccess: () => {
        void queries.refetchQueries(
          {
            type: "active",
            predicate: ({ state }) =>
              state.error instanceof ApiError && state.error.code === "unreachable",
          },
          { cancelRefetch: false },
        );
      },
    }),
    mutationCache: new MutationCache({
      onError: (error) => {
        // The role may have changed since this page asked, and the buttons go by it.
        if (error instanceof ApiError && error.code === "forbidden") {
          void queries.refetchQueries({ queryKey: keys.session });
        }
      },
    }),
    defaultOptions: { queries: { retry: shouldRetry } },
  });
  return queries;
}

/** The sign-in or the workspace, whichever the backend asks for. */
function Screen() {
  const api = useApi();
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
      onSignedIn={async () => {
        clearChatForSignIn();
        queries.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== keys.session[0] });
        try {
          // Before the workspace opens, so it never shows buttons that this person's role can't use.
          setSession(await api.getSession());
        } catch {
          setSession({ required: true, authenticated: true });
        }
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
            <NuqsAdapter>
              <Screen />
            </NuqsAdapter>
          </TooltipProvider>
          <Toaster theme={dark ? "dark" : "light"} />
        </FeedContext>
      </QueryClientProvider>
    </ApiContext>
  );
}
