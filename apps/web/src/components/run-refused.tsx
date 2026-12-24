import { errorMessage } from "@/api/client";

/**
 * Why the run that a link asked for is not shown. It stands above the newest run, which must not
 * pass for that one.
 */
export function RunRefused({ error, hasNewest }: { error: Error; hasNewest: boolean }) {
  return (
    <p role="alert" className="border-b px-3 py-1.5 text-xs break-words text-muted-foreground">
      {errorMessage(error)}
      {hasNewest && " Below is the newest one."}
    </p>
  );
}
