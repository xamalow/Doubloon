"""shared.db.register_schema and the network event types (CLAUDE.md W2-01)."""

import pytest

from shared import db
from shared.events import EVENT_TYPES, log_event


def _tables() -> set[str]:
    return {r["name"] for r in db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_registered_schema_is_created_by_init_db():
    db.register_schema("CREATE TABLE IF NOT EXISTS w2_test_registry_a (id INTEGER PRIMARY KEY, note TEXT);")
    db.init_db()
    assert "w2_test_registry_a" in _tables()


def test_schema_registered_after_first_connection_is_still_created():
    db.fetch_all("SELECT 1")  # the database file is already initialised
    db.register_schema("CREATE TABLE IF NOT EXISTS w2_test_registry_b (id INTEGER PRIMARY KEY);")
    db.execute("INSERT INTO w2_test_registry_b (id) VALUES (1)")
    assert db.fetch_one("SELECT id FROM w2_test_registry_b")["id"] == 1


def test_registering_twice_is_harmless():
    sql = "CREATE TABLE IF NOT EXISTS w2_test_registry_c (id INTEGER PRIMARY KEY);"
    db.register_schema(sql)
    db.register_schema(sql)
    assert db._EXTRA_SCHEMAS.count(sql) == 1


@pytest.mark.parametrize("actor,type_", [
    ("buyer", "plan_made"), ("buyer", "answer_ready"), ("sales_agent", "offer_declined"),
    ("gateway", "price_checked"), ("gateway", "badge_verified"), ("gateway", "directory_searched"),
    ("middleware", "agent_redirected"), ("bank", "payment_signed"), ("bank", "settlement_confirmed"),
    ("system", "llm_usage"),
])
def test_network_event_types_are_accepted(actor, type_):
    event = log_event(None, actor, type_, "test event")
    assert event["type"] == type_


def test_existing_event_types_are_kept():
    for actor, type_ in [("gateway", "kya_verified"), ("sales_agent", "injection_ignored"),
                         ("buyer", "mission_started"), ("chain", "tx_confirmed")]:
        assert type_ in EVENT_TYPES[actor]
