# BooksDiffer

## What it means

When `core` started, it worked out the paper account again from its trades, and stored values differ. `core` stays
stopped, so no order can be placed. Its log has them as `reconciliation_differences`.

The worker looks too, after each trading day. It stops nothing: its job `paper_day` fails, which raises
[JobsFailing](jobs-failing.md), and the status page shows the first difference. All of them are in the job's report:

```bash
docker compose exec -T postgres psql -U harness -d harness -c \
  "SELECT id, jsonb_pretty(progress::jsonb) FROM jobs WHERE kind = 'paper_day' AND status = 'failed' ORDER BY id DESC LIMIT 5"
```

If only the worker found it, trading goes on: stop it in the app before you go on. The next daily check clears the status
page. A difference in `fills` means that a fill's price is outside what the stock traded at that day: look at the day's
file first. In a [paper run](../validation/paper-run.md), explain the difference once it is fixed.

## First check

```bash
docker compose exec core python -m harness_api.core.reconcile --account default-synthetic
```

With real prices the account is `default-bhavcopy`. A trader's own starts with `org-`, the
organisation's id and the `id` it has in the table `trader_accounts`; `SELECT id FROM paper_accounts` lists all. It prints the expected and the stored value of each, and changes nothing.

## Make it safe

It is safe already. Don't restart `core` again and again, and don't allow trading before the values are right. Take a
backup first: `scripts/backup.sh`.

## End it

1. Find out what wrote the wrong value. A change by hand or a restore are the usual causes.
2. Put the wrong row right, or [restore](restore.md) to the minute before it.
3. `docker compose restart core`, and run the first check again. It must print no difference.
4. Allow trading in the app.
