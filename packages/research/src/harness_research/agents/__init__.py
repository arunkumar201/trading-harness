"""The researchers and the reviewer, one file each. To add one, write its file and list it here."""

from harness_research.agents.company import COMPANY
from harness_research.agents.forecast import FORECAST
from harness_research.agents.market import MARKET
from harness_research.agents.news import NEWS
from harness_research.agents.price import PRICE
from harness_research.agents.risk import RISK
from harness_research.agents.strategy import STRATEGY

SPECIALISTS = (PRICE, MARKET, COMPANY, NEWS, RISK, STRATEGY, FORECAST)

__all__ = ["SPECIALISTS"]
