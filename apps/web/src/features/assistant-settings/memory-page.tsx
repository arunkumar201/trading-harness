import { BrainIcon, Trash2Icon } from "lucide-react";

import { useAssistantMemory, useRemoveAssistantFact, useServices } from "@/api/queries";
import { PageBody, PageHeader } from "@/components/page";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";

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
      <PageBody className="max-w-2xl gap-4">
        <PageHeader icon={BrainIcon} title="Memory">
          Facts about you that the assistant reads in your chats and scheduled runs. It can only
          suggest one; it is saved when you press Remember on its card.
        </PageHeader>
        <div className="grid gap-2">
          <p className="text-muted-foreground tabular-nums">
            {data.facts.length} of {data.most} facts
          </p>
          <Progress aria-label="Memory used" value={data.facts.length} max={data.most} />
        </div>
        {remove.error && (
          <p role="alert" className="text-destructive">
            {remove.error.message}
          </p>
        )}
        <Card className="py-0">
          {data.facts.length === 0 && (
            <EmptyState title="Nothing yet" icon={<BrainIcon />}>
              Tell the assistant, for example, "remember that I only trade large companies".
              {hasNoModel && " What you save is used once an AI model is connected."}
            </EmptyState>
          )}
          <ul className="divide-y px-5">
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
        </Card>
      </PageBody>
    </div>
  );
}
