import { LoaderCircleIcon, PencilIcon, SparklesIcon, Trash2Icon } from "lucide-react";
import { useState, type FormEvent } from "react";

import { useAssistantSkills, useRemoveAssistantSkill, useSaveAssistantSkill } from "@/api/queries";
import type { AssistantSkill, AssistantSkills } from "@/api/types";
import { PageBody, PageHeader } from "@/components/page";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

const MOST_CHARS = 4000;

/** Named notes that the assistant opens when one fits the message. */
export function SkillsPage() {
  const { data, error, refetch } = useAssistantSkills();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading your skills" />
    );
  }
  return (
    <div className="h-full overflow-y-auto">
      <Skills {...data} />
    </div>
  );
}

/** `null` is a new one. */
type Editing = AssistantSkill | null | undefined;

function Skills({ skills, most }: AssistantSkills) {
  const [editing, setEditing] = useState<Editing>(undefined);
  const [deleting, setDeleting] = useState<string>();
  const remove = useRemoveAssistantSkill();
  return (
    <PageBody className="max-w-2xl gap-4">
      <PageHeader icon={SparklesIcon} title="Skills">
        Write down how you like a job done. The assistant sees each name and description, and opens
        the one that fits your message in your chats.
      </PageHeader>
      {editing !== undefined ? (
        <SkillForm key={editing?.id ?? ""} skill={editing} onClose={() => setEditing(undefined)} />
      ) : (
        <div className="flex items-center justify-between gap-3">
          <p className="text-muted-foreground tabular-nums">
            {skills.length} of {most} skills
          </p>
          <Button onClick={() => setEditing(null)} disabled={skills.length >= most}>
            New skill
          </Button>
        </div>
      )}
      {remove.error && (
        <p role="alert" className="text-destructive">
          {remove.error.message}
        </p>
      )}
      <Card className="py-0">
        {skills.length === 0 && (
          <EmptyState title="No skills yet" icon={<SparklesIcon />}>
            Press New skill to write the first one.
          </EmptyState>
        )}
        <ul className="divide-y px-5">
          {skills.map((skill) => (
            <li key={skill.id} className="flex flex-wrap items-start gap-3 py-3">
              <div className="grid min-w-0 flex-1 gap-1">
                <span className="font-medium break-words">{skill.name}</span>
                <p className="break-words text-muted-foreground">{skill.description}</p>
              </div>
              {deleting === skill.id ? (
                <div className="flex gap-2">
                  <Button
                    variant="destructive"
                    size="sm"
                    disabled={remove.isPending}
                    onClick={() => remove.mutate(skill.id)}
                  >
                    Delete skill
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setDeleting(undefined)}>
                    Keep it
                  </Button>
                </div>
              ) : (
                <div className="flex gap-1">
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Edit ${skill.name}`}
                    onClick={() => setEditing(skill)}
                  >
                    <PencilIcon aria-hidden />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Delete ${skill.name}`}
                    onClick={() => setDeleting(skill.id)}
                  >
                    <Trash2Icon aria-hidden />
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </PageBody>
  );
}

function SkillForm({ skill, onClose }: { skill: AssistantSkill | null; onClose: () => void }) {
  const save = useSaveAssistantSkill();
  const [name, setName] = useState(skill?.name ?? "");
  const [description, setDescription] = useState(skill?.description ?? "");
  const [body, setBody] = useState(skill?.body ?? "");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate(
      { id: skill?.id ?? null, draft: { name, description, body } },
      { onSuccess: onClose },
    );
  };

  return (
    <form onSubmit={submit} className="grid gap-4 rounded-xl border bg-card p-5">
      <div className="grid gap-2">
        <Label htmlFor="skill-name">Name</Label>
        <Input
          id="skill-name"
          required
          maxLength={60}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="skill-description">When to use it</Label>
        <Input
          id="skill-description"
          required
          maxLength={200}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>
      <div className="grid gap-2">
        <Label htmlFor="skill-body">Instructions</Label>
        <Textarea
          id="skill-body"
          required
          rows={10}
          maxLength={MOST_CHARS}
          value={body}
          placeholder="Markdown. For example: the steps to follow, and how to lay out the answer."
          onChange={(event) => setBody(event.target.value)}
        />
        <p className="text-right text-xs text-muted-foreground tabular-nums">
          {body.length} / {MOST_CHARS}
        </p>
      </div>
      {save.error && (
        <p role="alert" className="text-destructive">
          {save.error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}
          Save
        </Button>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
