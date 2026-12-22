import { useEffect, useState } from "react";

/** `value` once it has stood still for `delay` milliseconds. Use it with strings and numbers. */
export function useDebounced<T extends string | number>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}
