import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { keys } from "@/api/queries";

export interface AdminAction {
  busy: boolean;
  error: unknown;
  /** Resolves to true when the backend made the change. */
  run: (work: () => Promise<unknown>) => Promise<boolean>;
  clear: () => void;
  /** The person signed in again after a refusal, and has not tried again yet. */
  renewed: boolean;
  setRenewed: () => void;
}

/** Changing users, limits or two-step sign-in asks for a sign-in from the last few minutes. */
export const needsNewLogin = (error: unknown): boolean =>
  error instanceof ApiError && error.code === "fresh_login_required";

/** One change at a time. Not `useMutation`: that keeps what was sent, and here it can be a password. */
export function useAdminAction(): AdminAction {
  const queries = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [renewed, setRenewed] = useState(false);
  // A ref, because two clicks can arrive before React draws the busy state.
  const running = useRef(false);

  const run = async (work: () => Promise<unknown>): Promise<boolean> => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setError(null);
    setRenewed(false);
    try {
      await work();
      return true;
    } catch (reason) {
      setError(reason);
      return false;
    } finally {
      running.current = false;
      setBusy(false);
      // Also after a failure: a call that timed out may have gone through. The session is among
      // them, since a person can change their own role or password.
      for (const queryKey of [
        keys.session,
        keys.users,
        keys.me,
        keys.account,
        keys.risk,
        keys.audit,
        keys.integrations,
      ]) {
        void queries.invalidateQueries({ queryKey });
      }
    }
  };
  const clear = () => {
    setError(null);
    setRenewed(false);
  };
  return {
    busy,
    error,
    run,
    clear,
    renewed,
    setRenewed: () => {
      setError(null);
      setRenewed(true);
    },
  };
}
