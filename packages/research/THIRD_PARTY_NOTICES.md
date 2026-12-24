# What this package took from other projects

No source code is copied into this package. The role split and the review checklist follow two
projects, rewritten in our own words:

| Project | License | What we took |
|---|---|---|
| [TradingAgents](https://github.com/TauricResearch/TradingAgents), Python version v0.7.1 | Apache-2.0 | Separate analysts (market, news) feeding a challenger that argues against them, and the committee: a bull and a bear who debate, then a risk review |
| [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading), commit 5dc5c03 | MIT | The independent reviewer role (`agent/src/desk/roles/independent_review.yaml`) and charging a model call before it is made (`agent/src/desk/lead_budget.py`) |

Vibe-Trading's desk engine is not used: it brings its own orchestrator, model providers and run
store, and this app uses one of each. WorldMonitor (AGPL-3.0) runs as its own service; none of
its code is here.
