"""POST /events/ingest (W2-19): remote components log events with a token, within strict limits."""

import pytest

from gateway.routers import events_ingest

TOKEN = "ingest-test-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def middleware_event(**over):
    event = {"session_id": "web_ab12cd34", "actor": "middleware", "type": "agent_not_registered",
             "summary": "A script without a badge asked for a paid page and was invited to join",
             "payload": {"seller_id": "velstrand", "path": "/reports/battery-2025",
                         "classification": "unregistered_agent"}}
    return {**event, **over}


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("EVENTS_INGEST_TOKEN", TOKEN)


def test_without_a_configured_token_the_route_is_off(client, monkeypatch):
    monkeypatch.delenv("EVENTS_INGEST_TOKEN", raising=False)
    res = client.post("/events/ingest", headers=AUTH, json=middleware_event())
    assert res.status_code == 503
    monkeypatch.setenv("EVENTS_INGEST_TOKEN", "  ")
    assert client.post("/events/ingest", json=middleware_event()).status_code == 503
    assert not [e for e in client.get("/events").json() if e["actor"] == "middleware"]


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN},
                                     {"Authorization": f"Basic {TOKEN}"}, {"Authorization": "Bearer "}])
def test_missing_or_wrong_token_is_401(client, token, headers):
    res = client.post("/events/ingest", headers=headers, json=middleware_event())
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


def test_rotated_tokens_are_all_accepted(client, monkeypatch):
    monkeypatch.setenv("EVENTS_INGEST_TOKEN", f"new-token-abc,{TOKEN}")
    assert client.post("/events/ingest", headers=AUTH, json=middleware_event()).status_code == 200
    assert client.post("/events/ingest", headers={"Authorization": "Bearer new-token-abc"},
                       json=middleware_event()).status_code == 200


def test_valid_batch_is_logged_and_visible_in_the_live_view(client, token):
    batch = [middleware_event(type="agent_detected", summary="Agent signal on a paid page"),
             middleware_event(),
             {"actor": "buyer", "type": "agent_thought", "summary": "Looking for battery suppliers",
              "payload": {"step": 1, "summary": "plan", "agent_id": "agt_0011aabb", "token": "dbn_ct_secret"}}]
    res = client.post("/events/ingest", headers=AUTH, json=batch)
    assert res.status_code == 200
    body = res.json()
    assert body["accepted"] == 3 and len(body["event_ids"]) == 3

    logged = {e["event_id"]: e for e in client.get("/events").json()}
    first, _, thought = (logged[i] for i in body["event_ids"])
    assert (first["actor"], first["type"], first["session_id"]) == ("middleware", "agent_detected", "web_ab12cd34")
    assert first["payload"]["ingested"] is True and first["payload"]["path"] == "/reports/battery-2025"
    assert thought["session_id"] is None
    assert thought["payload"]["token"] == "***masked***"  # secrets masked like any other event


def test_a_single_event_object_is_accepted(client, token):
    res = client.post("/events/ingest", headers=AUTH, json=middleware_event())
    assert res.status_code == 200 and res.json()["accepted"] == 1


@pytest.mark.parametrize("actor,type_", [("bank", "payment_signed"), ("gateway", "badge_verified"),
                                         ("system", "llm_usage"), ("sales_agent", "offer_proposed"),
                                         ("publisher", "rules_confirmed")])
def test_actors_of_trusted_components_cannot_be_forged(client, token, actor, type_):
    res = client.post("/events/ingest", headers=AUTH, json=middleware_event(actor=actor, type=type_))
    assert res.status_code == 403
    assert not [e for e in client.get("/events").json() if e["actor"] == actor and e["type"] == type_]


def test_one_bad_event_rejects_the_whole_batch(client, token):
    batch = [middleware_event(), middleware_event(actor="bank", type="settlement_confirmed")]
    assert client.post("/events/ingest", headers=AUTH, json=batch).status_code == 403
    assert not [e for e in client.get("/events").json() if e["actor"] == "middleware"]


@pytest.mark.parametrize("event,status", [
    (middleware_event(type="payment_signed"), 422),                 # not a middleware type
    (middleware_event(type="made_up"), 422),
    (middleware_event(summary="x" * 301), 422),
    (middleware_event(summary=""), 422),
    (middleware_event(session_id="bad id with spaces"), 422),
    (middleware_event(extra_field=1), 422),
    (middleware_event(payload={"blob": "x" * (8 * 1024)}), 413),
])
def test_invalid_or_oversized_events_are_refused(client, token, event, status):
    assert client.post("/events/ingest", headers=AUTH, json=event).status_code == status
    assert not [e for e in client.get("/events").json() if e["actor"] == "middleware"]


def test_batch_size_and_body_size_are_capped(client, token):
    assert client.post("/events/ingest", headers=AUTH, json=[middleware_event()] * 51).status_code == 413
    assert client.post("/events/ingest", headers=AUTH, json=[]).status_code == 422
    huge = b'{"actor": "middleware", "pad": "' + b"x" * (events_ingest.MAX_BODY_BYTES + 1) + b'"}'
    res = client.post("/events/ingest", headers={**AUTH, "Content-Type": "application/json"}, content=huge)
    assert res.status_code == 413
    assert client.post("/events/ingest", headers=AUTH, content=b"not json").status_code == 422


def test_a_figure_for_sale_cannot_be_ingested(client, token, monkeypatch):
    from gateway import sellers_bridge
    monkeypatch.setattr(sellers_bridge, "contains_paid_figures", lambda text: "41.7" in text)
    leaky = middleware_event(payload={"seller_id": "velstrand", "path": "/reports/x", "note": "growth 41.7%"})
    assert client.post("/events/ingest", headers=AUTH, json=leaky).status_code == 422
    assert client.post("/events/ingest", headers=AUTH, json=middleware_event(summary="growth was 41.7%")).status_code == 422
