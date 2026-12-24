import { useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/api/context";
import { keys } from "@/api/queries";
import type { Session } from "@/api/types";
import { resetChat } from "@/features/chat";
import { navigate, signInAddress } from "@/lib/route";

const SIGNED_OUT: Session = { required: true, authenticated: false, role: null, name: null };

/** Shows the sign-in after a sign-out that the backend has confirmed. */
export function useSignedOut(): () => void {
  const queries = useQueryClient();
  return () => {
    navigate(signInAddress("signed-out"), { replace: true });
    queries.setQueryData(keys.session, SIGNED_OUT);
  };
}

/** Rejects when the session is still open: hiding that would be worse than saying so. */
export function useSignOut(): () => Promise<void> {
  const api = useApi();
  const signedOut = useSignedOut();
  return async () => {
    await api.signOut();
    resetChat();
    signedOut();
  };
}
