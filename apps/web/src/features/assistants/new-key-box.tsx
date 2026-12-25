import { CheckIcon, CopyIcon } from "lucide-react";
import { useState } from "react";

import type { NewMcpKey } from "@/api/types";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

/** The setting that most assistants with MCP read, for one server over HTTP. */
const configuration = (address: string, key: string): string =>
  JSON.stringify(
    {
      mcpServers: {
        "trading-harness": {
          type: "http",
          url: address,
          headers: { Authorization: `Bearer ${key}` },
        },
      },
    },
    null,
    2,
  );

/** A key that was just made. It can't be shown again, so it stays until the person closes it. */
export function NewKeyBox({ made, onClose }: { made: NewMcpKey; onClose: () => void }) {
  const address = location.origin + made.path;
  return (
    <section
      aria-label={`Key for ${made.name}`}
      className="grid min-w-0 gap-3 rounded-lg border border-border bg-muted/40 p-4"
    >
      <p className="max-w-prose text-sm text-foreground tabular-nums">
        Copy it now, because the key is shown only once. It works until{" "}
        {formatDate(made.expires_at)}, or until you remove it.
      </p>
      <Copyable label="Key" text={made.key} />
      <Copyable label="Address" text={address} />
      <Copyable label="Configuration" text={configuration(address, made.key)} />
      <p className="max-w-prose text-xs text-muted-foreground">
        Most assistants take this configuration as it is. The key is in it, so keep it to yourself.
      </p>
      <Button size="sm" variant="ghost" className="w-fit" onClick={onClose}>
        Close
      </Button>
    </section>
  );
}

function Copyable({ label, text }: { label: string; text: string }) {
  const [said, setSaid] = useState("");
  const copy = () => {
    // Pages opened over plain http have no clipboard.
    if (!navigator.clipboard) return setSaid("Select the text and copy it.");
    navigator.clipboard.writeText(text).then(
      () => setSaid("Copied"),
      () => setSaid("Select the text and copy it."),
    );
  };
  return (
    <div className="grid min-w-0 gap-1.5">
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-foreground">{label}</span>
        <Button
          size="xs"
          variant="outline"
          aria-label={`Copy ${label.toLowerCase()}`}
          onClick={copy}
        >
          {said === "Copied" ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />} Copy
        </Button>
        <span role="status" className="text-xs text-muted-foreground">
          {said}
        </span>
      </div>
      <pre className="rounded-md border border-border bg-background p-2.5 font-mono text-xs break-all whitespace-pre-wrap select-all">
        {text}
      </pre>
    </div>
  );
}
