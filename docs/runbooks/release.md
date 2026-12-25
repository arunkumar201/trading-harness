# Release and roll back

A commit on `main` is built once. `release.yml` releases and rolls back those images on the runner,
then publishes the same digests to ghcr.io with their SBOM and a signature. It writes `release.env`,
which names both images by digest. Staging and production take that one file, so they run what was
tested.

## Once

1. Choose a Linux amd64 server for production and one for staging, with Docker, Compose 2.24 or
   newer, `curl`, `git`, `openssl` and [cosign](https://docs.sigstore.dev/cosign/system_config/installation/).
2. In GitHub, set the repository variable `RELEASE_ENABLED` to `true`
   (Settings, Secrets and variables, Actions, Variables). Until then nothing is published.
3. On each server, clone the repo and run `scripts/setup.sh --env-only`. On staging, append
   `infra/deploy/staging.env.example` to `.env`.
4. If the images are private, run `docker login ghcr.io` there with a token that has only `read:packages`.
5. Optional services stay on across releases when `.env` names them: `COMPOSE_PROFILES=https,metrics`.

## Release

1. Download `release.env` from the run of the commit you want:
   `gh run download RUN_ID --name release-COMMIT_SHA`
2. On staging, then on production:

   ```bash
   git fetch && git checkout COMMIT_SHA   # the Compose files must match the images
   infra/deploy/deploy.sh release.env
   ```

3. Read the last line. Check the account in the app, then resume paper trading there.

`deploy.sh` does this, in order:

1. Pulls both images and checks their signatures.
2. Refuses while the NSE market is open, or when it can't tell.
3. Migrates the database while the old release still runs.
4. Halts paper trading. It never resumes it: that needs a person who just logged in.
5. Changes the containers, waits until they are healthy and runs `scripts/check.sh`. It also needs
   `/readyz` to say `ok` and every container of ours to run the named digest.
6. If step 5 fails, goes back to the last good release by itself.

Before it starts a release that is too old to read accounts whose finished orders have rows of their own, it stops
`api`, `core` and `worker` and saves each account in one piece again, with the image of a release that knows both.

`--force "reason"` releases while the market is open, or when trading can't be halted. The reason is
written to `infra/deploy/state/releases.log`.

## Roll back

```bash
infra/deploy/rollback.sh                                   # the release before this one
infra/deploy/deploy.sh older-release.env                   # any release with the newest migration
```

`rollback.sh` leaves the database as it is. `deploy.sh` with a file from before the last migration
fails at the migration and changes nothing: use `rollback.sh`.

Run either from the commit of the newer release. The scripts of an older one may not know how to give it the accounts,
and then it doesn't get ready.

A release from before traders could have paper accounts of their own knows only the shared one, so everyone would trade in that. If a
company uses them, have its admin go back to one account first (`own_accounts` in the [contract](../contract.md#whose-paper-account)).

A release from before practice accounts could have dollars refuses an account that has them or ever had them: `core`
doesn't get ready, and trading in it stays stopped. Nothing brings such an account back. A reset doesn't, because its
ledger still names dollars, and migration `0118` can't be undone while there are any. An account with only rupees goes
back as before. An account gets its first dollars when its company has US shares switched on (`us-shares` in the
[contract](../contract.md#practise-with-us-shares)). Switching them off doesn't take that back.

Keep your `release.env` files. GitHub drops the download after 90 days.

## Rules for what you release

- **Migrations are backward compatible.** The release before must work on the new schema. Add first;
  remove a column or a table only in a later release, once nothing reads it.
- **New risky features start switched off.** Give each one a setting that defaults to off, listed in
  `.env.example`, and turn it on in `.env` after the release.

PostgreSQL is the one image that is not released. `deploy.sh` builds it on the server from
`infra/backup` in the checked out code, so the server needs that folder and a way to fetch Alpine packages.

## When it goes wrong

- **"Another deploy is running"** and none is: remove `infra/deploy/state/lock`.
- **Both the release and the way back failed:** check the trading state in the app. Read `docker compose logs`, fix
  the cause, and run `deploy.sh` again with the last good file.
- **"Some paper accounts could not be saved for the older release"**: the lines above it name them and the orders
  whose rows are missing. The older release refuses such an account, so it doesn't get ready. Nothing was changed in
  it. Put the rows back or [restore](restore.md), or release the newer version again.
- **The holiday list has no entry for this year:** every release needs `--force` until it has one.

## Try it on your own computer

`infra/deploy/test.sh` releases, fails a release and rolls back with a throwaway registry and
database. It takes ports 3300, 8300 and 5300.
