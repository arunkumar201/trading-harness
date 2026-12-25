import { CheckIcon, CopyIcon, ShieldAlertIcon } from "lucide-react";
import { useId, useRef, useState } from "react";

import type { NewLink } from "@/api/types";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatDateTime } from "@/lib/format";
import { joinAddress } from "@/lib/route";

/** A link that was just made. It can't be shown again, so it stays until the person closes it. */
export function NewLinkBox({
  link,
  title,
  onClose,
}: {
  link: NewLink;
  title: string;
  onClose: () => void;
}) {
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  const copy = () => {
    field.current?.select();
    // Without the permission the text is still selected, ready for the keyboard.
    navigator.clipboard?.writeText(field.current?.value ?? "").then(
      () => setCopied(true),
      () => {},
    );
  };
  if (link.secret === null) {
    return (
      <section
        aria-label={title}
        className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-border bg-muted/40 p-3.5"
      >
        <div role="status" className="grid min-w-0 gap-1">
          <p className="font-medium text-foreground">{title}</p>
          <p className="text-xs break-words text-muted-foreground tabular-nums">
            Sent to {link.sent_to}. It works once, until {formatDateTime(link.expires_at)}.
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </section>
    );
  }
  return (
    <section
      aria-label={title}
      className="grid gap-3 rounded-lg border border-border bg-muted/40 p-3.5"
    >
      {link.mail_failed && (
        <Alert variant="destructive">
          <ShieldAlertIcon aria-hidden />
          <AlertDescription>
            The e-mail couldn’t be sent. Pass the link on yourself, and tell whoever runs the
            server.
          </AlertDescription>
        </Alert>
      )}
      <div className="grid gap-1">
        <Label htmlFor={id}>{title}</Label>
        <p id={`${id}-hint`} className="text-xs text-muted-foreground tabular-nums">
          Copy it now, because it is shown only once. Send it to that one person yourself: whoever
          opens it gets in. It works once, until {formatDateTime(link.expires_at)}.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Input
          ref={field}
          id={id}
          readOnly
          value={joinAddress(link.secret)}
          aria-describedby={`${id}-hint`}
          onFocus={(event) => event.target.select()}
          className="h-8 min-w-0 flex-1 bg-background font-mono text-xs"
        />
        <Button size="sm" onClick={copy}>
          {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
          {copied ? "Copied" : "Copy"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      <p role="status" className="sr-only">
        {copied ? "The link is copied." : ""}
      </p>
    </section>
  );
}
