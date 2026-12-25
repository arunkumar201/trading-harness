/** Small parts that the pictures of the product share. */
import { cn } from "@/lib/utils";

export function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly T[];
  value: T;
  onChange: (next: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={option === value}
          onClick={() => onChange(option)}
          className="min-h-11 rounded-md border border-border px-3 text-sm text-muted-foreground aria-pressed:border-primary aria-pressed:bg-accent aria-pressed:text-foreground sm:min-h-9"
        >
          {option}
        </button>
      ))}
    </div>
  );
}

export function Change({ value }: { value: number }) {
  return (
    <span className={cn("num text-sm", value < 0 ? "text-down" : "text-up")}>
      {value < 0 ? "-" : "+"}
      {Math.abs(value).toFixed(2)}%
    </span>
  );
}

export const rupees = (value: number): string =>
  `₹${value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/**
 * A line through the points, drawn to the width it is given. Lines drawn over each other need the same
 * `bounds`, or each fills the height by itself.
 */
export function Line({
  points,
  className,
  bounds = points,
}: {
  points: readonly number[];
  className: string;
  bounds?: readonly number[];
}) {
  const low = Math.min(...bounds);
  const range = Math.max(...bounds) - low || 1;
  const path = points
    .map((point, at) => {
      const x = (at / (points.length - 1)) * 100;
      const y = 38 - ((point - low) / range) * 36;
      return `${at ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg aria-hidden viewBox="0 0 100 40" preserveAspectRatio="none" className={className}>
      <path
        d={path}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}
