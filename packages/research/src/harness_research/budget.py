"""Stops a run that would spend more tokens, money or steps than it is allowed."""

from __future__ import annotations

from typing import Protocol

from harness_research.types import Limits, Usage


class LimitReached(Exception):
    """The next step would pass a limit, so it was not taken."""


class Purse(Protocol):
    """The app's own count of what is spent on models, across runs and people."""

    async def reserve(self, input_tokens: int, output_tokens: int) -> str:
        """Set the likely cost aside. Raises :class:`LimitReached` when a cap would be passed."""
        ...

    async def settle(
        self,
        ticket: str,
        input_tokens: int | None,
        output_tokens: int | None,
        *,
        failed: bool = False,
    ) -> None:
        """Put the real count in its place. An unknown count keeps the estimate."""
        ...


class Budget:
    """Counts one run's use, shared by the researchers that run at the same time.

    A model call is charged its largest likely size before it starts and corrected after. So
    calls made side by side can't pass a limit together, and a call cut off by a crash stays
    counted.
    """

    def __init__(self, limits: Limits, usage: Usage) -> None:
        self.limits = limits
        self.usage = usage

    def tool_call(self) -> None:
        self._step()
        self.usage.tool_calls += 1

    def before_model(self, prompt_chars: int) -> tuple[int, int]:
        """Charge the estimate and return it, for :meth:`after_model`."""
        # Three characters a token over-counts English, which is the safe way round.
        estimate = (prompt_chars // 3 + 1, self.limits.max_output_tokens)
        used = self.usage.input_tokens + self.usage.output_tokens
        if used + sum(estimate) > self.limits.max_tokens:
            raise LimitReached(f"the limit of {self.limits.max_tokens} tokens")
        if self.usage.cost_usd + self._cost(*estimate) > self.limits.max_cost_usd:
            raise LimitReached(f"the cost limit of ${self.limits.max_cost_usd:g}")
        self._step()
        self.usage.model_calls += 1
        self._add(*estimate)
        return estimate

    def after_model(
        self, estimate: tuple[int, int], input_tokens: int | None, output_tokens: int | None
    ) -> None:
        """Swap the estimate for the real count. An unknown count keeps the estimate."""
        self._add(
            0 if input_tokens is None else input_tokens - estimate[0],
            0 if output_tokens is None else output_tokens - estimate[1],
        )

    def refund(self, estimate: tuple[int, int]) -> None:
        """The call was never made."""
        self._add(-estimate[0], -estimate[1])
        self.usage.model_calls -= 1

    def _step(self) -> None:
        if self.usage.model_calls + self.usage.tool_calls >= self.limits.max_steps:
            raise LimitReached(f"the limit of {self.limits.max_steps} steps")

    def _cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.limits.input_usd_per_million
            + output_tokens * self.limits.output_usd_per_million
        ) / 1_000_000

    def _add(self, input_tokens: int, output_tokens: int) -> None:
        self.usage.input_tokens += input_tokens
        self.usage.output_tokens += output_tokens
        self.usage.cost_usd = round(
            self.usage.cost_usd + self._cost(input_tokens, output_tokens), 8
        )
