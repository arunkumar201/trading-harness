# AccountsNotReady

## What it means

The paper account of an organisation after the first one takes no orders: its books don't match its trades, or it could
not be opened. The other organisations go on. `/readyz` says `degraded`, and `deploy.sh` takes that as a failed release.

## First check

```bash
docker compose logs core | grep account_stopped
docker compose logs api | grep account_not_ready
```

The first names the account, `org-<id>-synthetic` or `org-<id>-bhavcopy`, and the second the organisation. Then compare
its books. This changes nothing:

```bash
docker compose exec core python -m harness_api.core.reconcile --account org-<id>-synthetic
```

## Make it safe

It is safe already: that account is stopped. Don't restart `core` again and again. Take a backup before you change
anything: `scripts/backup.sh`.

## End it

1. If the books differ, do what [BooksDiffer](books-differ.md) says, with that account.
2. If it could not be opened, put right what the log of `core` names.
3. `docker compose restart core`, and run the first check again. `/readyz` must no longer say `degraded`.
