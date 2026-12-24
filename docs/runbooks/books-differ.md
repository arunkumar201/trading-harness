# BooksDiffer

## What it means

When `core` started, it worked out the paper account again from its trades, and stored values differ. `core` stays
stopped, so no order can be placed. Its log has them as `reconciliation_differences`.

## First check

```bash
docker compose exec core python -m harness_api.core.reconcile --account default-synthetic
```

With real prices the account is `default-bhavcopy`. It prints the expected and the stored value of each, and changes nothing.

## Make it safe

It is safe already. Don't restart `core` again and again, and don't allow trading before the values are right. Take a
backup first: `scripts/backup.sh`.

## End it

1. Find out what wrote the wrong value. A change by hand or a restore are the usual causes.
2. Put the wrong row right, or [restore](restore.md) to the minute before it.
3. `docker compose restart core`, and run the first check again. It must print no difference.
4. Allow trading in the app.

## AccountsNotReady

The same for the account of an organisation after the first one, or its account could not be opened. The others go on. The log of
`core` has `account_stopped` with the account, and the log of `api` has `account_not_ready` with the organisation. Run the first check with
that account, `org-<id>-synthetic` or `org-<id>-bhavcopy`. Until it is right, `/readyz` says `degraded`, and `deploy.sh` takes
that as a failed release.
