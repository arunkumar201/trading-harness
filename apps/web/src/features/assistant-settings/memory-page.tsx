import { Trash2Icon } from "lucide-react";

import { useAssistantMemory, useRemoveAssistantFact, useServices } from "@/api/queries";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";

/** What the person let the assistant remember. Facts are saved from its cards in the chat. */
export function MemoryPage() {
  const { data, error, refetch } = useAssistantMemory();
  const remove = useRemoveAssistantFact();
  const hasNoModel = useServices().data?.chat.mode === "commands";
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading what is remembered" />
    );
  }
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-2xl gap-4 p-4 sm:p-6">
        <div className="grid gap-1">
          <h2 className="text-lg font-semibold">Memory</h2>
          <p className="text-muted-foreground">
            Facts about you that the assistant reads in your chats and scheduled runs. It can only
            suggest one; it is saved when you press Remember on its card.
          </p>
        </div>
        <p className="text-muted-foreground tabular-nums">
          {data.facts.length} of {data.most} facts
        </p>
        {remove.error && (
          <p role="alert" className="text-destructive">
            {remove.error.message}
          </p>
        )}
        {data.facts.length === 0 && (
          <p className="text-muted-foreground">
            {hasNoModel
              ? "Nothing yet. Remembering needs an AI model, and none is connected."
              : 'Nothing yet. Tell the assistant, for example, "remember that I only trade large companies".'}
          </p>
        )}
        <ul className="divide-y">
          {data.facts.map(({ id, fact }) => (
            <li key={id} className="flex items-start gap-3 py-3">
              <p className="min-w-0 flex-1 break-words">{fact}</p>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Delete: ${fact}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(id)}
              >
                <Trash2Icon aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
