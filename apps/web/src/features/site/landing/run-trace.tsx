import {
  CheckIcon,
  ClipboardCheckIcon,
  ListChecksIcon,
  MessageSquareIcon,
  ReceiptTextIcon,
  RouteIcon,
  ShieldCheckIcon,
  SquarePenIcon,
} from "lucide-react";
import { Tabs } from "radix-ui";

import { Badge } from "@/components/ui/badge";

const STEPS = [
  {
    id: "ask",
    icon: MessageSquareIcon,
    title: "You ask",
    text: "Buy 25 ZELQORA for practice.",
    happens: "Ask in plain words, or fill in the order ticket yourself.",
  },
  {
    id: "draft",
    icon: SquarePenIcon,
    title: "The assistant drafts",
    text: "A paper order: buy 25 at market. Nothing is placed yet.",
    happens: "The assistant can prepare an order. It can’t send one, or change a limit.",
  },
  {
    id: "check",
    icon: ListChecksIcon,
    title: "Risk check",
    text: "Value, position size and daily loss are checked.",
    done: "Within limits",
    happens: "Code checks every order. One that breaks a limit is refused, with the reason.",
  },
  {
    id: "confirm",
    icon: ShieldCheckIcon,
    title: "You confirm",
    text: "Send buy 25 ZELQORA to the practice account.",
    done: "Confirmed by you",
    happens: "Only you can send it, with the button on the card. A draft runs out after 5 minutes.",
  },
  {
    id: "fill",
    icon: ReceiptTextIcon,
    title: "Paper fill",
    text: "It fills at a later price, with charges worked out.",
    happens:
      "It never fills the moment you send it. With real prices it waits for the next close of a session.",
  },
  {
    id: "record",
    icon: ClipboardCheckIcon,
    title: "Recorded",
    text: "The order and who sent it go into the activity log.",
    happens: "Each entry is tied to the one before it, so a check finds one that was changed.",
  },
] as const;

/** One paper order from the question to the record, a step at a time. */
export function RunTrace() {
  return (
    <Tabs.Root
      defaultValue="confirm"
      orientation="vertical"
      className="min-w-0 overflow-hidden rounded-2xl border border-border bg-card shadow-2xl"
    >
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3.5 font-mono text-xs tracking-[0.12em] uppercase">
        <span className="flex items-center gap-2 font-semibold">
          <RouteIcon aria-hidden className="size-4 text-primary" />
          Order trace
        </span>
        <span className="text-muted-foreground">Sample data</span>
      </div>
      <Tabs.List aria-label="Steps of a paper order" className="grid p-3">
        {STEPS.map((step) => {
          const Icon = step.icon;
          return (
            <Tabs.Trigger
              key={step.id}
              value={step.id}
              className="group relative grid cursor-pointer grid-cols-[2.5rem_1fr] items-start gap-3 rounded-xl border border-transparent px-2 py-2.5 text-left transition-colors hover:bg-accent/40 data-[state=active]:border-primary/40 data-[state=active]:bg-accent/60"
            >
              <span
                aria-hidden
                className="absolute top-12 bottom-[-0.625rem] left-[1.75rem] w-px bg-primary/40 group-last:hidden"
              />
              <span className="grid size-10 place-items-center rounded-full border border-border bg-background text-muted-foreground group-data-[state=active]:border-primary group-data-[state=active]:bg-primary group-data-[state=active]:text-primary-foreground">
                <Icon aria-hidden className="size-4" />
              </span>
              <span className="grid min-w-0 gap-0.5">
                <span className="text-sm font-semibold">{step.title}</span>
                <span className="text-sm text-muted-foreground group-data-[state=active]:text-foreground">
                  {step.text}
                </span>
                {"done" in step && (
                  <Badge variant="up" className="mt-1">
                    <CheckIcon aria-hidden />
                    {step.done}
                  </Badge>
                )}
              </span>
            </Tabs.Trigger>
          );
        })}
      </Tabs.List>
      {/* Every answer shares one cell, so the card is as tall as the longest and never jumps. */}
      <div className="grid border-t border-border px-5 py-4">
        {STEPS.map((step) => (
          <Tabs.Content
            key={step.id}
            value={step.id}
            forceMount
            className="grid animate-in content-start gap-1.5 [grid-area:1/1] fade-in data-[state=inactive]:invisible"
          >
            <p className="font-mono text-xs font-semibold tracking-[0.12em] text-muted-foreground uppercase">
              What happens
            </p>
            <p className="text-sm">{step.happens}</p>
          </Tabs.Content>
        ))}
      </div>
    </Tabs.Root>
  );
}
