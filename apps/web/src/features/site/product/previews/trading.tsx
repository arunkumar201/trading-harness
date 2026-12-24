import { useState } from "react";

import { Progress } from "@/components/ui/progress";

import { Choice, Line, rupees } from "./bits";

const SIDES = ["Buy", "Sell"] as const;
const QUANTITIES = ["25", "50", "100"] as const;

export function PaperTrading() {
  const [side, setSide] = useState<(typeof SIDES)[number]>("Buy");
  const [quantity, setQuantity] = useState<(typeof QUANTITIES)[number]>("25");
  const [sent, setSent] = useState<string | null>(null);
  const order = `${side} ${quantity} ZELQORA`;
  const value = Number(quantity) * 2847.4;
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Side" options={SIDES} value={side} onChange={setSide} />
      <Choice label="Quantity" options={QUANTITIES} value={quantity} onChange={setQuantity} />
      <p className="flex flex-wrap justify-between gap-2 border-t border-border pt-3 text-sm">
        <span className="text-muted-foreground">Order value, about</span>
        <span className="num">{rupees(value)}</span>
      </p>
      <button
        type="button"
        onClick={() => setSent(order)}
        className="min-h-11 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
      >
        Send paper order: {order}
      </button>
      <p role="status" className="min-h-6 text-sm text-muted-foreground">
        {sent ? `Sent: ${sent}. On sample prices it fills at the next price, within seconds.` : ""}
      </p>
    </div>
  );
}

/** The limits a new paper account starts with, and how much of each a sample account uses. */
const LIMITS = [
  ["One order", "up to ₹2,00,000", 35],
  ["One stock", "up to 25% of the account", 60],
  ["One sector", "up to 50% of the account", 48],
  ["Open positions", "up to 10", 40],
  ["Loss in one session", "up to ₹30,000", 12],
] as const;

export function RiskLimitsPreview() {
  const [stopped, setStopped] = useState(false);
  return (
    <div className="grid gap-4 p-4">
      <ul className="grid gap-3">
        {LIMITS.map(([name, limit, used]) => (
          <li key={name} className="grid gap-1.5">
            <p className="flex flex-wrap justify-between gap-2 text-sm">
              <span className="font-medium">{name}</span>
              <span className="text-muted-foreground">{limit}</span>
            </p>
            <Progress aria-label={`${name}: ${used}% used`} value={used} className="h-1.5" />
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => setStopped((value) => !value)}
        className="min-h-11 rounded-md border border-destructive px-4 text-sm font-medium text-destructive"
      >
        {stopped ? "Allow trading again" : "Stop trading"}
      </button>
      <p role="status" className="min-h-6 text-sm text-muted-foreground">
        {stopped ? "Trading is stopped. Waiting orders are cancelled and new ones refused." : ""}
      </p>
    </div>
  );
}

const RULES = ["Momentum", "Mean reversion", "Equal weight"] as const;
const BENCHMARK = [10, 10, 11, 11, 12, 13, 12, 14, 14, 15, 15, 16];
const CURVES: Record<(typeof RULES)[number], readonly number[]> = {
  Momentum: [10, 12, 11, 15, 14, 13, 17, 19, 16, 18, 21, 20],
  "Mean reversion": [10, 9, 11, 10, 13, 12, 12, 14, 13, 15, 14, 16],
  "Equal weight": [10, 11, 12, 11, 13, 14, 13, 15, 16, 15, 17, 18],
};

export function Backtests() {
  const [rule, setRule] = useState<(typeof RULES)[number]>("Momentum");
  const bounds = [...BENCHMARK, ...CURVES[rule]];
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Rule" options={RULES} value={rule} onChange={setRule} />
      <div className="relative h-40">
        <Line
          points={BENCHMARK}
          bounds={bounds}
          className="absolute inset-0 size-full text-muted-foreground/60"
        />
        <Line
          points={CURVES[rule]}
          bounds={bounds}
          className="absolute inset-0 size-full text-primary"
        />
      </div>
      <p className="text-sm text-muted-foreground">
        Gold: {rule.toLowerCase()} after charges. Grey: the benchmark. The curves are made up.
      </p>
      <ul className="flex flex-wrap gap-2 text-xs text-muted-foreground">
        {["Brokerage", "STT", "Exchange fees", "Stamp duty", "GST"].map((charge) => (
          <li key={charge} className="rounded-full border border-border px-2 py-1">
            {charge}
          </li>
        ))}
      </ul>
    </div>
  );
}
