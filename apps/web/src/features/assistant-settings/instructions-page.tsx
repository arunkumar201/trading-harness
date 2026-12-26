import { LoaderCircleIcon, ScrollTextIcon } from "lucide-react";
import { useState, type FormEvent } from "react";

import { useAssistantSettings, useSaveAssistantSettings } from "@/api/queries";
import type { AssistantSettings } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { PageBody, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { formatQuantity } from "@/lib/format";

const MOST_CHARS = 4000;

/** What the person always wants of the assistant, and how long one answer may run. */
export function InstructionsPage() {
  const { data, error, refetch } = useAssistantSettings();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading your instructions" />
    );
  }
  return (
    <div className="h-full overflow-y-auto">
      <PageBody className="max-w-2xl gap-4">
        <PageHeader icon={ScrollTextIcon} title="Instructions">
          The assistant reads these before every answer in your chats, not in scheduled runs. They
          shape how it answers. They never loosen its safety rules.
        </PageHeader>
        <Card>
          <SettingsForm saved={data} />
        </Card>
      </PageBody>
    </div>
  );
}

function SettingsForm({ saved }: { saved: AssistantSettings }) {
  const save = useSaveAssistantSettings();
  const [instructions, setInstructions] = useState(saved.instructions);
  const [steps, setSteps] = useState(String(saved.max_steps ?? ""));
  const [tokens, setTokens] = useState(String(saved.max_tokens ?? ""));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate({
      instructions,
      max_steps: steps === "" ? null : Number(steps),
      max_tokens: tokens === "" ? null : Number(tokens),
    });
  };

  return (
    <form onSubmit={submit} onChange={() => save.reset()} className="grid gap-5 px-5">
      <div className="grid gap-2">
        <Label htmlFor="assistant-instructions">Instructions</Label>
        <Textarea
          id="assistant-instructions"
          value={instructions}
          maxLength={MOST_CHARS}
          rows={8}
          placeholder="For example: keep it short, show numbers in a table, say what you are unsure of."
          onChange={(event) => setInstructions(event.target.value)}
        />
        <p className="text-right text-xs text-muted-foreground tabular-nums">
          {instructions.length} / {MOST_CHARS}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Limit
          id="assistant-steps"
          label="Steps in one answer"
          value={steps}
          onChange={setSteps}
          least={1}
          most={saved.most_steps}
        />
        <Limit
          id="assistant-tokens"
          label="Tokens in one answer"
          value={tokens}
          onChange={setTokens}
          least={1000}
          most={saved.most_tokens}
        />
      </div>
      <p className="text-muted-foreground">
        Model:{" "}
        {saved.model ??
          "none connected. The assistant answers simple questions and commands such as /price, and uses these settings once a model is connected."}
      </p>
      {save.error && (
        <p role="alert" className="text-destructive">
          {save.error.message}
        </p>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
          Save
        </Button>
        <span role="status" className="text-muted-foreground">
          {save.isSuccess && "Saved."}
        </span>
      </div>
    </form>
  );
}

function Limit(props: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  least: number;
  most: number;
}) {
  return (
    <div className="grid content-start gap-2">
      <Label htmlFor={props.id}>{props.label}</Label>
      <Input
        id={props.id}
        type="number"
        inputMode="numeric"
        min={props.least}
        max={props.most}
        value={props.value}
        placeholder={String(props.most)}
        aria-describedby={`${props.id}-most`}
        onChange={(event) => props.onChange(event.target.value)}
      />
      <p id={`${props.id}-most`} className="text-xs text-muted-foreground">
        Empty uses the most allowed, {formatQuantity(props.most)}.
      </p>
    </div>
  );
}
