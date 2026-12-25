import { ShieldCheckIcon } from "lucide-react";

import { useBrokers } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Broker } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

import { BrokerCard } from "./broker-card";

const inIndia = ({ currencies }: Broker): boolean => currencies.every((one) => one === "INR");

export function BrokersPage() {
  const refusal = useRefusal("trader", "Connecting a broker");
  const { data, error, refetch } = useBrokers();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading brokers" variant="cards" />;
  }
  const groups = [
    { title: "India", brokers: data.filter(inIndia) },
    { title: "International and currencies", brokers: data.filter((one) => !inIndia(one)) },
  ];
  return (
    <div className="grid gap-6">
      <Alert variant="info">
        <ShieldCheckIcon aria-hidden />
        <AlertTitle>Read-only — places no real orders</AlertTitle>
        <AlertDescription>
          Connect a broker to inspect holdings and cash balances in one place. Order routing is
          disabled across the harness.
        </AlertDescription>
      </Alert>
      {refusal && (
        <Alert>
          <AlertDescription className="text-foreground">{refusal}</AlertDescription>
        </Alert>
      )}
      {groups.map(
        ({ title, brokers }) =>
          brokers.length > 0 && (
            <section key={title} aria-label={title} className="grid min-w-0 gap-3.5">
              <h2 className="text-base font-semibold tracking-tight text-foreground">{title}</h2>
              <div className="grid gap-4">
                {brokers.map((broker) => (
                  <BrokerCard key={broker.id} broker={broker} mayChange={refusal === null} />
                ))}
              </div>
            </section>
          ),
      )}
    </div>
  );
}
