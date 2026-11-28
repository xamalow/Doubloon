"""LLM layer shared by every agent (CLAUDE.md section 4.7). Owned by W2.

Two entry points:
- `structured_call`: one request whose answer is validated against a Pydantic model.
- `run_tool_loop`: an autonomous agent loop over tools we define. The model decides
  which tool to call; guardrails live inside the tool callables, which raise
  `ToolRefused` when a limit is crossed. The refusal goes back to the model as an
  error result, so the agent adapts but can never cross the limit.

Opus 5.5 rejects forced tool use, so tools are offered with `tool_choice: auto` and
the prompt names the tool to call. Tool inputs are schema-checked by the API
(`strict: true`). Tests replace the client with `set_client_for_tests(fake)`.

Cost controls (W2-18): `pick_model` routes small purchases to the small model when
LLM_ROUTING=on; `max_tokens` is set per actor from the environment; the stable prefix
(tools, then the system prompt with the policy) carries a cache breakpoint and the
growing conversation uses automatic caching; every call logs an `llm_usage` event with
its tokens and an estimated `cost_usd`.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Optional, TypeVar

import anthropic
from pydantic import BaseModel

from shared import config

log = logging.getLogger("llm")

T = TypeVar("T", bound=BaseModel)

# Server-side fallback: a refused request is re-run on a fallback model chosen by refusal category.
_BETAS = ["server-side-fallback-2026-07-01"]
_FALLBACKS = "default"


# Estimated USD per million tokens, from the published list prices. ESTIMATES: check them against the official
# pricing page (https://platform.claude.com/docs/en/about-claude/pricing) before quoting a figure in the deck.
# cache_write is the 5-minute cache write rate. Haiku 5.5 has a second rate card above 100K prompt tokens.
PRICES_USD_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01,
                         "long_prompt_tokens": 100_000, "long_input": 0.50, "long_output": 2.50,
                         "long_cache_write": 0.625, "long_cache_read": 0.05},
}


class LLMError(RuntimeError):
    """The model could not produce a usable answer."""


class ToolRefused(Exception):
    """Raised by a tool when the call crosses a hard limit. The reason goes back to the model."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Tool:
    """A custom tool: JSON schema for the model, Python callable for the work.

    `terminal=True` ends the loop as soon as the tool succeeds (for example `make_offer`
    or `finish`), and its return value becomes `LoopResult.output`.
    """

    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[[dict[str, Any]], Any]
    terminal: bool = False

    def to_api(self) -> dict[str, Any]:
        schema = dict(self.input_schema)
        schema.setdefault("type", "object")
        schema["additionalProperties"] = False  # required by strict mode
        schema.setdefault("required", list(schema.get("properties", {}).keys()))
        return {"name": self.name, "description": self.description, "input_schema": schema, "strict": True}


@dataclass
class LoopResult:
    """How the loop ended: `finished` (a terminal tool succeeded), `end_turn` (the model
    answered in text), `max_turns`, `refusal` or `max_tokens`."""

    stop_reason: str
    output: Any = None
    final_text: str = ""
    turns: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0,
                                                            "cache_read_tokens": 0})
    cost_usd: float = 0.0


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

_test_client: Any = None


def set_client_for_tests(fake: Any) -> None:
    """Replace the Anthropic client (None restores the real one). For tests only."""
    global _test_client
    _test_client = fake


@lru_cache(maxsize=1)
def _real_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(timeout=120.0, max_retries=2)


def _client() -> Any:
    if _test_client is not None:
        return _test_client
    if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
        # The SDK raises a TypeError here, which callers do not catch and turns into a 500.
        raise LLMError("ANTHROPIC_API_KEY is not set")
    return _real_client()


def pick_model(amount_usdc: Optional[float]) -> str:
    """With LLM_ROUTING=on, purchases below 1.00 USDC use the small model."""
    if (config.env("LLM_ROUTING", "off").lower() == "on" and amount_usdc is not None
            and amount_usdc < 1.00):
        return config.env("LLM_MODEL_SMALL", "claude-haiku-5-5")
    return config.LLM_MODEL


def max_tokens_for(actor: Optional[str], default: int) -> int:
    """Output token cap of one call: LLM_MAX_TOKENS_<ACTOR> (for example LLM_MAX_TOKENS_SALES_AGENT), else the
    caller's default. With adaptive thinking the cap covers thinking and answer, so keep it generous."""
    if actor:
        value = config.env(f"LLM_MAX_TOKENS_{actor.upper()}", "")
        if value and value.strip().isdigit() and int(value) > 0:
            return int(value)
    return default


def _price_card(model: str) -> Optional[dict[str, float]]:
    if model in PRICES_USD_PER_MTOK:
        return PRICES_USD_PER_MTOK[model]
    # Platform prefixes or suffixes (for example "anthropic.claude-opus-5-5"): match the known id inside it.
    return next((card for name, card in PRICES_USD_PER_MTOK.items() if name in model), None)


def estimate_cost(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0,
                  cache_write_tokens: int = 0) -> Optional[float]:
    """Estimated cost in USD of one call (None for a model without a price card). `input_tokens` excludes the
    cached ones, as in the API's usage block."""
    card = _price_card(model or "")
    if card is None:
        return None
    prompt = input_tokens + cache_read_tokens + cache_write_tokens
    long_ = "long_prompt_tokens" in card and prompt > card["long_prompt_tokens"]
    rate = (lambda k: card[f"long_{k}"]) if long_ else (lambda k: card[k])
    cost = (input_tokens * rate("input") + output_tokens * rate("output") + cache_read_tokens * rate("cache_read")
            + cache_write_tokens * rate("cache_write")) / 1_000_000
    return round(cost, 6)


def _api_error(e: Exception) -> LLMError:
    if isinstance(e, anthropic.RateLimitError):
        return LLMError("LLM rate limited")
    if isinstance(e, anthropic.APIStatusError):
        return LLMError(f"LLM error {e.status_code}: {e.message}")
    return LLMError(f"LLM unreachable: {e}")


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def record_usage(response: Any, actor: str, session_id: Optional[str]) -> dict[str, Any]:
    """Log token usage and its estimated cost as an `llm_usage` event. Never breaks the caller.

    Returns the counts (`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`) and
    `cost_usd` (None when the model has no price card)."""
    usage = getattr(response, "usage", None)
    counts: dict[str, Any] = {
        "input_tokens": _int(getattr(usage, "input_tokens", 0)),
        "output_tokens": _int(getattr(usage, "output_tokens", 0)),
        "cache_read_tokens": _int(getattr(usage, "cache_read_input_tokens", 0)),
        "cache_write_tokens": _int(getattr(usage, "cache_creation_input_tokens", 0)),
    }
    model = getattr(response, "model", None) or config.LLM_MODEL
    model = model if isinstance(model, str) else config.LLM_MODEL
    counts["cost_usd"] = estimate_cost(model, counts["input_tokens"], counts["output_tokens"],
                                       counts["cache_read_tokens"], counts["cache_write_tokens"])
    try:
        from shared.events import log_event

        cost = f", about {counts['cost_usd']:.4f} USD" if counts["cost_usd"] is not None else ""
        log_event(session_id, "system", "llm_usage",
                  f"{actor} used {counts['input_tokens'] + counts['output_tokens']} tokens on {model}{cost}",
                  {"actor": actor, "model": model, "session_id": session_id, **counts, "cost_estimated": True})
    except Exception as e:  # usage logging is best effort
        log.warning("llm_usage event not recorded: %s", e)
    return counts


# ---------------------------------------------------------------------------
# Structured call
# ---------------------------------------------------------------------------


def structured_call(system: str, user: str, output_model: type[T], *, effort: str = "medium",
                    model: Optional[str] = None, max_tokens: int = 2000,
                    actor: Optional[str] = None, session_id: Optional[str] = None) -> T:
    """One request, validated against `output_model`. Raises LLMError on failure."""
    client = _client()
    try:
        response = client.beta.messages.parse(
            model=model or config.LLM_MODEL,
            max_tokens=max_tokens_for(actor, max_tokens),
            # The system prompt is the stable part: cache it (silently skipped when shorter than the minimum).
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_format=output_model,
            output_config={"effort": effort},
            betas=_BETAS,
            fallbacks=_FALLBACKS,
        )
    except (anthropic.APIConnectionError, anthropic.APIStatusError) as e:
        raise _api_error(e) from e

    if actor:
        record_usage(response, actor, session_id)
    if response.stop_reason == "refusal":
        raise LLMError("LLM refused the request")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise LLMError(f"LLM returned no valid structured output (stop_reason={response.stop_reason})")
    return response.parsed_output


# ---------------------------------------------------------------------------
# Tool loop
# ---------------------------------------------------------------------------


def _text_of(content: list[Any]) -> str:
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text" and getattr(b, "text", "")).strip()


def _result_content(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str)


def _step(on_step: Optional[Callable[[dict], None]], step: dict[str, Any]) -> None:
    if on_step is None:
        return
    try:
        on_step(step)
    except Exception as e:  # a logging callback must not stop the agent
        log.warning("on_step callback failed: %s", e)


def run_tool_loop(system: str, user: str, tools: list[Tool], *, model: Optional[str] = None,
                  effort: str = "medium", max_turns: int = 12, max_tokens: Optional[int] = None,
                  on_step: Optional[Callable[[dict], None]] = None,
                  actor: str = "agent", session_id: Optional[str] = None) -> LoopResult:
    """Run the model with `tools` until a terminal tool succeeds, it answers in text, or limits hit.

    `on_step` receives one dict per model turn (`kind: "model_turn"`, `text`, `tools`) and one per
    tool call (`kind: "tool_call"`, `tool`, `input`, `ok`, `result` or `refused`). Agents turn these
    into jury-readable `agent_thought` events.
    """
    client = _client()
    by_name = {t.name: t for t in tools}
    api_tools = [t.to_api() for t in tools]
    max_tokens = max_tokens_for(actor, max_tokens or 8000)
    # Stable prefix first: tools render before system, so the breakpoint on the system block caches tools, system
    # prompt and policy together, across turns and runs. The request-level `cache_control` adds automatic caching
    # of the growing conversation, so each turn reads the previous turns from the cache.
    system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
    result = LoopResult(stop_reason="max_turns")

    for turn in range(1, max_turns + 1):
        result.turns = turn
        try:
            response = client.beta.messages.create(
                model=model or config.LLM_MODEL,
                max_tokens=max_tokens,
                system=system_blocks,
                tools=api_tools,
                tool_choice={"type": "auto"},
                messages=messages,
                cache_control={"type": "ephemeral"},
                output_config={"effort": effort},
                betas=_BETAS,
                fallbacks=_FALLBACKS,
            )
        except (anthropic.APIConnectionError, anthropic.APIStatusError) as e:
            raise _api_error(e) from e

        counts = record_usage(response, actor, session_id)
        for k in result.usage:
            result.usage[k] += counts.get(k, 0)
        result.cost_usd = round(result.cost_usd + (counts.get("cost_usd") or 0.0), 6)

        if response.stop_reason == "refusal":
            result.stop_reason = "refusal"
            return result

        # Append the whole content (thinking and tool_use blocks included): the history stays append-only.
        messages.append({"role": "assistant", "content": response.content})
        text = _text_of(response.content)
        tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
        _step(on_step, {"kind": "model_turn", "turn": turn, "text": text, "tools": [b.name for b in tool_uses]})

        if not tool_uses:
            result.final_text = text
            result.stop_reason = "max_tokens" if response.stop_reason == "max_tokens" else "end_turn"
            return result

        results: list[dict[str, Any]] = []
        finished: Optional[Any] = None
        for block in tool_uses:
            tool = by_name.get(block.name)
            args = block.input if isinstance(block.input, dict) else {}
            call = {"tool": block.name, "input": args, "ok": False}
            if tool is None:
                content, is_error = f"Unknown tool {block.name}", True
            else:
                try:
                    value = tool.fn(args)
                    content, is_error = _result_content(value), False
                    call.update(ok=True, result=value)
                    if tool.terminal and finished is None:
                        finished = value
                except ToolRefused as e:
                    content, is_error = f"Refused: {e.reason}", True
                    call["refused"] = e.reason
                except Exception as e:  # a broken tool is reported to the model, not raised
                    log.exception("tool %s failed", block.name)
                    content, is_error = f"Tool error: {e}", True
                    call["error"] = str(e)
            result.tool_calls.append(call)
            _step(on_step, {"kind": "tool_call", "turn": turn, **call})
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": content,
                            "is_error": is_error})

        # All results of one turn go back in a single user message.
        messages.append({"role": "user", "content": results})
        if finished is not None:
            result.stop_reason = "finished"
            result.output = finished
            result.final_text = text
            return result

    return result
