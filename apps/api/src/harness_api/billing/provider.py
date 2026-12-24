"""Who takes the money for a plan. Here nobody does.

A real provider is another class of this shape in a module of its own. It never gets a card number
from this app: the customer pays on the provider's own page.
"""

from __future__ import annotations

from typing import Protocol

from harness_api.billing.plans import Plan


class BillingProvider(Protocol):
    name: str
    sample: bool  # true: nothing is charged, and the screen says so

    async def change_plan(self, organisation_id: str, plan: Plan) -> bool:
        """The organisation asked for ``plan``. True when it counts from now on.

        False when the provider still has to confirm it, such as after a payment. The code that
        hears from the provider then calls ``Billing.put_in_force``, acting as that organisation.
        """
        ...


class SampleBilling:
    """Agrees to every change at once and charges nothing."""

    name = "Sample billing"
    sample = True

    async def change_plan(self, organisation_id: str, plan: Plan) -> bool:
        return True
