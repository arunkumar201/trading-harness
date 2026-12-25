# trading-harness

A research and paper-trading app for NSE and BSE: a web workspace, a FastAPI backend with a chat agent, and Python packages for market data, backtests, research, forecasts and alerts. It places no real orders unless the operator turns that on for the brokers people connect, and then only ones a person confirms. See `docs/brokers.md`.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/arunkumar201/trading-harness?quickstart=1)

The button runs the whole app on GitHub's computers, also from a phone: see [Open it in a codespace](docs/codespaces.md). To run it on your own computer, go on here.

You need Git, uv, Node.js and pnpm first. [Working on it](CONTRIBUTING.md#start) has the versions.

```bash
git clone https://github.com/arunkumar201/trading-harness.git
cd trading-harness
scripts/setup.sh   # once
scripts/dev.sh     # then open http://localhost:3100
```

Sign in with `HARNESS_PASSWORD` from `.env`. No keys are needed: the app runs on made-up sample prices and says so.

## The first sign-in

The app only answers the computer it runs on until someone can sign in. Do one of these on the server:

- Open it there, and make the first admin account on the screen that shows.
- Run `uv run python -m harness_api.auth create-admin`. It asks for the password.
- Set `HARNESS_PASSWORD` in `.env`, start the app again and sign in as the owner, without a name.

In Docker the commands differ: see [Running it in Docker](infra/README.md).

## More

- [Working on it](CONTRIBUTING.md): tools, everyday commands, branches and pull requests
- [Running it in Docker](infra/README.md): ports, metrics, real NSE prices and WorldMonitor
- [Rules for coding agents](AGENTS.md): commands, limits and where to read more
- [Architecture](docs/architecture.md): what runs today and where it is going
- [Standards](docs/standards.md) and [API contract](docs/contract.md)
- [Speed of the price and order paths](docs/performance.md), measured
- [Roadmap](docs/roadmap.md)
