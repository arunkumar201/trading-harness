import { CircleAlertIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { LoadingState } from "@/components/panel-states";
import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
  const [answer] = useState(() => {
    const query = new URLSearchParams(location.search);
    const [code, state, iss] = ["code", "state", "iss"].map((name) => query.get(name));
    return code && state ? { code, state, ...(iss && { iss }) } : null;
  });
  // Not the words that came along: anyone can write an address.
  const [problem, setProblem] = useState(answer ? null : STOPPED);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    // Out of the address, so that it stays in no history.
    history.replaceState(history.state, "", location.pathname);
    if (!answer) return;
    api
      .finishCompanySignIn({ organisation, ...answer })
      .then((next) => (next === "code" ? onCode() : onSignedIn()))
      .catch((error: unknown) => setProblem(errorMessage(error)));
  }, [answer, api, organisation, onSignedIn, onCode]);

  if (problem === null) return <LoadingState label="Signing you in" />;
  return (
    <AuthFrame title="You aren’t signed in">
      <Alert variant="destructive" role="alert">
        <CircleAlertIcon aria-hidden />
        <AlertDescription>{problem}</AlertDescription>
      </Alert>
      <p>
        <PlaceLink to={signInOf(organisation)}>Go to the sign-in</PlaceLink>
      </p>
    </AuthFrame>
  );
}
