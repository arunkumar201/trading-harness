import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { PlaceLink } from "@/components/place-link";

import { Section } from "../kit";

const QUESTIONS = [
  [
    "Is real money involved?",
    "No. All money here is practice money, and no order can reach a broker or an exchange.",
  ],
  [
    "Where do the prices come from?",
    "Out of the box they are made up, and every screen that shows them says “Sample”. Whoever runs the server can load NSE daily prices after checking NSE’s terms of use. There is no live price feed yet.",
  ],
  [
    "Do I need an AI key?",
    "Not to look around. Without a model the assistant answers common questions by fixed rules. Some work, such as open questions and research, is better or only possible with one.",
  ],
  [
    "Can the assistant place an order?",
    "It can prepare a paper order. Only you can send it, with the button on the card.",
  ],
  [
    "Is this investment advice?",
    "No. The app shows information, estimates and tests on past prices. It doesn’t tell you to buy or sell, and forecasts are often wrong.",
  ],
  [
    "How do I get an account?",
    "An admin of a workspace adds you, or sends you an invitation link. Whoever installs the app makes the first admin.",
  ],
] as const;

const MORE = [
  ["/docs", "Read the docs", "Install it, sign in and place a first paper order."],
  ["/legal/risk", "Read the risk notice", "What the forecasts and paper results can’t tell you."],
  ["/contact", "Ask a question", "Where to report a problem or ask for something."],
] as const;

export function Faq() {
  return (
    <Section
      id="questions"
      title="Questions people ask."
      className="border-t border-border bg-card/40"
    >
      <div className="grid items-start gap-10 lg:grid-cols-[1.6fr_1fr]">
        <Accordion type="single" collapsible className="min-w-0">
          {QUESTIONS.map(([question, answer]) => (
            <AccordionItem key={question} value={question}>
              <AccordionTrigger className="min-h-14 items-center text-base sm:text-lg">
                {question}
              </AccordionTrigger>
              <AccordionContent className="max-w-[65ch] text-base text-muted-foreground">
                {answer}
              </AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
        <ul className="grid rounded-2xl border border-border bg-card px-5">
          {MORE.map(([to, title, text]) => (
            <li key={to} className="border-t border-border first:border-t-0">
              <PlaceLink to={to} plain className="group grid min-h-16 content-center gap-1 py-4">
                <span className="font-semibold group-hover:underline">{title}</span>
                <span className="text-sm text-muted-foreground">{text}</span>
              </PlaceLink>
            </li>
          ))}
        </ul>
      </div>
    </Section>
  );
}
