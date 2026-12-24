import { CheckIcon } from "lucide-react";

import { errorMessage } from "@/api/client";
import { LIST_LIMIT, useAlertNotifications, useMarkRead } from "@/api/tool-queries";
import type { AlertNotification } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";

const SEVERITY = { info: null, warning: "Warning", critical: "Critical" } as const;

export function NotificationList() {
  const { data, error, refetch } = useAlertNotifications();
  const markRead = useMarkRead();
  const notifications = data?.data.notifications ?? [];
  const unread = notifications.filter(({ read_at }) => !read_at).map(({ id }) => id);

  return (
    <section aria-label="Messages">
      <div className="flex min-h-9 flex-wrap items-center gap-x-2 border-b px-2.5 py-1">
        <h3 className="font-medium">Messages</h3>
        {data && data.data.unread > 0 && (
          <span className="text-xs text-muted-foreground">{data.data.unread} unread</span>
        )}
        {unread.length > 1 && (
          <Button
            variant="outline"
            size="xs"
            className="ml-auto"
            disabled={markRead.isPending}
            onClick={() => markRead.mutate(unread)}
          >
            Mark all as read
          </Button>
        )}
      </div>
      {(markRead.error || (data && error)) && (
        <p role="alert" className="px-2.5 py-1.5 text-xs text-destructive">
          {markRead.error
            ? errorMessage(markRead.error)
            : "Last refresh failed. Newer messages may be missing."}
        </p>
      )}
      {data ? (
        notifications.length ? (
          <ul aria-label="Messages">
            {notifications.map((item) => (
              <NotificationRow
                key={item.id}
                item={item}
                busy={markRead.isPending}
                onRead={() => markRead.mutate([item.id])}
              />
            ))}
          </ul>
        ) : (
          <p className="px-2.5 py-3 text-muted-foreground">
            No messages yet. They come here when an alert triggers, or when a price goes against a
            forecast that the app watches.
          </p>
        )
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading messages" rows={3} />
      )}
      {notifications.length >= LIST_LIMIT && (
        <p className="px-2.5 py-1.5 text-xs text-muted-foreground">
          Only the newest {LIST_LIMIT} are shown.
        </p>
      )}
    </section>
  );
}

/** The title and body can quote a headline from outside, so they are shown as plain text only. */
function NotificationRow({
  item,
  busy,
  onRead,
}: {
  item: AlertNotification;
  busy: boolean;
  onRead: () => void;
}) {
  const severity = SEVERITY[item.severity];
  const symbol = item.instrument_id && toKey(item.instrument_id);
  return (
    <li className="flex items-start gap-2 border-b px-2.5 py-1.5">
      <div className="min-w-0 flex-1 wrap-anywhere">
        <p className={cn(!item.read_at && "font-semibold")}>
          {severity && <span className="text-destructive">{severity}: </span>}
          {item.title}
        </p>
        <p className="text-xs whitespace-pre-line text-muted-foreground">{item.body}</p>
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          {item.read_at ? "Read" : "Unread"}, {formatDateTime(item.created_at)}
          {item.is_sample && <SampleBadge label="Sample" />}
          {symbol && (
            <Button
              variant="link"
              size="xs"
              className="h-auto p-0"
              onClick={() => usePreferences.getState().setSymbol(symbol)}
            >
              Show {labelOf(symbol)}
            </Button>
          )}
        </p>
      </div>
      {!item.read_at && (
        <Button
          variant="ghost"
          size="icon-xs"
          disabled={busy}
          aria-label={`Mark as read: ${item.title}`}
          title="Mark as read"
          onClick={onRead}
        >
          <CheckIcon />
        </Button>
      )}
    </li>
  );
}
