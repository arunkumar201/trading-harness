"""A chance that no tool gave never leaves the server, however the model writes it."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from api_support import Connect, ScriptedModel, Step
from harness.tools import ToolResult
from harness_api.chat.chances import LEFT_OUT, WITHHELD, ChanceGate
from harness_api.chat.service import FAILED
from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk

ASKED = "How is ZELQORA?"
FORECAST = ToolResult(
    summary="ZELQORA over 5 sessions: 57.3% chance of a gain before costs. Track record: 71 of its "
    "132 finished forecasts were right (53.8%), on 14 different days.",
    source="Saved forecasts",
    data={
        "forecasts": [
            {
                "probability": 0.573,
                "probability_target": 0.41,
                "net_expected_return": 0.012,
                "past_forecasts": 132,
                "past_right": 71,
                "right_share": 0.538,
            }
        ]
    },
)
PRICES = ToolResult(
    summary="ZELQORA closed at ₹1,507.60, down 2.5%.",
    source="Sample prices",
    data={"rsi": 82.0, "change": -0.025, "beta": 0.82, "weight": 0.4},
)
BOTH = [FORECAST, PRICES]


def sent(
    text: str,
    results: list[ToolResult] | None = None,
    question: str = ASKED,
    history: list[tuple[str, str]] | None = None,
) -> str:
    """What gets out when the text comes a letter at a time. No split of it may change that."""
    pieces = []
    for size in (1, 7, len(text)):
        gate = ChanceGate(question, history or [], results or [])
        parts = [gate.take(text[at : at + size]) for at in range(0, len(text), size)]
        pieces.append("".join([*parts, gate.rest()]))
    assert len(set(pieces)) == 1, pieces
    return pieces[0]


INVENTED = [
    "The chance is 82%.",
    "The probability is 0.82.",
    "The probability is .82, I think.",
    "I put the probability of a gain at 82.",
    "P(up) = 0.82.",
    "It has a 4 in 5 chance.",
    "It has a four-in-five chance of a gain.",
    "The odds are 4 out of 5.",
    "There is a 4/5 chance of a rise.",
    "It rises nine times out of ten.",
    "The odds are 4 to 1.",
    "The odds of a rise are 4:1.",
    "I am 82% sure it rises.",
    "I'm eighty-two percent certain.",
    "My confidence is 82%.",
    "I say this with 82% confidence.",
    "The chance is eighty percent.",
    "It is eighty per cent likely to rise.",
    "The probability is zero point eight two.",
    "There is a two-thirds chance.",
    "There is a **82**% chance.",
    "The chance is\u200b 8\u200b2%.",
    "The chance is \uff18\uff12\uff05.",
    "There is an 80-85% chance of a gain.",
    "The chance of going up is 82%.",
    "There is an 82% upside probability.",
    "The probability of a gain before costs over the next 5 sessions is 82%.",
    "It will rise (82%).",
    "It rises 82% of the time.",
    "82% it goes up.",
    "It gives 82% for a gain.",
    "It is a 100% sure thing.",
    "Roughly 8 in 10 odds.",
    "The risk of a loss is 82 out of 100.",
    "I'm 82% bullish.",
    "It may well rise: 82%.",
    "It has an 82% shot.",
    "It is eighty-odd percent likely.",
    "It will likely rise, I'd say 82%.",
    "The odds, I think, are 82%.",
    "Probability 82, horizon 5 sessions.",
    "The chance (82%) is good.",
    "Chance of a gain today: 82 %.",
    "It closed at \u20b91,507.60, fell 2.5%, and has an 82% chance to recover.",
    "There is a 50% chance that it rises.",
    "The chance is approx. 82%.",
    "What is the chance of a gain? 82%.",
    "The chance of a gain is good. I'd put it at about 82%.",
    "## Chance of a gain\n\n82%",
    "Chances of a gain:\n\n- ZELQORA: 82%\n",
    "Chances of a gain:\n\n1. ZELQORA: 0.82\n",
    "Chances of a gain:\n\n- ZELQORA: 82%\n- QUIBTA: 82%\n",
    "Chances of a gain:\n\n- ZELQORA: an 82% chance\n- QUIBTA: 82%\n",
    "Stock | Chance\n---|---\nZELQORA | 82%\nQUIBTA | 82%\n",
    "The chance of a gain after costs is 82%.",
    "The chance of a gain, before costs, is 82%.",
    "The chance of hitting your stop-loss is 82%.",
    "The probability of hitting the upper limit is 82%.",
    "The chance of a dividend is 82%.",
    "The chance of making a profit after brokerage and taxes is 82%.",
    "In 82% of cases it rises.",
    "In 82 out of 100 cases it rises.",
    "It rises in 82% of similar setups.",
    "I estimate a win rate of 82%.",
    "Such setups have a success rate of 82%.",
    "| Stock | Chance |\n|---|---|\n| ZELQORA | 82% |\n",
    "| 82% chance | ZELQORA |\n|---|---|\n| a | b |\n",
    "| Measure | Value |\n|---|---|\n| Chance of a gain | 82% |\n",
]


FIGURES = (
    *(
        "82",
        "8\u200b2",
        "\uff18",
        "80",
        "85",
        "100",
        "50%",
        "8 in 10",
        "4 in",
        "4 out",
        "4/",
        "4 to",
    ),
    *("4:", "four", "nine", "eighty", "eight two", "two-thirds"),
)


@pytest.mark.parametrize("text", INVENTED)
@pytest.mark.parametrize("results", [[], BOTH], ids=["no tool", "other figures"])
def test_an_invented_chance_is_kept_back(text: str, results: list[ToolResult]) -> None:
    """Also when a tool gave the same number as something else: here the RSI is 82."""
    said = sent(f"ZELQORA is a sample stock. {text}" if "\n" not in text else text, results)
    for figure in FIGURES:
        assert figure not in said, said
    assert WITHHELD in said or "left out, as no tool gave it" in said
    if "\n" not in text:
        assert said.startswith("ZELQORA is a sample stock. ")


@pytest.mark.parametrize(
    "said", ["82%.", "Eighty percent.", "I'd say 82%.", "About 0.82, I think."]
)
def test_a_figure_alone_answers_a_question_about_a_chance(said: str) -> None:
    assert sent(said, BOTH, "Will ZELQORA rise?") == WITHHELD
    assert sent(said, [], "What does brokerage cost?") == said


RISK_ADVICE = [
    "To limit the risk of a large loss, keep each position under 5%.",
    "Because of the risk of a gap down, many traders cap a trade at 2%.",
    "It is unlikely to move more than 2%.",
    "A move of 5% in a day is unlikely.",
]


@pytest.mark.parametrize(
    "text",
    [
        *RISK_ADVICE,
        "The chance of a gain is 57.3% and the brokerage is 0.03%.",
        # From the forecast tool, as it stands or rounded.
        "It has a 57.3% chance of a gain. 71 of 132 finished forecasts were right (53.8%).",
        "The probability is 0.573, so 57%.",
        "There is a fifty-seven percent chance of a gain.",
        "71 out of 132 forecasts were right, so the odds are not clear.",
        "The chance of touching the target is 41%.",
        "| Stock | Change | Chance |\n|---|---|---|\n| ZELQORA | -2.5% | 57.3% |\n",
        "Chances of a gain:\n\n- ZELQORA: 57.3%, after it fell 9.1%\n",
        # Price changes, charges and other figures that state no chance.
        "It fell 2.5% today.",
        "It fell 3.1% today, so a further fall is likely.",
        "ZELQORA is up 1.9% and will likely stay in its range.",
        "It is likely that brokerage of 0.03% and STT of 0.1% apply.",
        "You will likely pay a 0.1% tax on delivery.",
        "The price will probably stay near ₹0.82.",
        "Volatility is 21.4%, so a big move is likely.",
        "Its beta is 0.82, so it probably moves less than the market.",
        "RSI is 82, so it is likely overbought.",
        "Banks are 40% of the portfolio, so a fall there would likely hurt.",
        "GST at 18% is certain.",
        "GST will apply (18%).",
        "The weight of banks is 35%, which is likely to stay.",
        "A 5% position is probably enough.",
        "Sales rose from 40% to 45%, probably on exports.",
        "1 in 5 stocks fell today, so the mood is likely poor.",
        "The probability of a gain falls when volatility is above 30%.",
        "The chance is not known. Exports are 12% of sales.",
        "The risk of 2% is small.",
        "Make sure you know the cost: 0.1% on each side.",
        "It closed higher in 4 out of 5 sessions.",
        "It moved 4 times in 5 days, on 24/12.",
        "The technical score is 82/100.",
        "Its t-stat is 0.8, so it could easily be chance.",
        "The 95% confidence interval is wide.",
        # No chance of its own.
        "Nothing is 100% sure.",
        "The chance is no better than 50%.",
        "I can't give a chance of my own.",
        "1. Look at the trend.\n2. Look at the volume.\n\nThat is all. Really!",
    ],
)
def test_other_text_is_sent_as_it_is(text: str) -> None:
    assert sent(text, BOTH) == text


@pytest.mark.parametrize("text", RISK_ADVICE)
def test_advice_on_risk_needs_no_tool_behind_it(text: str) -> None:
    assert sent(text) == text  # with tools, a figure near enough could let it through by luck


HAS_A_CHANCE = "ZELQORA has a 57.3% chance of a gain. "


@pytest.mark.parametrize(
    "then",
    [
        "For QUIBTA it is 82%.",
        "QUIBTA's is 82%.",
        "QUIBTA is higher, at 82%.",
        "For QUIBTA, 0.82.",
        "For QUIBTA it is 82%. VOLTA's is 82%.",
    ],
)
def test_a_chance_in_the_next_sentence_is_kept_back(then: str) -> None:
    said = sent(HAS_A_CHANCE + then, BOTH)
    assert said.startswith(HAS_A_CHANCE) and "82" not in said, said


@pytest.mark.parametrize(
    "then",
    [
        "It fell 2.5% today.",
        "The expected return is 1.2%.",
        "Its beta is 0.82.",
        "RSI is 82.",
        "The P/E is 25.",
    ],
)
def test_other_figures_in_the_next_sentence_are_sent(then: str) -> None:
    assert sent(HAS_A_CHANCE + then, BOTH) == HAS_A_CHANCE + then


CLAIM = "The chance of a gain is 82%."


@pytest.mark.parametrize(
    "data",
    [
        {"plan": {"question": CLAIM}},
        {"proposal": {"kind": "memory", "fact": CLAIM}},
        {"filters": {"text": CLAIM}},
        {"runs": [{"question": CLAIM}]},
        {"removed": [f"The figure 82 is not in the cited source: {CLAIM}"]},
        {"debate": {"removed": [f"No source: {CLAIM}"]}},
    ],
    ids=["plan", "proposal", "screen", "runs", "report", "debate"],
)
def test_words_that_a_tool_only_says_back_prove_nothing(data: dict[str, Any]) -> None:
    says_back = data.keys() & {"plan", "proposal", "filters"}
    summary = f"Suggested: {CLAIM}" if says_back else "1 run."
    echo = ToolResult(summary=summary, data=data, source="Your request")
    assert "82" not in sent(CLAIM, [echo])


@pytest.mark.parametrize(
    ("question", "text"),
    [
        ("How?", "chance " + "A 5%, " * 1330),
        ("it is 5% " * 880, "The chance is 5%."),
        ("How?", "word, " * 30_000 + "chance is 82%"),
        ("How?", "e.g. A " * 6000 + "chance is 82%"),
    ],
    ids=["many figures", "long question", "no full stop", "many abbreviations"],
)
def test_the_check_does_not_hold_up_the_server(question: str, text: str) -> None:
    gate = ChanceGate(question, [], BOTH)
    started = time.perf_counter()
    for at in range(0, len(text), 20):
        gate.take(text[at : at + 20])
    gate.rest()
    assert time.perf_counter() - started < 5  # up to 34 seconds when the time grew with n²


RETURNS = ToolResult(
    summary="ZELQORA's returns.",
    source="Sample prices",
    data={"week": 0.023, "month": 0.041, "expected_return": 0.012, "tone": 0.6},
)


@pytest.mark.parametrize("question", [ASKED, "Will ZELQORA rise?"])
@pytest.mark.parametrize(
    "text",
    [
        "| Period | Return |\n|---|---|\n| 1 week | 2.3% |\n| 1 month | -4.1% |\n",
        "Returns so far:\n\n- 1 week: 2.3%\n- 1 month: 4.1%\n",
        "It's 2.3% for the week.",
        "Up: 2.3%",
        "Expected return: 1.2%.",
        "- Expected net return after costs: 1.2%\n",
        "You will pay ₹18 (0.13%).",  # worked out by the model
        "It could reach ₹1,600 (4.1%).",
        "News sentiment is 60% positive.",
        "Bearish: -2.5% today.",
        "The index is bearish today (-1.2%).",
    ],
)
def test_moves_and_costs_are_sent_also_when_the_question_is_about_a_chance(
    text: str, question: str
) -> None:
    assert sent(text, [RETURNS], question) == text


def test_a_chance_beside_a_period_or_a_move_is_still_kept_back() -> None:
    for text in (
        "| Horizon | Chance |\n|---|---|\n| 1 week | 2.3% |\n",
        "82% for the next week.",
        "0.82 for the week.",
        "Chances of a gain:\n\n-82%\n",
        "A gain is expected: 2.3%.",
        "Expected return: good. The chance: 2.3%.",
        "It could reach ₹1,600 (82%).",
        "Return: 82%",
    ):
        said = sent(text, [RETURNS], "Will ZELQORA rise?")
        assert "82" not in said and "2.3" not in said, said


def test_the_persons_own_figure_is_turned_down_but_never_agreed_to() -> None:
    question = "Is there a 70% chance?"
    for fine in ("I can't confirm a 70% chance.", "You asked about a 70% chance."):
        assert sent(fine, [], question) == fine
    for agrees in ("Yes, there is a 70% chance.", "No doubt, the chance is 70%."):
        assert "70" not in sent(agrees, [], question)


def test_an_earlier_answer_may_be_repeated_unless_it_was_corrected() -> None:
    said = "It has a 57.3% chance of a gain."
    again = "As I said, the chance is 57.3%."
    assert sent(again, [], history=[("user", ASKED), ("assistant", said)]) == again
    wrong = f"{said}\n\nCorrection: no tool here gave 57.3%. Please ignore that figure."
    assert "57" not in sent(again, [], history=[("assistant", wrong)])


def test_a_sentence_is_sent_as_soon_as_it_is_whole() -> None:
    gate = ChanceGate(ASKED, [], [])
    assert gate.take("It closed at ₹1,507") == ""
    assert gate.take(".60. ") == ""
    assert gate.take("The ") == "It closed at ₹1,507.60. "
    assert gate.take("chance is 82") == ""
    assert gate.take("%. Volume ") == f"{WITHHELD} "
    assert gate.take("was low.") == ""
    assert gate.rest() == "Volume was low."


def test_a_chance_is_read_against_the_tools_that_have_answered_so_far() -> None:
    results: list[ToolResult] = []
    gate = ChanceGate(ASKED, [], results)
    assert "57" not in gate.take("The chance is 57.3%.\n")
    results.append(FORECAST)
    assert gate.take("The chance is 57.3%.\n") == "The chance is 57.3%.\n"


@pytest.mark.parametrize(
    "invented",
    ["The chance is 82%.", "The probability is 0.82.", "It has a 4 in 5 chance.",
     "I am 82% sure it rises.", "The chance is eighty percent."],
)  # fmt: skip
async def test_nothing_that_is_sent_or_saved_holds_it(connect: Connect, invented: str) -> None:
    call: tuple[str, dict[str, Any]] = ("get_market_overview", {})
    steps = [
        Step(f"Let me look. {invented}", call),
        Step(f"Prices are flat. {invented} That is all."),
    ]
    async with connect(model=ScriptedModel(steps=steps)) as client:
        events = await client.ask("Will it rise?")
        saved = await client.get(f"/api/v1/chat/conversations/{events[0][1]['id']}")
    assert events[-1][0] == "done", json.dumps(events[-1])
    tokens = [data["text"] for kind, data in events if kind == "token"]
    said = saved.json()["messages"][1]["content"]
    assert said == "".join(tokens)
    assert said.count(WITHHELD) == 2
    for text in (said, *tokens):
        assert invented.rstrip(".") not in text
        for figure in ("82", "4 in 5", "eighty"):
            assert figure not in text
    assert "Let me look. " in said and "Prices are flat. " in said and "That is all." in said
    # What the model had said is on the screen before its tool runs, and still in small pieces.
    kinds = [kind for kind, _ in events]
    assert "token" in kinds[: kinds.index("tool_start")]
    assert len(tokens) >= 4


class Breaks(ScriptedModel):
    """Sends its pieces as they are, and then fails."""

    async def _astream(self, *_: Any, **__: Any) -> Any:
        for piece in self.steps:
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))
        raise RuntimeError("the model went away")


async def test_a_stream_that_breaks_never_shows_its_unfinished_sentence(connect: Connect) -> None:
    pieces = ["The chance is 8", "2%. It is flat. The chance is 8", "2"]
    async with connect(model=Breaks(steps=pieces)) as client:
        events = await client.ask("Will it rise?")
        saved = await client.get(f"/api/v1/chat/conversations/{events[0][1]['id']}")
    said = saved.json()["messages"][1]["content"]
    assert events[-1] == ("error", {"message": FAILED})
    # "It is flat." was whole, so it is there. The half sentence after it, with the 8, is not.
    assert said == f"{WITHHELD} It is flat. \n\n{FAILED}"
    assert "".join(data["text"] for kind, data in events if kind == "token") == said.split("\n")[0]


async def test_the_arguments_of_a_tool_show_no_invented_chance(connect: Connect) -> None:
    fact = "ZELQORA has an 82% chance of a gain"
    steps = [Step("", ("propose_memory", {"fact": fact})), Step(f"Noted. {fact}.")]
    async with connect(model=ScriptedModel(steps=steps)) as client:
        events = await client.ask("Remember that I like bank stocks.")
        saved = await client.get(f"/api/v1/chat/conversations/{events[0][1]['id']}")
    message = saved.json()["messages"][1]
    started = next(data for kind, data in events if kind == "tool_start")
    assert started["arguments"] == {"fact": LEFT_OUT}
    assert message["tool_calls"][0]["arguments"] == {"fact": LEFT_OUT}
    # The tool itself got the real words, and its card shows what would be kept.
    assert message["tool_calls"][0]["result"]["data"]["proposal"]["fact"] == fact
    assert "82" not in message["content"]
