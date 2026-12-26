import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
  useQueryClient,
} from "@tanstack/react-query";
import { NuqsAdapter } from "nuqs/adapters/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { ApiError, type HarnessApi } from "@/api/client";
import { ApiContext, useApi } from "@/api/context";
import { keys, useSession } from "@/api/queries";
import type { Session } from "@/api/types";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { LoadingState } from "@/components/panel-states";
import { clearChatForSignIn } from "@/features/chat";
import { AccountScreen, isAccountPath } from "@/features/account";
import { ChoosePassword, FirstAdmin, NotSetUp, RequireTwoStep } from "@/features/auth/gates";
import { InfoScreen, isPublicPath } from "@/features/info";
import { CompanyReturn } from "@/features/auth/company-return";
import { ForgotPassword } from "@/features/auth/forgot-password";
import { Join } from "@/features/auth/join";
import { SignIn } from "@/features/auth/sign-in";
import { SessionGuard } from "@/features/session/session-guard";
import { useSignedOut } from "@/features/session/use-sign-out";
import { isSitePage, Site } from "@/features/site";
import { handOver, personOf, useHolder } from "@/lib/belongings";
import {
  companyReturn,
  forgotOrganisation,
  isForgot,
  isOnTheWayIn,
  isSignIn,
  isWorkspacePath,
  JOIN_PATH,
  navigate,
  nextPlace,
  organisationIn,
  placeBefore,
  rememberOrganisation,
  setupAddress,
  signInAddress,
  signInOf,
  usePath,
} from "@/lib/route";
import { LiveFeed } from "@/live/feed";
import { FeedContext } from "@/live/hooks";
import { useDark } from "@/workspace/theme";
import { useDisplaySync } from "@/workspace/use-display-sync";
import { Workspace } from "@/workspace/workspace";

const MAX_RETRIES = 2;
/** Kept in this browser: "not now" to the question to make the first admin. */
const SETUP_SKIPPED = "harness.setup-skipped";

const ROLE_CHANGED = new Set(["forbidden", "unauthorized", "step_required"]);
/** The session is over, or something has to be done before it opens more, such as a new password. */
const SESSION_ENDED = new Set(["unauthorized", "step_required"]);

/** Trying again can fix a dropped connection, never a refusal. */
const shouldRetry = (count: number, error: Error): boolean =>
  count < MAX_RETRIES && !(error instanceof ApiError && error.status >= 400 && error.status < 500);

function createQueries(): QueryClient {
  const queries: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error) => {
        if (!(error instanceof ApiError && SESSION_ENDED.has(error.code))) return;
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
        if (error instanceof ApiError && ROLE_CHANGED.has(error.code)) {
          void queries.refetchQueries({ queryKey: keys.session });
        }
      },
    }),
    defaultOptions: { queries: { retry: shouldRetry } },
  });
  return queries;
}

const REASONS = ["ended", "signed-out", "closed"] as const;

type Gate = "sign-in" | "closed" | "setup" | "password" | "two-step" | null;

/** What stands between this person and the workspace, from what the backend says about them. */
function gateOf(session: Session | undefined, setupAsked: boolean): Gate {
  // With no answer the workspace opens all the same, where each panel says what is wrong.
  if (!session) return null;
  if (session.required && !session.authenticated) return "sign-in";
  if (session.next === "change_password") return "password";
  if (session.next === "set_up_two_step") return "two-step";
  if (session.setup === "closed") return "closed";
  return session.setup === "open" && setupAsked ? "setup" : null;
}

const readSkipped = (): boolean => {
  try {
    return localStorage.getItem(SETUP_SKIPPED) !== null;
  } catch {
    return false;
  }
};

function Screen() {
  const api = useApi();
  const queries = useQueryClient();
  const path = usePath();
  const signedOut = useSignedOut();
  const { data, isFetched, refetch } = useSession({ watch: true });
  const [skipped, setSkipped] = useState(readSkipped);
  // The session says that two-step sign-in is on while its recovery codes, which show only once, are
  // still being saved.
  const [savingCodes, setSavingCodes] = useState(false);
  const gate = savingCodes ? "two-step" : gateOf(data, !skipped || path === "/setup");
  useDisplaySync(gate === null && data !== undefined);
  const wasIn = useRef(false);
  // What this browser keeps changes hands before any screen of the new person shows.
  const person = personOf(data);
  const holder = useHolder();
  const slug = data?.authenticated ? data.organisation?.slug : undefined;
  useLayoutEffect(() => {
    handOver(person);
    if (slug) rememberOrganisation(slug);
  }, [person, slug]);

  // Signed-out visitors on bare `/` (with no workspace query deep-link and no expired session)
  // see the landing page. The other public pages have addresses of their own.
  const isBareLanding =
    gate === "sign-in" && path === "/" && location.search === "" && data?.next !== "code";
  const isSite = isSitePage(path, Boolean(data?.required && !data.authenticated));

  // The address follows the screen, so that a reload and the back button do what they say.
  useEffect(() => {
    // The terms and the other notices can be read on the way in.
    if (!isFetched || path === JOIN_PATH || isSite || isPublicPath(path)) return;
    if (companyReturn(path) !== null || (gate === "sign-in" && isForgot(path))) return;
    if (isBareLanding && !wasIn.current) return;
    if (gate === "sign-in") {
      if (!isSignIn(path)) {
        navigate(signInAddress(wasIn.current ? "ended" : undefined), { replace: true });
      }
    } else if (gate === "setup") {
      if (path !== "/setup") navigate(setupAddress(), { replace: true });
    } else if (gate === null && isOnTheWayIn(path)) {
      navigate(nextPlace(), { replace: true });
    }
    wasIn.current = gate !== "sign-in" && Boolean(data?.authenticated);
  }, [gate, path, isFetched, data, isBareLanding, isSite]);

  const setSession = (session: Session) => queries.setQueryData(keys.session, session);
  const enter = async () => {
    queries.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== keys.session[0] });
    try {
      // Before the workspace opens, so it never shows buttons that this person's role can't use.
      setSession(await api.getSession());
    } catch {
      setSession({ required: true, authenticated: true });
    }
  };

  if (!isFetched || holder !== person) return <LoadingState label="Opening the workspace" />;
  if (isSite || isBareLanding) return <Site path={path} />;
  if (gate !== null && isPublicPath(path)) return <InfoScreen path={path} />;
  // Also for somebody who is signed in: the link is for whoever opened it.
  if (path === JOIN_PATH) {
    return (
      <Join
        onSignedIn={async () => {
          clearChatForSignIn();
          await enter();
          navigate("/", { replace: true });
        }}
      />
    );
  }
  const companySlug = companyReturn(path);
  if (companySlug !== null) {
    return (
      <CompanyReturn
        organisation={companySlug}
        onSignedIn={async () => {
          clearChatForSignIn();
          await enter();
          navigate(placeBefore(), { replace: true });
        }}
        onCode={async () => {
          await enter();
          navigate(`${signInOf(companySlug)}?${new URLSearchParams({ next: placeBefore() })}`, {
            replace: true,
          });
        }}
      />
    );
  }
  if (gate === "sign-in" && isForgot(path)) {
    return <ForgotPassword key={path} organisation={forgotOrganisation(path)} />;
  }
  if (gate === "sign-in") {
    const reason = new URLSearchParams(location.search).get("reason");
    return (
      <SignIn
        // The address, and with it the reason, is only right after the effect above.
        key={isSignIn(path) ? path : "early"}
        organisation={organisationIn(path)}
        startAtCode={data?.next === "code"}
        reason={REASONS.find((one) => one === reason) ?? null}
        onSignedIn={async () => {
          clearChatForSignIn();
          await enter();
        }}
      />
    );
  }
  if (gate === "password") return <ChoosePassword onDone={enter} />;
  if (gate === "two-step") {
    return (
      <RequireTwoStep
        onTurnedOn={() => setSavingCodes(true)}
        onDone={async () => {
          await enter();
          setSavingCodes(false);
        }}
      />
    );
  }
  if (gate === "closed") return <NotSetUp onRetry={() => void refetch()} />;
  if (gate === "setup") {
    return (
      <FirstAdmin
        onSignedIn={enter}
        onSkip={() => {
          try {
            localStorage.setItem(SETUP_SKIPPED, "yes");
          } catch {
            // It asks again next time.
          }
          setSkipped(true);
          navigate(nextPlace(), { replace: true });
        }}
      />
    );
  }
  // The workspace reads its view from the address, so it must not open before the way back is in there.
  if (isOnTheWayIn(path)) return <LoadingState label="Opening the workspace" />;
  return (
    <>
      {isAccountPath(path) ? (
        <AccountScreen path={path} />
      ) : isWorkspacePath(path) ? (
        <Workspace onSignedOut={signedOut} />
      ) : (
        // Also for an address that is no page: it says so and has a way back.
        <InfoScreen path={path} />
      )}
      <SessionGuard />
    </>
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
