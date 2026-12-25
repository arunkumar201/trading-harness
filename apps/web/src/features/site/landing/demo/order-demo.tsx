import { SendIcon } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { SAMPLE_SHARES } from "../../catalog";
import { percent, rupees } from "../format";
import { Ask, Bubble, DemoFrame, Picker, Progress } from "./frame";

/** The default limit on one order, as `RiskLimits.max_order_value` has it. */
const MAX_ORDER = 200_000;
const QUANTITIES = [10, 25, 75] as const;
const SHARES = SAMPLE_SHARES.map(({ symbol, price, change }) => ({
  key: symbol,
  title: symbol,
  note: `${rupees(price)} ${percent(change)}`,
}));

export function OrderDemo() {
  const [symbol, setSymbol] = useState<(typeof SAMPLE_SHARES)[number]["symbol"]>("ZELQORA");
  const [quantity, setQuantity] = useState<number>(25);
  const [answer, setAnswer] = useState<"yes" | "no" | null>(null);
  const share = SAMPLE_SHARES.find((one) => one.symbol === symbol) ?? SAMPLE_SHARES[0];
  const value = share.price * quantity;
  const refused = value > MAX_ORDER;
  const order = `${quantity} ${share.symbol}`;
  const over = `${rupees(value)} is over the ${rupees(MAX_ORDER)} limit on one order.`;
  return (
    <DemoFrame
      list={
        <Picker
          label="Shares"
          options={SHARES}
          value={symbol}
          onPick={(key) => {
            setSymbol(key);
            setAnswer(null);
          }}
        />
      }
      ask={
        <Ask title="Go ahead?">
          <fieldset className="grid gap-1.5">
            <legend className="mb-1.5 text-xs text-muted-foreground">Shares to buy</legend>
            <div className="grid grid-cols-3 gap-2">
              {QUANTITIES.map((one) => (
                <Button
                  key={one}
                  type="button"
                  variant={one === quantity ? "default" : "outline"}
                  aria-pressed={one === quantity}
                  onClick={() => {
                    setQuantity(one);
                    setAnswer(null);
                  }}
                  className="num h-11"
                >
                  {one}
                </Button>
              ))}
            </div>
          </fieldset>
          <p className="text-sm">
            Buy {order} at market with practice money, about{" "}
            <span className="num">{rupees(value)}</span>.
          </p>
          <p className="text-xs text-muted-foreground">Nothing is placed until you confirm.</p>
          <div className="grid grid-cols-2 gap-2">
            <Button
              type="button"
              variant="outline"
              className="h-11 aria-disabled:cursor-default aria-disabled:opacity-50"
              aria-disabled={answer === "yes"}
              onClick={() => setAnswer(answer === "yes" ? "yes" : "no")}
            >
              Not now
            </Button>
            <Button
              type="button"
              // After a yes it stays focusable, so the keyboard keeps its place.
              className="h-11 aria-disabled:cursor-default aria-disabled:opacity-50"
              disabled={refused}
              aria-disabled={answer === "yes"}
              onClick={() => setAnswer("yes")}
            >
              <SendIcon aria-hidden />
              Confirm
            </Button>
          </div>
        </Ask>
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold">{share.name}</p>
        <Badge variant={refused ? "warning" : "up"}>{refused ? "Refused" : "Within limits"}</Badge>
      </div>
      <Progress
        steps={["Ask", "Draft", "Risk check", "Confirm"]}
        reached={refused ? 2 : answer === "yes" ? 4 : 3}
        refused={refused}
      />
      <div className="grid gap-3">
        <Bubble from="you">Buy {order} for practice.</Bubble>
        <Bubble from="app">
          Here is a draft paper order at the sample price of {rupees(share.price)}. It waits for
          your yes.
        </Bubble>
        <div role="status" className="grid min-h-16 content-start gap-3">
          {refused && <Bubble from="app">Refused by your risk limits: {over}</Bubble>}
          {!refused && answer === "yes" && (
            <Bubble from="app">
              Sent to the practice account. It never fills at once: it waits for a later price.
            </Bubble>
          )}
          {answer === "no" && <Bubble from="app">Left as a draft. Nothing was placed.</Bubble>}
        </div>
      </div>
    </DemoFrame>
  );
}
