import type * as React from "react";
import { Toaster as Sonner, type ToasterProps } from "sonner";

const STYLE = {
  "--normal-bg": "var(--popover)",
  "--normal-text": "var(--popover-foreground)",
  "--normal-border": "var(--border)",
  "--border-radius": "var(--radius-lg)",
  fontFamily: "inherit",
} as React.CSSProperties;

export function Toaster(props: ToasterProps) {
  return <Sonner position="bottom-left" style={STYLE} {...props} />;
}
