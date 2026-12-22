# trading-harness

A research and paper-trading app for NSE and BSE: a web workspace, a FastAPI backend with a chat agent, and Python packages for market data, backtests, research, forecasts and alerts. It places no real orders.

```bash
git clone https://github.com/arunkumar201/trading-harness.git
cd trading-harness
scripts/setup.sh   # once
scripts/dev.sh     # then open http://localhost:3100
```

Sign in with `HARNESS_PASSWORD` from `.env`. No keys are needed: the app runs on made-up sample prices and says so.

- [Working on it](CONTRIBUTING.md): tools, everyday commands, branches and pull requests
- [Running it in Docker](infra/README.md): ports, metrics, real NSE prices and WorldMonitor
- [Standards](docs/standards.md) and [API contract](docs/contract.md)
- [Roadmap](https://github.com/arunkumar201/trading-harness/issues/1)
