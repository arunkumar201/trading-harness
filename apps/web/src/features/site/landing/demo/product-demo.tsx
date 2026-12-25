import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { Section, Window } from "../../kit";
import { BacktestDemo } from "./backtest-demo";
import { OrderDemo } from "./order-demo";
import { ResearchDemo } from "./research-demo";

const DEMOS = [
  { key: "order", title: "Paper order", Demo: OrderDemo },
  { key: "research", title: "Research", Demo: ResearchDemo },
  { key: "backtest", title: "Backtest", Demo: BacktestDemo },
];

export function ProductDemo() {
  return (
    <Section
      id="try"
      title="Try it before you sign in."
      lead="Three scripted previews with invented companies. Nothing you press here is sent or saved."
    >
      <Tabs defaultValue="order" className="min-w-0 gap-4">
        <TabsList
          aria-label="Previews"
          className="max-w-full flex-wrap group-data-[orientation=horizontal]/tabs:h-auto"
        >
          {DEMOS.map(({ key, title }) => (
            <TabsTrigger key={key} value={key} className="min-h-11 px-4">
              {title}
            </TabsTrigger>
          ))}
        </TabsList>
        {DEMOS.map(({ key, title, Demo }) => (
          <TabsContent key={key} value={key} className="min-w-0">
            <Window title={title}>
              <Demo />
            </Window>
          </TabsContent>
        ))}
      </Tabs>
    </Section>
  );
}
