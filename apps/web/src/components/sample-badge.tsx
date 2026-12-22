import { cn } from "@/lib/utils";

/** Marks data that no real market produced. Show it on every panel that shows such data. */
export function SampleBadge({
  label = "Sample data",
  className,
}: {
  label?: string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center rounded-sm bg-sample-fill px-1.5 text-2xs font-semibold whitespace-nowrap text-sample",
        className,
      )}
    >
      {label}
    </span>
  );
}
