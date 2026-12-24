import { useQueryClient } from "@tanstack/react-query";
import { ClockAlertIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { useApi } from "@/api/context";
import { keys, useSession } from "@/api/queries";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogMedia,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Progress } from "@/components/ui/progress";
import { markActive } from "@/lib/activity";
import { formatTime } from "@/lib/format";

import { useSignOut } from "./use-sign-out";

const WARN_MS = 60_000;
const ASK_EVERY_MS = 2000;
const SAY_END_MS = 5 * 60_000;
/** A timer can't be set for more than 24 days, and a computer that slept comes back late. */
const LOOK_AGAIN_MS = 10 * 60_000;

/**
 * Warns a minute before a session ends because nobody touched the screen. The backend decides: this
 * only asks it again near the time, since the person may have been busy here or in another tab.
 */
export function SessionGuard() {
  const api = useApi();
  const queries = useQueryClient();
  const signOut = useSignOut();
  const { data, dataUpdatedAt } = useSession();
  const ends = (seconds: number | null | undefined) =>
    typeof seconds === "number" ? dataUpdatedAt + seconds * 1000 : null;
  const idleEnd = ends(data?.idle_seconds_left);
  const end = ends(data?.seconds_left);
  const [left, setLeft] = useState<number | null>(null);
  const staying = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (idleEnd === null || end === null) return;
    const ask = () => void queries.refetchQueries({ queryKey: keys.session });
    let timer: ReturnType<typeof setTimeout>;
    // This answer was given after the warning was due, so nobody was busy anywhere.
    const near = idleEnd !== end && idleEnd - dataUpdatedAt <= WARN_MS;
    const look = () => {
      const now = Date.now();
      if (near && now < idleEnd) {
        setLeft(Math.ceil((idleEnd - now) / 1000));
        timer = setTimeout(look, 1000);
        return;
      }
      if (!near) setLeft(null);
      const wait = near ? 0 : idleEnd - WARN_MS - now;
      // Never at once after an answer, or a backend that says the same again would be asked nonstop.
      const soonest = dataUpdatedAt + ASK_EVERY_MS - now;
      if (wait <= 0 && soonest <= 0) return ask();
      timer = setTimeout(look, Math.min(LOOK_AGAIN_MS, Math.max(wait, soonest)));
    };
    look();
    return () => clearTimeout(timer);
  }, [queries, idleEnd, end, dataUpdatedAt]);

  useEffect(() => {
    if (end === null) return;
    let timer: ReturnType<typeof setTimeout>;
    const look = () => {
      const wait = end - SAY_END_MS - Date.now();
      if (wait <= 0) {
        toast.warning(`Your session ends at ${formatTime(end)}. Then you sign in again.`, {
          id: "session-end",
          duration: 20_000,
        });
        return;
      }
      timer = setTimeout(look, Math.min(LOOK_AGAIN_MS, wait));
    };
    look();
    return () => clearTimeout(timer);
  }, [end]);

  if (left === null) return null;
  const stay = async () => {
    markActive();
    // The answer moves the end, which closes this.
    queries.setQueryData(keys.session, await api.getSession());
    setLeft(null);
  };
  const progressPct = Math.max(0, Math.min(100, Math.round((left / 60) * 100)));
  return (
    <AlertDialog open>
      <AlertDialogContent
        // Whoever comes back and presses a key is there, so that must not sign them out.
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          staying.current?.focus();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogMedia className="size-11 bg-warning-fill text-warning">
            <ClockAlertIcon aria-hidden className="size-5!" />
          </AlertDialogMedia>
          <AlertDialogTitle>Still there?</AlertDialogTitle>
          <AlertDialogDescription>
            Nobody has used this page for a while, so you will be signed out in{" "}
            <span className="num font-medium text-foreground">
              {left} {left === 1 ? "second" : "seconds"}
            </span>
            . Orders and alerts carry on without you.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Progress
          value={progressPct}
          aria-label="Seconds remaining before sign-out"
          indicatorClassName="bg-warning"
        />
        <AlertDialogFooter>
          <AlertDialogCancel onClick={() => void signOut().catch(() => {})}>
            Sign out now
          </AlertDialogCancel>
          <AlertDialogAction ref={staying} onClick={() => void stay().catch(() => {})}>
            Stay signed in
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
