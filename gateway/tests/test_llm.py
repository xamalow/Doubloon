"""shared/llm.py: structured_call, run_tool_loop, ToolRefused, pick_model, record_usage (W2-02).

The Anthropic client is replaced by a scripted fake: no network, no API key.
"""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from shared import db, llm
from shared.llm import LLMError, Tool, ToolRefused, run_tool_loop, set_client_for_tests, structured_call


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_use(name, args, id_="tu_1"):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


def response(*blocks, stop_reason="tool_use", parsed=None):
    usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=80)
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason, usage=usage, model="claude-opus-5-5",
                           parsed_output=parsed)


class FakeClient:
    """Returns scripted responses in order and records every request."""

    def __init__(self, *responses):
        self.queue = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._next, parse=self._next))

    def _next(self, **kwargs):
        # Copy the message list: the loop keeps appending to the same list object.
        self.requests.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        return self.queue.pop(0)


@pytest.fixture(autouse=True)
def reset_client():
    yield
    set_client_for_tests(None)


def tools(log):
    def lookup(args):
        log.append(("lookup", args))
        return {"items": [{"content_id": "velstrand_rpt#s2", "granularity": "table"}]}

    def make_offer(args):
        if args["price_usdc"] > 0.75:
            raise ToolRefused("price 0.90 is above the ceiling 0.75")
        return {"offer_id": "off_1", "price_usdc": args["price_usdc"]}

    return [
        Tool("lookup_catalog", "Search the catalog.",
             {"type": "object", "properties": {"query": {"type": "string"}}}, lookup),
        Tool("make_offer", "Propose an offer.",
             {"type": "object", "properties": {"price_usdc": {"type": "number"}}}, make_offer, terminal=True),
    ]


def test_loop_runs_tools_until_a_terminal_tool_succeeds():
    calls, steps = [], []
    fake = FakeClient(
        response(text("Looking up the catalog."), tool_use("lookup_catalog", {"query": "battery"}, "tu_1")),
        response(tool_use("make_offer", {"price_usdc": 0.5}, "tu_2")),
    )
    set_client_for_tests(fake)
    result = run_tool_loop("You sell data.", "Need a table.", tools(calls), on_step=steps.append)

    assert result.stop_reason == "finished"
    assert result.output == {"offer_id": "off_1", "price_usdc": 0.5}
    assert result.turns == 2
    assert calls == [("lookup", {"query": "battery"})]
    assert [c["tool"] for c in result.tool_calls] == ["lookup_catalog", "make_offer"]
    assert [s["kind"] for s in steps] == ["model_turn", "tool_call", "model_turn", "tool_call"]
    # The second request carries the assistant turn and the tool result of the first.
    second = fake.requests[1]["messages"]
    assert second[1]["role"] == "assistant"
    assert second[2]["content"][0]["tool_use_id"] == "tu_1"
    assert second[2]["content"][0]["is_error"] is False


def test_refused_tool_goes_back_to_the_model_which_adapts():
    fake = FakeClient(
        response(tool_use("make_offer", {"price_usdc": 0.9}, "tu_1")),
        response(tool_use("make_offer", {"price_usdc": 0.7}, "tu_2")),
    )
    set_client_for_tests(fake)
    result = run_tool_loop("s", "u", tools([]))

    assert result.output["price_usdc"] == 0.7
    refused = fake.requests[1]["messages"][2]["content"][0]
    assert refused["is_error"] is True
    assert refused["content"].startswith("Refused: price 0.90 is above the ceiling")
    assert result.tool_calls[0]["refused"].startswith("price 0.90")


def test_text_answer_ends_the_loop():
    set_client_for_tests(FakeClient(response(text("Nothing matches."), stop_reason="end_turn")))
    result = run_tool_loop("s", "u", tools([]))
    assert result.stop_reason == "end_turn"
    assert result.final_text == "Nothing matches."


def test_max_turns_stops_a_looping_agent():
    set_client_for_tests(FakeClient(*[response(tool_use("lookup_catalog", {"query": "x"}, f"tu_{i}"))
                                      for i in range(3)]))
    result = run_tool_loop("s", "u", tools([]), max_turns=3)
    assert result.stop_reason == "max_turns"
    assert result.turns == 3


def test_refusal_stop_reason_is_reported():
    set_client_for_tests(FakeClient(response(stop_reason="refusal")))
    assert run_tool_loop("s", "u", tools([])).stop_reason == "refusal"


def test_unknown_tool_and_crashing_tool_become_error_results():
    def boom(_):
        raise RuntimeError("database down")

    fake = FakeClient(
        response(tool_use("nope", {}, "tu_1"), tool_use("crash", {}, "tu_2")),
        response(text("done"), stop_reason="end_turn"),
    )
    set_client_for_tests(fake)
    result = run_tool_loop("s", "u", [Tool("crash", "d", {"type": "object", "properties": {}}, boom)])
    sent = fake.requests[1]["messages"][2]["content"]
    assert [r["is_error"] for r in sent] == [True, True]  # both results in one user message
    assert "Unknown tool" in sent[0]["content"] and "database down" in sent[1]["content"]
    assert result.stop_reason == "end_turn"


def test_request_uses_auto_tool_choice_strict_tools_and_cached_system():
    fake = FakeClient(response(text("ok"), stop_reason="end_turn"))
    set_client_for_tests(fake)
    run_tool_loop("You sell data.", "u", tools([]), effort="low")
    req = fake.requests[0]
    assert req["tool_choice"] == {"type": "auto"}
    assert all(t["strict"] is True and t["input_schema"]["additionalProperties"] is False for t in req["tools"])
    assert req["tools"][0]["input_schema"]["required"] == ["query"]
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["output_config"] == {"effort": "low"}
    assert req["model"] == "claude-opus-5-5"


def test_usage_is_logged_and_summed():
    set_client_for_tests(FakeClient(response(text("ok"), stop_reason="end_turn")))
    result = run_tool_loop("s", "u", tools([]), actor="sales_agent", session_id="ses_x")
    assert result.usage == {"input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 80}
    event = db.list_events(session_id="ses_x")[-1]
    assert event["type"] == "llm_usage" and event["payload"]["actor"] == "sales_agent"


class Answer(BaseModel):
    value: str


def test_structured_call_returns_parsed_output_and_raises_on_refusal():
    set_client_for_tests(FakeClient(response(stop_reason="end_turn", parsed=Answer(value="x")),
                                    response(stop_reason="refusal")))
    assert structured_call("s", "u", Answer).value == "x"
    with pytest.raises(LLMError):
        structured_call("s", "u", Answer)


def test_gateway_wrapper_keeps_its_token_budget():
    from gateway import llm as gateway_llm

    fake = FakeClient(response(stop_reason="end_turn", parsed=Answer(value="x")))
    set_client_for_tests(fake)
    gateway_llm.structured_call("s", "u", Answer)
    assert fake.requests[0]["max_tokens"] == 4000
    assert gateway_llm.LLMError is LLMError


def test_missing_api_key_is_an_llm_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(LLMError):
        run_tool_loop("s", "u", [])


def test_pick_model_routes_small_purchases_only_when_enabled(monkeypatch):
    monkeypatch.setenv("LLM_ROUTING", "off")
    assert llm.pick_model(0.10) == "claude-opus-5-5"
    monkeypatch.setenv("LLM_ROUTING", "on")
    monkeypatch.setenv("LLM_MODEL_SMALL", "claude-haiku-5-5")
    assert llm.pick_model(0.10) == "claude-haiku-5-5"
    assert llm.pick_model(2.00) == "claude-opus-5-5"
    assert llm.pick_model(None) == "claude-opus-5-5"
