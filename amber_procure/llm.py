"""One place that talks to Claude: structured output, usage and cost tracking."""

from __future__ import annotations

import os
import time
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from .schemas import RunInfo

MODEL = os.environ.get("AMBER_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("AMBER_EFFORT", "high")

# USD per million tokens (input, output). Used only for the cost estimate in RunInfo.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLM:
    """Wraps the Anthropic client and records usage for one agent run."""

    def __init__(self, agent: str, model: str | None = None, effort: str | None = None):
        self.model = model or MODEL
        self.effort = effort or EFFORT
        self.client = anthropic.Anthropic()
        self.run = RunInfo(agent=agent, model=self.model)
        self._t0 = time.monotonic()

    def structured(self, system: str, user: str, output: type[T], max_tokens: int = 32000) -> T:
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=output,
                output_config={"effort": self.effort},
                # If a safety classifier declines, retry on a fallback model in the same call.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                msg = stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.CredentialsError, TypeError) as e:
            if isinstance(e, TypeError) and "authentication" not in str(e):
                raise
            raise LLMError(
                "No valid Anthropic credentials. Set ANTHROPIC_API_KEY (or run `ant auth login`)."
            ) from e
        except anthropic.RateLimitError as e:
            raise LLMError("Rate limited by the Anthropic API after retries; try again shortly.") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Anthropic API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API (network).") from e

        self.run.llm_calls += 1
        self.run.input_tokens += msg.usage.input_tokens or 0
        self.run.output_tokens += msg.usage.output_tokens or 0
        pin, pout = PRICES.get(self.model, PRICES["claude-opus-5-5"])
        self.run.est_cost_usd = round(
            self.run.input_tokens / 1e6 * pin + self.run.output_tokens / 1e6 * pout, 4
        )

        if msg.stop_reason == "refusal":
            raise LLMError("The model declined this request.")
        if msg.stop_reason == "max_tokens":
            raise LLMError("Model output was cut off (max_tokens). Split the document and retry.")
        parsed = msg.parsed_output
        if parsed is None:
            raise LLMError("Model did not return output matching the schema.")
        return parsed

    def finish(self) -> RunInfo:
        self.run.seconds = round(time.monotonic() - self._t0, 1)
        return self.run
