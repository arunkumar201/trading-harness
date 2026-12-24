import { CheckIcon, MinusIcon } from "lucide-react";

import { Section } from "../kit";

const TODAY = [
  "Shares listed on NSE and BSE, in rupees to the paisa",
  "Indian trading days and hours, shown in IST",
  "Charges worked out from the published rates",
  "NSE daily prices and announcements, once whoever runs the server loads them",
];

const NOT_YET = [
  "A live price feed: today the app uses sample or end-of-day prices",
  "Orders to a real broker: nothing here can place one",
  "Markets outside India: India comes first",
];

function List({
  title,
  items,
  icon: Icon,
  tone,
}: {
  title: string;
  items: readonly string[];
  icon: typeof CheckIcon;
  tone: string;
}) {
  return (
    <div className="grid content-start gap-4">
      <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
      <ul className="grid">
        {items.map((item) => (
          <li key={item} className="flex gap-3 border-t border-border py-4">
            <Icon aria-hidden className={`mt-1 size-4 shrink-0 ${tone}`} />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Markets() {
  return (
    <Section
      id="markets"
      title="Built for the Indian market first."
      lead="NSE and BSE today, with a clear line between what is there and what is not."
      className="border-t border-border bg-card/40"
    >
      <div className="grid gap-10 md:grid-cols-2">
        <List title="There now" items={TODAY} icon={CheckIcon} tone="text-up" />
        <List title="Not there" items={NOT_YET} icon={MinusIcon} tone="text-muted-foreground" />
      </div>
    </Section>
  );
}
