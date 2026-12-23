# Debugging in VS Code

Run `scripts/setup.sh` once, open the repo folder, and accept the recommended extensions. Set a breakpoint, pick an entry in Run and Debug, and press F5.

## The API

Choose **API**. It serves port 8000 with your `.env` and does not reload, so restart it after a change (Ctrl+Shift+F5, or Cmd+Shift+F5 on a Mac). Stop `scripts/dev.sh` first: it uses the same ports.

## One test

Open a test file, choose **Current test file**, and press F5. It also steps into installed packages, and it does not read `.env`, so the test runs as it does in `scripts/test.sh`. It runs every test in the file.

## The web app

Choose **App** to start the API and the web app together, or **Web** if the API already runs. Web starts the dev server on port 3100 and opens Chrome; sign in with `HARNESS_PASSWORD` from `.env`. Breakpoints go in the files under `apps/web/src`.

The dev server keeps running after you stop debugging. To end it, run **Tasks: Terminate Task**.

## A container

### The dev container

Run **Dev Containers: Reopen in Container**. It has Python 3.13, uv, Node.js 24, pnpm 10 and its own Docker, and runs `scripts/setup.sh` for you. **API**, **Current test file** and **Attach to process** work as above. For the web app, run the task **web: dev server** and open http://localhost:3100, which VS Code forwards to your computer; **Web** needs Chrome, which the container doesn't have.

Open a normal clone. A `git worktree` folder does not work: its Git data is outside the folder.

### The API of the Docker app

With the app running (`scripts/start.sh`), stop its API and start one that waits for the debugger. It runs your source, mounted at the same path as on your computer, so breakpoints need no path mapping:

```bash
docker compose stop api
docker compose run --rm -p 127.0.0.1:8000:8000 -p 127.0.0.1:5678:5678 -v "$PWD:$PWD:ro" -e SRC="$PWD" api sh -c '
  pip install --no-cache-dir --target /tmp/dbg debugpy &&
  PYTHONPATH="/tmp/dbg:$(printf "%s:" "$SRC"/apps/api/src "$SRC"/packages/*/src)" \
  exec python -m debugpy --listen 0.0.0.0:5678 --wait-for-client \
    -m uvicorn harness_api.main:app --host 0.0.0.0 --port 8000'
```

When it says it installed debugpy, choose **Attach to process**. When you are done, press Ctrl+C, then `docker compose start api`.

## Another process

Start it so that it waits for the debugger, then choose **Attach to process**. For example:

```bash
uv run --all-packages --with debugpy python -m debugpy --listen 5678 --wait-for-client \
  -m harness_api.worker
```

Press Ctrl+C to end it.
