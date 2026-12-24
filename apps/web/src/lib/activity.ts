/** Whether someone is at the screen, from the last touch of mouse, keyboard or glass. */

const IDLE_AFTER_MS = 60_000;
const EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

let last = Date.now();

if (typeof window !== "undefined") {
  const note = () => {
    last = Date.now();
  };
  for (const name of EVENTS) window.addEventListener(name, note, { capture: true, passive: true });
}

export const isIdle = (): boolean => Date.now() - last > IDLE_AFTER_MS;

/** For a press that says "I'm here", whatever made the press. */
export const markActive = (): void => {
  last = Date.now();
};
