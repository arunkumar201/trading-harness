"""The researchers and the reviewer, one file each. To add one, write its file and list it here."""

from harness_research.agents.company import COMPANY
from harness_research.agents.market import MARKET
from harness_research.agents.news import NEWS
from harness_research.agents.price import PRICE
from harness_research.agents.risk import RISK

SPECIALISTS = (PRICE, MARKET, COMPANY, NEWS, RISK)

__all__ = ["SPECIALISTS"]
