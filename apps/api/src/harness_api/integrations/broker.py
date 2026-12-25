"""What the switches of the real brokers share. Each has its own file in ``catalogue/``.

A switch only lets people connect accounts of their own there, demo or real. Whether orders may be
sent is a setting of the server, ``BROKER_ORDERS``, which no screen changes.
"""

from __future__ import annotations

from collections.abc import Mapping

from harness_api.integrations.spec import AnySpec, EnvValue, IntegrationSpec, NoSettings

SWITCH_OF: Mapping[str, str] = {
    "zerodha": "zerodha",
    "groww": "groww",
    "upstox": "upstox",
    "dhan": "dhan",
    "dhan-sandbox": "dhan",
    "alpaca": "alpaca",
    "alpaca-paper": "alpaca",
}
"""The integration that turns each connector on. One that isn't here stays off."""


def broker_spec(id: str, title: str, *, terms: str, accounts: str) -> AnySpec:
    return IntegrationSpec(
        id=id,
        title=title,
        summary=f"People connect their own {title} account with keys of their own.",
        category="execution",
        licence=f"Our own client for {title}'s public API. {terms}",
        adds=(
            f"{accounts}, under Account > Brokers",
            "Holdings and cash of a connected account, on its page and for the owner's assistant",
            "Orders that a person confirms by hand, only as far as the server's settings allow",
        ),
        settings=NoSettings,
        env=(EnvValue("BROKER_TOKENS_SECRET", "Key that seals people's broker keys"),),
        setup="Put 32 or more random characters in .env as BROKER_TOKENS_SECRET and restart this "
        "app. BROKER_ORDERS there says whether orders may be sent.",
    )
