# Working on trading-harness

## Start

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), [Node.js 24](https://nodejs.org/en/download) and [pnpm 10](https://pnpm.io/installation). uv gets Python for you. Docker is needed only to run the whole app in containers.

```bash
git clone https://github.com/arunkumar201/trading-harness.git
cd trading-harness
scripts/setup.sh   # once, and again after you pull new packages
scripts/dev.sh     # API and web app, reloads when you save
```

Open http://localhost:3100 and sign in with `HARNESS_PASSWORD`, which `setup.sh` wrote into `.env`. No keys are needed: the app runs on sample prices and says so. Add keys later in `.env`.

The scripts work on macOS and Linux. On Windows, use WSL. A [codespace](docs/codespaces.md) starts the app in Docker by itself: run `scripts/setup.sh` there before you write code.

## Every day

| I want to | Command |
|---|---|
| Run the app while I write code | `scripts/dev.sh` |
| Run everything as in production | `scripts/start.sh`, then `scripts/stop.sh` |
| Fix formatting and check style and types | `scripts/lint.sh --fix` |
| Run the tests | `scripts/test.sh`, or `scripts/test.sh python` or `web` |
| Kill `core` in a replayed day | `scripts/test.sh crash`, or `scripts/test.sh crash --kills 100`. Needs Docker |
| Compare a backtest with paper trading in `core` | `scripts/test.sh parity`. Needs Docker |
| Test the web app in a browser | `scripts/test.sh e2e`, after `scripts/setup.sh` and `pnpm --dir apps/web exec playwright install chromium` |
| Test the database rights and partitions | `uv run --all-packages pytest apps/api -m integration`. It starts its own PostgreSQL in Docker, and is skipped without Docker |
| Run one Python test | `cd packages/harness && uv run --all-packages pytest -k kill_switch` |
| Run web tests while I type | `pnpm --dir apps/web test:watch` |
| Update the web types after an API change | `scripts/generate-api-types.sh` |
| Add a Python package | `uv add --package harness-api httpx` |
| Add a web package | `pnpm --dir apps/web add zod` |

Docker, ports, metrics and WorldMonitor are in [infra/README.md](infra/README.md).

## From issue to merge

1. Pick an issue and claim it, so that nobody does it twice: comment "taking this" and change its label to `status:in-progress`. Then make one branch for it, with a type in front: `git switch -c feat/42-kill-switch`. Types: `feat`, `bug`, `chore`, `docs`, `refactor`, `test`, `perf`. CI refuses other names. Never push to `main`.
2. Read [docs/standards.md](docs/standards.md) for where the code goes, and `docs/contract.md` if you change the API.
3. Write the change and a test that fails without it.
4. Commit. The hook checks the parts you changed: secrets, formatting, types and imports.
5. Open a pull request that says what changed, why, and how you tested it. Add `Closes #42`.

CI repeats the checks, runs all tests, then builds and starts the whole app. Merge when it is green.

## When something fails

| Message | What to do |
|---|---|
| `lockfile needs to be updated` | Run `uv lock`, and commit `uv.lock` |
| A port is already in use | Stop the other program, or for Docker change `WEB_PORT` or `API_PORT` in `.env` |
| `password authentication failed` | `.env` changed after the database was made. Put the old password back, or run `scripts/stop.sh --delete-data` |
| The secret scan stops a value that isn't secret | End that line with `pragma: allowlist secret` in a comment |
