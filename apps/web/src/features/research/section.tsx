import type { ReactNode } from "react";

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h4 className="mb-1 border-b pb-0.5 text-xs font-medium text-muted-foreground">{title}</h4>
      {children}
    </section>
  );
}
