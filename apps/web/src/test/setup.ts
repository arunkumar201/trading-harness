import "@testing-library/jest-dom/vitest";

import { act, cleanup } from "@testing-library/react";
import { afterAll, afterEach, vi } from "vitest";

import { handOver } from "@/lib/belongings";

afterEach(() => {
  // Drops a change of the address that still waits, which would end up in the next test. It takes the
  // adapter that `cleanup` removes.
  act(() => void window.dispatchEvent(new PopStateEvent("popstate")));
  cleanup();
  handOver(""); // what a signed-in person kept must not show in the next test
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

// A change of the address is written a little later, on a timer. Let the last one of a file happen while
// there is still a page: afterwards it fails the whole run with "location is not defined".
afterAll(async () => {
  vi.useRealTimers();
  await new Promise((resolve) => setTimeout(resolve, 150));
});

// jsdom has none of these, and Radix, the panels and the virtual lists need them.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("ResizeObserver", ResizeObserverStub);
Element.prototype.scrollIntoView = () => {};
Element.prototype.hasPointerCapture = () => false;
Element.prototype.setPointerCapture = () => {};
Element.prototype.releasePointerCapture = () => {};
window.matchMedia = (query: string) =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }) as unknown as MediaQueryList;
