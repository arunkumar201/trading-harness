# Notifications and webhooks: what a screen needs

For whoever builds the screens. All paths are under `/api/v1`, use the session cookie like every other call, and have types in
`apps/web/src/api/schema.gen.ts`. The rules behind them are in [contract.md](contract.md#notifications-and-webhooks).

## The bell and the feed (everyone)

1. Load the first page: `GET /notifications?limit=20`.
2. Open one stream per browser tab: `new EventSource("/api/v1/notifications/stream?after=<seq of the newest one you have>")`.
   With an empty feed, use `after=0`. The browser reconnects by itself and gets what it missed.
3. When someone opens the list or presses "mark all as read": `POST /notifications/read`.

```json
{
  "notifications": [
    {
      "id": "notification-id",
      "seq": 1842,
      "type": "order.filled.v1",
      "kind": "order",
      "severity": "info",
      "title": "Bought 10 RELIANCE at ₹1,500.00",
      "body": "The paper order is filled.",
      "instrument_id": "NSE:RELIANCE",
      "ref_id": "order-id",
      "is_sample": true,
      "at": "2026-12-24T10:00:00+00:00",
      "read_at": null
    }
  ],
  "unread": 3,
  "next": 1790
}
```

The stream has two events. The first `unread` comes at once, so the badge needs no call of its own. It also comes when another tab or
device reads something.

```text
id: 1843
event: notification
data: {"id":"…","seq":1843,"kind":"alert","severity":"warning","title":"RELIANCE above 1,500", …}

event: unread
data: {"unread":4}
```

| Send | For |
|---|---|
| `POST /notifications/read` `{"ids":["…"]}` | Some, 100 at most. Answers `{"unread":2}` |
| `POST /notifications/read` `{"up_to":1843}` | All up to that `seq`: "mark all as read" without losing one that came just now |
| `GET /notifications?before=1790` | The next page. `next` is null on the last one |
| `GET /notifications?unread=true` | Only unread ones |

| `kind` | About | `ref_id` |
|---|---|---|
| `order` | Filled, refused, rejected, cancelled, expired | the order |
| `trading` | Trading stopped or allowed again, limits changed, a strategy paused | none |
| `alert` | An alert fired | that firing |
| `forecast` | What a forecast rests on has changed | the forecast |
| `system` | A webhook was switched off (`webhook.stopped.v1`, admins only) | the webhook |

- `severity` is `info`, `warning` or `critical`. Only a stop of all trading is always `critical`: keep that one on the screen until it is closed.
- Show a mark for `is_sample`. Show `title` and `body` as plain text, never as HTML: a body may quote a headline.
- `sonner`, which the web app has already, does for toasts. Toast what comes over the stream, not what the first page holds.
- A desktop notice while the app is open needs nothing from the server: ask for the browser's permission on a click, then
  `new Notification(title, {body, tag: id})`. Push while the app is closed is not built yet.

## Webhooks (admins)

For a settings screen. Changes need a login under 5 minutes old, as in the other settings. Add, Test and Send again answer 429 after 5 in a minute, together.

| Screen | Call |
|---|---|
| List, and the events to choose from | `GET /webhooks`. With `available` false, say that the server has no key to keep secrets with |
| Add | `POST /webhooks` `{"url":"https://example.com/hook","events":["order.filled.v1","alert.raised.v1"],"name":"Desk"}`. Show `signing_key` once, with a copy button |
| Switch, rename, choose events | `PATCH /webhooks/{id}` `{"enabled":false}` |
| New key | `POST /webhooks/{id}/key` `{"end_old_now":false}`. The old one works for another day. Send `true` when it got out |
| Test | `POST /webhooks/{id}/test`, then look for `delivery_id` in the log |
| Log | `GET /webhooks/{id}/deliveries` |
| Send again | `POST /webhooks/{id}/deliveries/{delivery_id}/again` |
| Remove | `DELETE /webhooks/{id}` |

`failing_since` means that messages don't arrive now. `stopped` says why the app itself switched a webhook off.

What a receiver gets:

```http
POST /hook HTTP/1.1
webhook-id: 0b54c1e2-5f0a-4a52-9f30-3f6a1a1c2d3e
webhook-timestamp: 1798106400
webhook-signature: v1,<base64>

{"id":"0b54c1e2-5f0a-4a52-9f30-3f6a1a1c2d3e","type":"order.filled.v1","timestamp":"2026-12-24T10:00:00+00:00",
 "account_id":"paper","sequence":42,"is_sample":true,
 "data":{"order_id":"…","fill_id":"…","instrument_id":"NSE:RELIANCE","side":"BUY","quantity":10,"price":"1500.0000",
         "charges":"16.5000","filled_quantity":10}}
```

Receivers check the signature with a library from https://www.standardwebhooks.com, answer 2xx within 5 seconds, and ignore an id they had.

`order.modified.v1` is among the events to choose from: the quantity or price of a waiting order was changed. It makes no line in the feed.
Switching a webhook off also drops what was being queued for it at that moment; the log shows it as `failed`, "The webhook was switched off."

## What exists and what does not

| Channel | State |
|---|---|
| Feed in the app, one for each person | Works |
| Live stream while the app is open | Works |
| Signed webhooks to other systems | Work. An admin adds them; the server needs `ALERT_TARGETS_SECRET` |
| E-mail, Telegram and one webhook for alerts | Work, for alerts only and not for orders: `GET /alert-targets` and the calls beside it |
| Push to the browser while the app is closed | Not built. Show no switch for it |
| Webhooks that other systems send to this app | Not built. Show no address to paste elsewhere |
| A person's own choice of what they are told, and quiet hours | Not built for this feed |
