/** Where the keyboard was before a dialog took it. */
let before: Element | null = null;

/** Call this before opening a dialog. One dialog opened from another keeps the first place. */
export function rememberFocus(): void {
  const now = document.activeElement;
  if (!now?.closest("[role=dialog]")) before = now;
}

/** Gives the focus back, unless what the person chose has already taken it somewhere else. */
export function returnFocus(): void {
  const now = document.activeElement;
  const lost = !now || now === document.body || now.closest("[role=dialog][data-state=closed]");
  if (!lost || !(before instanceof HTMLElement) || !before.isConnected) return;
  // A tab opens when it gets the focus. If another one was opened meanwhile, that one gets it.
  const list = before.getAttribute("role") === "tab" ? before.closest("[role=tablist]") : null;
  const open = list?.querySelector<HTMLElement>("[role=tab][aria-selected=true]");
  (open ?? before).focus();
}
