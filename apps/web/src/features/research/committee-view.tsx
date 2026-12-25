import type { Balance, CitedText, DebatePoint, ResearchDebate } from "@/api/types";

import { Section } from "./section";

const VERDICTS: Record<Balance, string> = {
  leans_for: "The proven claims lean for the stock.",
  leans_against: "The proven claims lean against the stock.",
  mixed: "The evidence is mixed.",
  too_little: "Too little is proven to lean either way.",
};
const NAMES = { for: "Bull", against: "Bear" } as const;

interface Props {
  debate: ResearchDebate;
  /** Opens the claim at this place in the report, from 1. */
  onClaim: (place: number) => void;
}

/** What the committee made of the claims. Every sentence is a model's, so it is shown as text. */
export function CommitteeView({ debate, onClaim }: Props) {
  const { points, balance } = debate;
  const nameOf = (id: string) => {
    const mine = points.find((point) => point.id === id);
    if (!mine) return id;
    const place = points.filter(({ side }) => side === mine.side).indexOf(mine) + 1;
    return `${NAMES[mine.side]} ${place}`;
  };
  return (
    <>
      <p role="note" className="border-l-2 border-primary pl-2">
        <strong className="font-medium">
          {balance ? VERDICTS[balance] : "The risk review did not finish, so there is no verdict."}
        </strong>{" "}
        This weighs the evidence. It is not advice to buy or sell.
      </p>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(16rem,100%),1fr))] gap-3">
        {(["for", "against"] as const).map((side) => (
          <Section key={side} title={`${NAMES[side]}: the case ${side} the stock`}>
            <Points
              label={`${NAMES[side]}'s points`}
              points={points.filter((point) => point.side === side)}
              nameOf={nameOf}
              onClaim={onClaim}
            />
          </Section>
        ))}
      </div>
      <Lines title="Risk review" lines={debate.risks} onClaim={onClaim} />
      <Lines title="What they could not settle" lines={debate.unsettled} onClaim={onClaim} />
      <Lines title="What would change this" lines={debate.invalidation} onClaim={onClaim} />
    </>
  );
}

function Points({
  label,
  points,
  nameOf,
  onClaim,
}: {
  label: string;
  points: readonly DebatePoint[];
  nameOf: (id: string) => string;
  onClaim: Props["onClaim"];
}) {
  if (!points.length) return <p className="text-muted-foreground">Nothing stood the checks.</p>;
  return (
    <ol aria-label={label} className="flex flex-col gap-2">
      {points.map((point) => (
        <li key={point.id} className="border-l-2 pl-2">
          <p className="text-xs text-muted-foreground">
            {nameOf(point.id)}
            {point.answers && `, in answer to ${nameOf(point.answers)}`}
          </p>
          <Cited line={point} onClaim={onClaim} />
        </li>
      ))}
    </ol>
  );
}

function Lines({
  title,
  lines,
  onClaim,
}: {
  title: string;
  lines: readonly CitedText[];
  onClaim: Props["onClaim"];
}) {
  if (!lines.length) return null;
  return (
    <Section title={title}>
      <ul aria-label={title} className="flex flex-col gap-2">
        {lines.map((line, i) => (
          // oxlint-disable-next-line react/no-array-index-key -- texts can repeat and never move
          <li key={i} className="border-l-2 pl-2">
            <Cited line={line} onClaim={onClaim} />
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Cited({ line, onClaim }: { line: CitedText; onClaim: Props["onClaim"] }) {
  return (
    <>
      <p className="break-words">
        <bdi>{line.text}</bdi>
      </p>
      <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
        {line.claims.map((place) => (
          <button
            key={place}
            type="button"
            className="rounded-xs underline underline-offset-2 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => onClaim(place)}
          >
            Claim {place}
          </button>
        ))}
        {!line.claims.length && "From the price figures"}
      </p>
    </>
  );
}
