import { CtaBand, PageHero, Section } from "../kit";

const PRINCIPLES = [
  [
    "Practice money first",
    "The app places no real orders. An idea can be tried, sized and followed before anything is at risk.",
  ],
  [
    "Code holds the limits",
    "The assistant can draft an order. It can’t skip a risk limit, and a person confirms the draft.",
  ],
  [
    "Say what is made up",
    "Sample and stale data are marked on the screen, so a sample price never passes for a real one.",
  ],
  [
    "Show the source",
    "A research claim carries where it came from. Past results are shown with their costs.",
  ],
] as const;

export function AboutPage() {
  return (
    <>
      <PageHero
        title="About Trading harness"
        lead="A workspace to research shares and practise trading them, built for the Indian market first."
      />

      <Section title="What it is">
        <div className="grid max-w-[65ch] gap-4 text-lg">
          <p>
            One place for a watchlist, charts, a screener, news, research reports, backtests,
            forecasts, alerts and a paper account, with an assistant beside them.
          </p>
          <p>
            It starts on sample data with no keys. A real price source and an AI model are connected
            by whoever runs the server.
          </p>
          <p>
            It is not a broker and not an adviser. It gives information, and the decisions are
            yours.
          </p>
        </div>
      </Section>

      <Section title="How we build it" className="border-t border-border">
        <dl className="grid max-w-4xl">
          {PRINCIPLES.map(([title, text]) => (
            <div
              key={title}
              className="grid gap-2 border-t border-border py-6 md:grid-cols-[1fr_2fr] md:gap-8"
            >
              <dt className="text-lg font-semibold">{title}</dt>
              <dd className="text-muted-foreground">{text}</dd>
            </div>
          ))}
        </dl>
      </Section>

      <Section title="India first" className="border-t border-border">
        <p className="max-w-[65ch] text-lg">
          Shares listed on NSE and BSE come first: exchange calendars, company announcements, Indian
          charges and rupees to the paisa. Other markets are not offered today.
        </p>
      </Section>

      <CtaBand title="Look around" lead="Read what each part does, then try it on sample data." />
    </>
  );
}
