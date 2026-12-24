import { useServices } from "@/api/queries";
import { useIsAdmin } from "@/api/roles";
import { OpenIntegration } from "@/features/integrations/integration-gate";
import { cn } from "@/lib/utils";

/** Which model answers, in a word or two. Nothing until the backend has said. */
export function ModeName({ className }: { className?: string }) {
  const chat = useServices().data?.chat;
  if (!chat) return null;
  return (
    <span className={cn("truncate text-xs text-muted-foreground", className)}>
      {chat.mode === "gemini" ? (chat.model ?? "Gemini") : "No AI model"}
    </span>
  );
}

/** Says plainly who answers, and how to connect a model where there is none. */
export function ModeNote({ className }: { className?: string }) {
  const chat = useServices().data?.chat;
  const isAdmin = useIsAdmin();
  if (!chat) return null;
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>
      {chat.mode === "gemini" ? (
        <>
          Answers are written by {chat.model ?? "Gemini"}. It can be wrong, so check the steps and
          sources.
        </>
      ) : (
        <>
          No AI model is connected. Answers follow fixed rules over this app&apos;s own data.{" "}
          {isAdmin
            ? "The Data tab says how to connect one. "
            : "An admin can connect one and turn on AI chat."}
          <OpenIntegration id="ai_chat">Set up AI chat</OpenIntegration>
        </>
      )}
    </p>
  );
}
