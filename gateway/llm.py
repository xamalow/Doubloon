"""Gateway entry point to the shared LLM layer (`shared/llm.py`).

Kept so existing imports (`from gateway import llm`) and test patches keep working.
The rules parser and the original sales agent keep their 4000-token budget.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

from shared import llm as _shared
from shared.llm import (  # noqa: F401  re-exported
    LLMError,
    LoopResult,
    Tool,
    ToolRefused,
    pick_model,
    record_usage,
    run_tool_loop,
    set_client_for_tests,
)

T = TypeVar("T", bound=BaseModel)


def structured_call(system: str, user: str, output_model: type[T], effort: str = "medium", **kwargs: Any) -> T:
    """One request, validated against `output_model`. Raises LLMError on failure."""
    kwargs.setdefault("max_tokens", 4000)
    return _shared.structured_call(system, user, output_model, effort=effort, **kwargs)
