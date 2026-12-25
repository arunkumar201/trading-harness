import { WrenchIcon } from "lucide-react";

import { useAssistantTools, useSwitchAssistantTool } from "@/api/queries";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { PageBody, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { toolTitle } from "@/features/chat";

/** What the assistant can do for this person, each with a switch. */
export function ToolsPage() {
  const { data, error, refetch } = useAssistantTools();
  const flip = useSwitchAssistantTool();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading the tools" />
    );
  }
  return (
    <div className="h-full overflow-y-auto">
      <PageBody className="max-w-2xl gap-4">
        <PageHeader icon={WrenchIcon} title="Tools">
          What the assistant can use in your chats and scheduled runs. A tool you switch off is
          refused.
        </PageHeader>
        {flip.error && (
          <p role="alert" className="text-destructive">
            {flip.error.message}
          </p>
        )}
        <Card className="py-0">
          <ul className="divide-y px-5">
            {data.map((tool) => (
              <li key={tool.name} className="flex items-start gap-4 py-3">
                <div className="grid min-w-0 flex-1 gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{toolTitle(tool.name)}</span>
                    <Badge variant="outline">
                      {tool.effect === "read" ? "Only reads" : "Can make changes"}
                    </Badge>
                  </div>
                  <p className="text-muted-foreground">{tool.description}</p>
                </div>
                <Switch
                  aria-label={toolTitle(tool.name)}
                  checked={tool.on}
                  disabled={flip.isPending}
                  onCheckedChange={(on) => flip.mutate({ name: tool.name, on })}
                />
              </li>
            ))}
          </ul>
        </Card>
      </PageBody>
    </div>
  );
}
