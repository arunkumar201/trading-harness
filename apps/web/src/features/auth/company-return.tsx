import { useEffect, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { LoadingState } from "@/components/panel-states";
import { PlaceLink } from "@/components/place-link";
import { signInOf } from "@/lib/route";

import { AuthFrame } from "./auth-frame";

interface Props {
  organisation: string;
  onSignedIn: () => Promise<void>;
  /** The code of two-step sign-in is still to come. */
  onCode: () => Promise<void>;
}

const STOPPED =
  "Your company’s sign-in didn’t let you through, or it was stopped there. You can start it again.";

/**
 * Where the company's sign-in sends the browser. This page passes its answer on, so the cookies of
 * the app never have to go along with a call that comes from another site.
 */
export function CompanyReturn({ organisation, onSignedIn, onCode }: Props) {
  const api = useApi();
  // The answer works once, so it must not be sent twice when React runs the effect again.
  const sent = useRef(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    const answer = new URLSearchParams(location.search);
    // Out of the address, so that it stays in no history.
    history.replaceState(history.state, "", location.pathname);
    const [code, state, iss] = ["code", "state", "iss"].map((name) => answer.get(name));
    // Not the words that came along: anyone can write an address.
    if (!code || !state) return setProblem(STOPPED);
    api
      .finishCompanySignIn({ organisation, code, state, ...(iss && { iss }) })
      .then((next) => (next === "code" ? onCode() : onSignedIn()))
      .catch((error: unknown) => setProblem(errorMessage(error)));
  }, [api, organisation, onSignedIn, onCode]);

  if (problem === null) return <LoadingState label="Signing you in" />;
  return (
    <AuthFrame title="You aren’t signed in" lead={<p role="alert">{problem}</p>}>
      <p>
        <PlaceLink to={signInOf(organisation)}>Go to the sign-in</PlaceLink>
      </p>
    </AuthFrame>
  );
}
