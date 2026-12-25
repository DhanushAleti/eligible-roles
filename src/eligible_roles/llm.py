"""Ask Claude for JSON that fits a schema, through whichever login is available.

`claude-code` uses the Claude Code CLI and its existing login. `api` uses the Anthropic SDK.
Postings are untrusted text, so neither backend is ever given tools.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from .store import Store

READ_MODEL = "claude-haiku-5-5"  # one call per posting; see docs/evaluation.md for its accuracy
CONFIRM_MODEL = "claude-opus-5-6"  # reads again whatever survives the first reading
MATCH_MODEL = "claude-opus-5-6"  # one call per shortlisted posting

# USD per million tokens (input, output), first-party list prices, December 2026.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}


class LLMError(Exception):
    """No usable answer. The caller reports the posting as unread; it never guesses."""


class OverBudget(Exception):
    pass


@dataclass(frozen=True)
class Answer:
    data: dict[str, Any]
    usd: float


class Backend(Protocol):
    def ask(self, model: str, system: str, user: str, schema: dict[str, Any]) -> Answer: ...


class ClaudeCode:
    """The `claude` command. Cost is the CLI's list-price estimate; a subscription is not billed it."""

    def ask(self, model: str, system: str, user: str, schema: dict[str, Any]) -> Answer:
        command = [
            "claude",
            "-p",
            "--model",
            model,
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema),
            "--system-prompt",
            system,
            "--tools",
            "",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ]
        try:
            # An empty folder, so no project instructions or files reach the prompt.
            with tempfile.TemporaryDirectory() as empty:
                done = subprocess.run(
                    command,
                    input=user,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    cwd=empty,
                    check=False,
                )
            result = json.loads(done.stdout)
        except (subprocess.TimeoutExpired, json.JSONDecodeError) as error:
            raise LLMError(type(error).__name__) from error
        data = result.get("structured_output")
        if result.get("is_error") or not isinstance(data, dict):
            raise LLMError(str(result.get("result") or result.get("subtype") or "no output")[:200])
        return Answer(data, float(result.get("total_cost_usd") or 0))


class Api:
    """The Anthropic SDK, using ANTHROPIC_API_KEY or an `ant auth login` profile."""

    def __init__(self) -> None:
        import anthropic

        self._client = anthropic.Anthropic()
        self._error: type[Exception] = anthropic.AnthropicError

    def ask(self, model: str, system: str, user: str, schema: dict[str, Any]) -> Answer:
        try:
            response = self._client.messages.create(
                model=model,
                max_tokens=16_000,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"format": {"type": "json_schema", "schema": schema}},
            )
        except self._error as error:
            raise LLMError(type(error).__name__) from error
        if response.stop_reason != "end_turn":
            raise LLMError(f"stopped: {response.stop_reason}")
        text = next((b.text for b in reversed(response.content) if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise LLMError("invalid JSON") from error
        usage = response.usage
        price_in, price_out = PRICES.get(model, PRICES["claude-opus-5-6"])
        # Cached input is counted at full price, so this can only overstate the cost.
        tokens_in = usage.input_tokens + (usage.cache_read_input_tokens or 0)
        tokens_in += round(1.25 * (usage.cache_creation_input_tokens or 0))
        return Answer(data, (tokens_in * price_in + usage.output_tokens * price_out) / 1e6)


def pick_backend(name: str = "auto") -> Backend:
    if name == "api" or (name == "auto" and os.environ.get("ANTHROPIC_API_KEY")):
        return Api()
    if shutil.which("claude"):
        return ClaudeCode()
    raise LLMError("No Claude login found. Install Claude Code, or set ANTHROPIC_API_KEY.")


class Asker:
    """Caches every answer and stops before a run goes past its budget."""

    def __init__(self, store: Store, backend: Backend, max_usd: float) -> None:
        self._store, self._backend, self._max = store, backend, max_usd
        self._lock = threading.Lock()
        self.spent = 0.0

    @staticmethod
    def key(model: str, system: str, user: str, schema: dict[str, Any]) -> str:
        blob = json.dumps([model, system, user, schema], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def ask(self, model: str, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        key = self.key(model, system, user, schema)
        with self._lock:
            cached = self._store.answer(key)
            if cached is not None:
                return dict(cached)
            if self.spent >= self._max:
                raise OverBudget(f"stopped at ${self.spent:.2f} of ${self._max:.2f}")
        answer = self._backend.ask(model, system, user, schema)
        with self._lock:
            self.spent += answer.usd
            self._store.save_answer(key, answer.data, answer.usd)
        return answer.data


T = TypeVar("T")
R = TypeVar("R")


def in_parallel(
    work: Callable[[T], R], items: Iterable[T], workers: int = 4
) -> Iterator[tuple[T, R | LLMError | OverBudget]]:
    """Yield each item with its result or the reason there is none."""

    def safe(item: T) -> R | LLMError | OverBudget:
        try:
            return work(item)
        except (LLMError, OverBudget) as error:
            return error

    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(safe, item): item for item in items}
        for future in as_completed(futures):
            yield futures[future], future.result()
