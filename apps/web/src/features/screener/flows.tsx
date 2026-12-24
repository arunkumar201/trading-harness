import type { MarketFlows } from "@/api/types";
import { formatSignedInr, toneClass } from "@/lib/format";

const Net = ({ value }: { value: number }) => (
  <span className={toneClass(value)}>{formatSignedInr(value)} Cr</span>
);

/** The whole market's, so it stands above the stocks and is no column. */
export function Flows({ flows }: { flows: MarketFlows | null }) {
  if (!flows) return <span className="text-muted-foreground">FII and DII: no data</span>;
  return (
    <span
      title="Foreign (FII) and Indian (DII) institutions: what they bought less what they sold in the whole market that day"
      className="text-muted-foreground"
    >
      FII <Net value={flows.fii_net_cr} />, DII <Net value={flows.dii_net_cr} />
    </span>
  );
}
