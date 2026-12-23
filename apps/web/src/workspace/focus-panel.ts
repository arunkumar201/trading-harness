import type { PanelId } from "./panels";

/** Moves the keyboard to a panel: to its tab, or to the panel itself where it has none. */
export function focusPanel(id: PanelId): void {
  // After the panel is drawn and the dialog that asked for it has let go of the focus.
  requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-panel="${id}"]`)?.focus());
}
