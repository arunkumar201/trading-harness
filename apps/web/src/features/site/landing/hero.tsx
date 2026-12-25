import { useId } from "react";

import { cn } from "@/lib/utils";

import { Actions, WRAP } from "../kit";
import { RunTrace } from "./run-trace";

export function Hero() {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="site-grid border-b border-border">
      <div
        className={cn(WRAP, "grid items-center gap-12 py-12 lg:grid-cols-[1.15fr_1fr] lg:py-20")}
      >
        <div className="grid min-w-0 content-center gap-7">
          <p className="flex items-center gap-3 font-mono text-xs font-semibold tracking-[0.16em] text-muted-foreground uppercase">
            <span aria-hidden className="h-px w-8 bg-primary" />
            Paper trading for NSE and BSE
          </p>
          <h1
            id={heading}
            className="text-5xl leading-[1.02] font-semibold tracking-[-0.04em] text-balance sm:text-6xl xl:text-7xl"
          >
            Test a trade idea before it costs you{" "}
            <span className="underline decoration-primary decoration-4 underline-offset-8 [text-decoration-skip-ink:none]">
              money
            </span>
            .
          </h1>
          <p className="max-w-[54ch] text-lg text-muted-foreground sm:text-xl">
            Read a share, ask the assistant, check the order against your risk limits and place it
            with practice money. No order reaches a broker.
          </p>
          <Actions />
        </div>
        <RunTrace />
      </div>
    </section>
  );
}
