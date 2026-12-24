import type { Announcement } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { formatSession } from "@/lib/format";

import { nseUrl } from "./event-text";
import { Row } from "./row";
import { StockButton } from "./stock-button";

/** Outside text. React shows it as it is, never as markup, and `bdi` keeps its direction to itself. */
export function AnnouncementRow({
  ticker,
  item,
  tag,
  sample,
}: {
  ticker: string;
  item: Announcement;
  tag: string | null;
  sample: string | null;
}) {
  const file = nseUrl(item.attachment);
  return (
    <Row tag={tag} sample={sample}>
      <p className="flex flex-wrap items-baseline gap-x-2">
        <StockButton symbol={ticker} />
        <bdi className="min-w-0 font-medium break-words">{item.subject}</bdi>
      </p>
      <ul className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        {item.category && (
          <li className="break-words">
            <bdi>{item.category}</bdi>
          </li>
        )}
        <li>
          <time dateTime={item.date}>{formatSession(item.date)}</time>
        </li>
        {file && (
          <li>
            <OutsideLink href={file}>
              File on nseindia.com<span className="sr-only">: {item.subject}</span>
            </OutsideLink>
          </li>
        )}
      </ul>
    </Row>
  );
}
