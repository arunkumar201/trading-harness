import { useId } from "react";

import { errorMessage } from "@/api/client";
import { useLeadMessages, useSetLeadMessages } from "@/api/lead-queries";
import { useRefusal } from "@/api/roles";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { formatDate } from "@/lib/format";

/** The evening list by e-mail, for yourself. Nothing shows where no mail can be sent. */
export function EmailChoice() {
  const id = useId();
  const { data } = useLeadMessages();
  const set = useSetLeadMessages();
  const refusal = useRefusal("trader", "Turning the e-mail on or off");
  if (!data?.available) return null;
  const off = refusal !== null || set.isPending;
  return (
    <fieldset className="flex flex-col gap-1.5 border-t pt-2 text-xs">
      <legend className="sr-only">The evening list by e-mail</legend>
      <Label htmlFor={`${id}-on`} className="flex items-center gap-2 text-xs">
        <Switch
          id={`${id}-on`}
          checked={data.on}
          disabled={off}
          onCheckedChange={(on) => set.mutate({ on, when_empty: data.when_empty })}
        />
        E-mail me the evening list
      </Label>
      {data.on && (
        <Label htmlFor={`${id}-empty`} className="flex items-center gap-2 text-xs">
          <Switch
            id={`${id}-empty`}
            checked={data.when_empty}
            disabled={off}
            onCheckedChange={(whenEmpty) => set.mutate({ on: true, when_empty: whenEmpty })}
          />
          Also on days with no lead
        </Label>
      )}
      <p className="wrap-anywhere text-muted-foreground">
        {refusal ?? (data.email ? `It goes to ${data.email}.` : "")}
      </p>
      {data.last && !data.last.sent && (
        <p className="text-destructive">The e-mail of {formatDate(data.last.day)} did not go.</p>
      )}
      {set.error && (
        <p role="alert" className="text-destructive">
          {errorMessage(set.error)}
        </p>
      )}
    </fieldset>
  );
}
