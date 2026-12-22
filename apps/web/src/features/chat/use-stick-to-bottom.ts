import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

const NEAR_PX = 32;

/** Follows new content while the reader is at the bottom, and leaves them alone when they are not. */
export function useStickToBottom() {
  const viewport = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const [away, setAway] = useState(false);

  const jump = useCallback(() => {
    following.current = true;
    setAway(false);
    const element = viewport.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, []);

  const onScroll = useCallback(() => {
    const element = viewport.current;
    if (!element) return;
    const left = element.scrollHeight - element.scrollTop - element.clientHeight;
    following.current = left <= NEAR_PX;
    setAway(!following.current);
  }, []);

  // After every render of the list, because any of them can have added a line.
  useLayoutEffect(() => {
    const element = viewport.current;
    if (element && following.current) element.scrollTop = element.scrollHeight;
  });

  // The list gets shorter when the message box grows, which would cover the last line.
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver(() => {
      if (following.current) element.scrollTop = element.scrollHeight;
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return { viewport, onScroll, away, jump };
}
