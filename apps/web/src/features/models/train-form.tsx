import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import type { ModelsView, TrainRequest } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { OpenIntegration, useIntegration } from "@/features/integrations";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

import { FEATURES, sessions, share } from "./words";

type Features = TrainRequest["features"];

/** Starts a training. The worker does it, and the result is a candidate that nobody uses yet. */
export function TrainForm({ specs, prices }: Pick<ModelsView, "specs" | "prices">) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const hasAlpha = useIntegration("qlib").isOn;
  const [spec, setSpec] = useState(specs[0]?.spec ?? "");
  const [picked, setPicked] = useState<Features>("core");
  const [done, setDone] = useState("");
  const features = hasAlpha ? picked : "core";

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setDone("");
    if (await action.run(() => api.trainModel({ spec, features }))) {
      setDone("The training was asked for. It stands in the list below.");
    }
  };
  return (
    <section aria-labelledby={`${id}-title`} className="grid gap-2 border-b px-3 py-2">
      <h3 id={`${id}-title`} className="font-medium">
        Train a model
      </h3>
      {prices.detail && <p className="text-muted-foreground">{prices.detail}</p>}
      <form onSubmit={(event) => void submit(event)} className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor={`${id}-spec`}>Forecast</Label>
          <Select value={spec} onValueChange={setSpec}>
            <SelectTrigger id={`${id}-spec`} size="sm">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {specs.map((item) => (
                <SelectItem key={item.spec} value={item.spec}>
                  {sessions(item.horizon)} ahead, target {share(item.target)}, loss{" "}
                  {share(-item.loss)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-features`}>Inputs</Label>
          <Select
            value={features}
            onValueChange={(value) => setPicked(value === "core" ? "core" : "core+alpha158")}
          >
            <SelectTrigger id={`${id}-features`} size="sm">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="core">{FEATURES.core}</SelectItem>
              <SelectItem value="core+alpha158" disabled={!hasAlpha}>
                {FEATURES["core+alpha158"]}
                {!hasAlpha && " (off)"}
              </SelectItem>
            </SelectContent>
          </Select>
        </div>
        <Button ref={button} type="submit" size="sm" disabled={action.busy || !prices.ready}>
          {action.busy ? "Asking" : "Start training"}
        </Button>
        {!hasAlpha && <OpenIntegration id="qlib">Try the Alpha158 inputs</OpenIntegration>}
      </form>
      {features !== "core" && (
        <p className="text-muted-foreground">
          This trains a challenger. It is tested against our own inputs on the same sessions, and
          can be promoted only if it earns more after costs. It takes about twice as long.
        </p>
      )}
      <p role="status" className={done ? undefined : "sr-only"}>
        {done}
      </p>
      <ActionResult action={action} button={button} />
    </section>
  );
}
