"""Seller pricing policies: bounds, levers, versions, owner routes (CLAUDE.md 4.3, W2-05)."""

import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gateway import pricing
from gateway.pricing import DEFAULT_POLICY, check_price
from shared.llm import set_client_for_tests

POLICY = {**copy.deepcopy(DEFAULT_POLICY), "version": 3}


def adj(lever, pct, reason="declared criterion"):
    return {"lever": lever, "pct": pct, "reason": reason}


# --- Bounds and price checks ---------------------------------------------------


def test_bounds_sum_the_references_of_the_items():
    assert pricing.bounds(POLICY, ["table"]) == (0.50, 0.35, 0.75)
    assert pricing.bounds(POLICY, ["fact", "fact", "fact"]) == (0.30, 0.21, 0.45)
    assert pricing.bounds(POLICY, ["single_fact", "full_section"]) == (2.10, 1.47, 3.15)  # old tier names


def test_reference_price_and_documented_adjustments_pass_and_record_the_version():
    check = check_price(POLICY, ["table"], 0.50, [adj("bundle", -10, "3 facts sold together"),
                                                   adj("freshness", 10, "data as of March 2026")])
    assert check.ok and check.errors == []
    assert check.policy_version == 3
    assert check.band()["floor_usdc"] == 0.35 and check.band()["ceiling_usdc"] == 0.75
    assert check_price(POLICY, ["section"], 1.70, [adj("volume", -15)]).ok


@pytest.mark.parametrize("price,adjustments,message", [
    (0.45, [adj("bonus", -10)], "not enabled"),                                   # unknown lever
    (0.55, [adj("volume", 10)], "can only move the price down"),                  # wrong direction
    (0.40, [adj("bundle", -20), adj("bundle", -20)], "used twice"),               # same lever twice
    (0.39, [adj("loyalty", -22)], "limited to 10%"),                              # above the lever's max
    (0.50, [adj("loyalty", 0)], "not an adjustment"),                             # empty adjustment
    (0.45, [adj("volume", -10, "")], "needs a reason"),                           # unexplained adjustment
    (0.38, [adj("volume", -15), adj("bundle", -10)], "discounts add up to 25%"),  # total discount cap
    (0.40, [], "does not follow its adjustments"),                                # price invented by the agent
    (0.90, [adj("license_extended", 80)], "limited to 50%"),                      # above ceiling via a lever
])
def test_every_lever_rule_is_enforced(price, adjustments, message):
    check = check_price(POLICY, ["table"], price, adjustments)
    assert not check.ok
    assert any(message in e for e in check.errors), check.errors


def test_price_outside_the_bounds_is_refused_even_with_consistent_levers():
    narrow = {**POLICY, "floor_pct": 0.90, "ceiling_pct": 1.10}
    low = check_price(narrow, ["table"], 0.43, [adj("volume", -15)])
    assert any("below the floor 0.45" in e for e in low.errors)
    high = check_price(narrow, ["table"], 0.60, [adj("freshness", 20)])
    assert any("above the ceiling 0.55" in e for e in high.errors)


def test_disabled_lever_cannot_be_used():
    policy = copy.deepcopy(POLICY)
    policy["levers"]["loyalty"]["enabled"] = False
    assert "not enabled" in check_price(policy, ["fact"], 0.09, [adj("loyalty", -10)]).errors[0]


def test_unknown_granularity_and_too_many_items_are_refused():
    assert "no reference price" in check_price(POLICY, ["video"], 1.0, []).errors[0]
    assert "at most 10 items" in check_price(POLICY, ["fact"] * 11, 1.10, []).errors[0]
    assert "at least one item" in check_price(POLICY, [], 0.0, []).errors[0]


def test_price_by_rail_uses_the_demo_rate(monkeypatch):
    monkeypatch.setenv("DEMO_FX_CNY_PER_USDC", "7.20")
    assert pricing.price_by_rail(0.50, ["usdc_base", "dcny_base"]) == {"usdc_base": 0.50, "dcny_base": 3.60}


# --- Policy validation -----------------------------------------------------------


@pytest.mark.parametrize("change,message", [
    ({"floor_pct": 1.2}, "floor_pct"),
    ({"ceiling_pct": 0.8}, "ceiling_pct"),
    ({"reference": {"video": 1.0}}, "unknown granularity"),
    ({"reference": {"fact": 0}}, "above 0"),
    ({"split": [{"party": "seller", "pct": 90}]}, "sum to 100"),
    ({"levers": {"magic": {"enabled": True, "max_pct": 10, "direction": "down"}}}, "unknown lever"),
    ({"levers": {"freshness": {"enabled": True, "max_pct": 10, "direction": "down"}}}, "can only move the price up"),
])
def test_invalid_policies_are_refused_with_readable_errors(change, message):
    with pytest.raises(pricing.PolicyInvalid) as e:
        pricing.validate_policy({**copy.deepcopy(DEFAULT_POLICY), **change})
    assert any(message in err for err in e.value.errors), e.value.errors


def test_old_tier_names_are_accepted_in_references():
    clean = pricing.validate_policy({**DEFAULT_POLICY, "reference": {"single_fact": 0.1, "full_section": 2}})
    assert clean["reference"] == {"fact": 0.1, "section": 2.0}


# --- Versions and routes ----------------------------------------------------------


def test_drafts_are_versioned_and_only_confirmed_versions_are_in_force(client):
    before = client.get("/s/velstrand/pricing").json()
    assert before["draft"] is None  # nothing drafted: the seller's published default is in force
    first = {**DEFAULT_POLICY, "reference": {"fact": 0.12, "table": 0.60, "section": 2.40}}
    assert client.put("/s/velstrand/pricing", json=first).json()["draft"]["version"] == 1
    view = client.get("/s/velstrand/pricing").json()
    assert view["policy"]["reference"] == before["policy"]["reference"]  # a draft is not in force
    assert view["draft"]["version"] == 1

    confirmed = client.post("/s/velstrand/pricing/confirm").json()
    assert confirmed["policy"]["version"] == 1 and confirmed["policy"]["effective_from"]
    assert confirmed["published_ranges"]["table"] == {"min": 0.42, "reference": 0.6, "max": 0.9}

    client.put("/s/velstrand/pricing", json={**first, "floor_pct": 0.8})
    view = client.get("/s/velstrand/pricing").json()
    assert view["policy"]["version"] == 1 and view["draft"]["version"] == 2
    assert pricing.check_price(pricing.get_policy("velstrand"), ["table"], 0.60, []).policy_version == 1


def test_seller_registry_reads_the_confirmed_policy(client):
    client.put("/s/velstrand/pricing", json={**DEFAULT_POLICY, "reference": {"fact": 0.15}})
    client.post("/s/velstrand/pricing/confirm")
    from sellers import registry
    assert registry.get_pricing_policy("velstrand")["reference"] == {"fact": 0.15}


def test_confirm_without_draft_and_invalid_policy(client):
    assert client.post("/s/velstrand/pricing/confirm").status_code == 409
    res = client.put("/s/velstrand/pricing", json={**DEFAULT_POLICY, "floor_pct": 2})
    assert res.status_code == 422 and any("floor_pct" in e for e in res.json()["detail"])
    assert client.put("/s/nobody/pricing", json=DEFAULT_POLICY).status_code == 404


def test_pricing_routes_are_owner_only():
    from gateway.main import app
    with TestClient(app, client=("203.0.113.9", 50000)) as remote:
        assert remote.get("/s/velstrand/pricing").status_code == 403
        assert remote.put("/s/velstrand/pricing", json=DEFAULT_POLICY).status_code == 403
        assert remote.post("/s/velstrand/pricing/confirm").status_code == 403


def test_plain_language_rules_through_the_llm(client):
    parsed = pricing._ParsedRules(reference_fact=0.10, reference_table=0.50, reference_section=2.00,
                                  floor_pct=0.7, ceiling_pct=1.5,
                                  levers=[pricing._ParsedLever(name="loyalty", enabled=False, max_pct=0)])
    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=lambda **kw: SimpleNamespace(
        parsed_output=parsed, stop_reason="end_turn", model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0)))))
    set_client_for_tests(fake)
    try:
        body = client.put("/s/velstrand/pricing", json={"raw_text": "$0.10 per fact, no loyalty discount"}).json()
    finally:
        set_client_for_tests(None)
    assert body["source"] == "llm"
    assert body["draft"]["reference"]["table"] == 0.5
    assert body["draft"]["levers"]["loyalty"]["enabled"] is False


def test_plain_language_rules_fall_back_to_the_deterministic_parser(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    rules = "$0.12 per fact\n$0.60 for a small table\nfull section: $2.50\nnever below 80%, ceiling 140%"
    body = client.put("/s/velstrand/pricing", json={"raw_text": rules}).json()
    assert body["source"] == "fallback_parser"
    assert body["draft"]["reference"] == {"fact": 0.12, "table": 0.6, "section": 2.5}
    assert (body["draft"]["floor_pct"], body["draft"]["ceiling_pct"]) == (0.8, 1.4)
    assert client.put("/s/velstrand/pricing", json={"raw_text": "be fair"}).status_code == 422
