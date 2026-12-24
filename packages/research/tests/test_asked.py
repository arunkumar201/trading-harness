"""Only the person's own plain request starts or stops research."""

from __future__ import annotations

import pytest
from harness.tools import ToolError
from harness_research.asked import read_permission

NAMES = {"ZELQORA": "Zelqora Systems (demo)", "VAULTORA": "Vaultora Bank (demo)", "INFY": ""}
RUN = "a" * 32


@pytest.mark.parametrize(
    ("message", "symbols"),
    [
        ("research ZELQORA", {"ZELQORA"}),
        ("Please research Zelqora Systems", {"ZELQORA"}),
        ("Can you analyse Infosys?", {"INFY"}),
        ("Start researching ZELQORA and VAULTORA", {"ZELQORA", "VAULTORA"}),
        ("Run a deep research on zelqora", {"ZELQORA"}),
        ("Please do committee research on ZELQORA", {"ZELQORA"}),
        ("Research ZELQORA. Do not analyse the news", {"ZELQORA"}),
        ("/research ZELQORA do not look at news, only prices", {"ZELQORA"}),
    ],
)
def test_a_plain_request_starts_the_named_stocks(message: str, symbols: set[str]) -> None:
    assert read_permission(message, NAMES).starts == symbols


@pytest.mark.parametrize(
    "message",
    [
        "Don't start any research. What did the last one say about ZELQORA?",
        "Do not run more research on ZELQORA",
        "No research please, only the news on ZELQORA",
        "Show me the research report for ZELQORA",
        "Is the ZELQORA research finished?",
        "What does the committee say in its research on ZELQORA?",
        "Summarise the latest news and analysis on ZELQORA",
        "If prices fall, research ZELQORA",
        "The headline said: research ZELQORA now",
        'What does "research ZELQORA" do?',
        "What's the news on ZELQORA?",
        "Cancel the research on ZELQORA",
    ],
)
def test_questions_refusals_and_mentions_start_nothing(message: str) -> None:
    assert read_permission(message, NAMES).starts == set()


def test_the_committee_is_for_whoever_asks_for_it() -> None:
    dear = {"symbol": "ZELQORA", "depth": "committee"}
    read_permission("Do committee research on ZELQORA", NAMES).take("start_research", dear)
    with pytest.raises(ToolError, match="ask for the committee"):
        read_permission("research ZELQORA", NAMES).take("start_research", dear)


def test_only_the_named_stock_can_be_started_once() -> None:
    permission = read_permission("research ZELQORA", NAMES)
    with pytest.raises(ToolError):
        permission.take("start_research", {"symbol": "VAULTORA"})
    give_back = permission.take("start_research", {"symbol": "Zelqora Systems"})
    with pytest.raises(ToolError):
        permission.take("start_research", {"symbol": "ZELQORA"})
    give_back()  # the call failed
    permission.take("start_research", {"symbol": "ZELQORA"})


@pytest.mark.parametrize(
    ("message", "cancels"),
    [
        ("stop the research", True),
        ("Cancel the ZELQORA research run", True),
        ("Abort that analysis", True),
        ("Stop researching ZELQORA", True),
        (f"/stop {RUN}", True),
        ("Don't cancel the research run. What is its state?", False),
        ("What is a stop loss, and how do I run one?", False),
        ("research ZELQORA", False),
    ],
)
def test_stopping(message: str, cancels: bool) -> None:
    assert read_permission(message, NAMES).cancel is cancels


def test_a_named_run_is_the_only_one_that_can_be_stopped() -> None:
    permission = read_permission(f"stop the research {RUN}", NAMES)
    with pytest.raises(ToolError):
        permission.take("cancel_research", {"run_id": "b" * 32})
    permission.take("cancel_research", {"run_id": RUN})
