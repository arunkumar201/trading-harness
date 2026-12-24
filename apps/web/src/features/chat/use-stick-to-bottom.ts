import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

const NEAR_PX = 32;
const QUESTION_GAP_PX = 12;

/**
 * Where a growing answer is followed to: the bottom, but never past the question it answers. So a long
 * answer is read from its start.
 */
function restingPlace(element: HTMLElement): number {
  const bottom = element.scrollHeight - element.clientHeight;
  const question = [...element.querySelectorAll<HTMLElement>("[data-question]")].at(-1);
  if (!question) return 0; // an empty chat is read from its top
  const top =
    question.getBoundingClientRect().top - element.getBoundingClientRect().top + element.scrollTop;
  return Math.min(bottom, top - QUESTION_GAP_PX);
}

/** Only ever down: the reader may have gone on reading below. */
function follow(element: HTMLElement): void {
  const place = restingPlace(element);
  if (element.scrollTop < place) element.scrollTop = place;
}

/** Follows new content while the reader is at the end, and leaves them alone when they are not. */
export function useStickToBottom() {
  const viewport = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const lastTop = useRef(0);
  const [away, setAway] = useState(false);

  const jump = useCallback(() => {
    following.current = true;
    setAway(false);
    const element = viewport.current;
    if (!element) return;
    element.scrollTop = element.querySelector("[data-question]") ? element.scrollHeight : 0;
    lastTop.current = element.scrollTop;
  }, []);

  const onScroll = useCallback(() => {
    const element = viewport.current;
    if (!element) return;
    const left = element.scrollHeight - element.scrollTop - element.clientHeight;
    // Content that grows moves the end away without a scroll. Only a move up says "leave me here".
    if (element.scrollTop >= restingPlace(element) - NEAR_PX) following.current = true;
    else if (element.scrollTop < lastTop.current) following.current = false;
    lastTop.current = element.scrollTop;
    setAway(left > NEAR_PX);
  }, []);

  // After every render of the list, because any of them can have added a line.
  useLayoutEffect(() => {
    const element = viewport.current;
    if (element && following.current) follow(element);
  });

  // The list gets shorter when the message box grows, which would cover the last line.
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(() => {
      if (following.current) follow(element);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return { viewport, onScroll, away, jump };
}
