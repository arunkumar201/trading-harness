import { useBrokers } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Broker } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";

import { BrokerCard } from "./broker-card";

const inIndia = ({ currencies }: Broker): boolean => currencies.every((one) => one === "INR");

export function BrokersPage() {
  const refusal = useRefusal("trader", "Connecting a broker");
  const { data, error, refetch } = useBrokers();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading brokers" />;
  }
  const groups = [
    { title: "India", brokers: data.filter(inIndia) },
    { title: "International and currencies", brokers: data.filter((one) => !inIndia(one)) },
  ];
  return (
    <div className="grid gap-6">
      {refusal && <p>{refusal}</p>}
      {groups.map(
        ({ title, brokers }) =>
          brokers.length > 0 && (
            <section key={title} aria-label={title} className="grid min-w-0 gap-3">
              <h2 className="text-base font-semibold">{title}</h2>
              {brokers.map((broker) => (
                <BrokerCard key={broker.id} broker={broker} mayChange={refusal === null} />
              ))}
            </section>
          ),
      )}
    </div>
  );
}
