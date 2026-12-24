# AccountsNotReady

## What it means

The paper account of an organisation after the first one doesn't match its trades, or could not be opened, so it takes no
orders. The other organisations go on. Until it is right, `/readyz` says `degraded`, and `deploy.sh` takes that as a
failed release.

## First check

```bash
docker compose logs core | grep account_stopped
docker compose logs api | grep account_not_ready
```

The log of `core` names the account, and the log of `api` the organisation. Then look at that account, which is
`org-<id>-synthetic`, or `org-<id>-bhavcopy` with real prices:

```bash
docker compose exec core python -m harness_api.core.reconcile --account org-<id>-synthetic
```

It prints the expected and the stored value of each difference, and changes nothing.

## Make it safe

It is safe already. Don't restart `core` again and again: that stops the accounts of all organisations for a moment. Take
a backup first: `scripts/backup.sh`.

## End it

As for [BooksDiffer](books-differ.md): find out what wrote the wrong value, put the row right or restore it, restart `core`,
and run the check again. It must print no difference.
