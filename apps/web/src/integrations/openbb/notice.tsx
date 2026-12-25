import type { MacroMeta } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { SampleBadge } from "@/components/sample-badge";
import { safeUrl } from "@/lib/safe-url";

/** FRED's terms ask for this wherever its numbers show. */
export function Notice({ meta }: { meta: MacroMeta }) {
  return (
    <p className="flex flex-wrap gap-x-2 px-3 py-2 text-xs text-muted-foreground">
      <span>Source: {meta.source}.</span>
      {meta.synthetic && <SampleBadge />}
      {meta.notice && <span>{meta.notice}</span>}
      {meta.terms_url && (
        <OutsideLink href={safeUrl(meta.terms_url)}>FRED&apos;s terms of use</OutsideLink>
      )}
    </p>
  );
}
