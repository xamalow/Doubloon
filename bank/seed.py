"""Demo data of the bank, idempotent. Used by scripts/demo_seed.py (W4) and sellers/seed.py (W1).

    from bank.seed import seed_demo_buyer, seed_seller
    li = seed_demo_buyer()                       # Li's fictional company, its agent, the demo mandate
    seller = seed_seller("velstrand", "Velstrand Research")   # seller customer + real payout wallet

Top-ups move real tokens, so they are not part of the seed: scripts/fund_demo.py does them.
"""
from __future__ import annotations

from typing import Any

from bank import db as bdb
from bank import router as bank_router

DEMO_BUYER = "Li Battery Trading (fictional)"
DEMO_MANDATE = {"daily_budget_usdc": 5.00, "cap_per_purchase_usdc": 2.50, "approval_threshold_usdc": 1.00,
                "passkey_threshold_usdc": 5.00, "allowed_categories": ["data"],
                "allowed_rails": ["usdc_base", "dcny_base"]}


def ensure_customer(name: str) -> dict[str, Any]:
    row = bdb.one("SELECT customer_id FROM bank_customers WHERE name = ?", (name,))
    if row:
        return {"customer_id": row["customer_id"]}
    return bank_router.create_customer(bank_router.CustomerIn(name=name, type="company", country="CN",
                                                                demo_entity=True))


def seed_demo_buyer(name: str = DEMO_BUYER) -> dict[str, Any]:
    customer = ensure_customer(name)
    agent = bdb.one("SELECT agent_id FROM bank_agents WHERE customer_id = ? AND status = 'active' ORDER BY created_at "
                    "LIMIT 1", (customer["customer_id"],))
    agent_id = agent["agent_id"] if agent else bank_router.create_agent(
        bank_router.AgentIn(customer_id=customer["customer_id"], label="Li's AI assistant"))["agent_id"]
    bank_router.set_mandate(agent_id, bank_router.MandateIn(**DEMO_MANDATE))
    view = bank_router.agent_view(bank_router.get_agent(agent_id))
    return {"customer_id": customer["customer_id"], "agent_id": agent_id, "wallet_address": view["wallet_address"],
            "mandate": view["mandate"]}


def seed_seller(seller_id: str, name: str) -> dict[str, Any]:
    customer = ensure_customer(f"{name} (fictional)")
    return bank_router.create_seller(bank_router.SellerIn(customer_id=customer["customer_id"], seller_id=seller_id))


def restore_agent(customer_id: str, agent_id: str, label: str = "Li's AI assistant") -> dict[str, Any]:
    """After a database reset: bring back an agent whose keystore still exists, with the same agent_id, wallet and
    AgentRegistry entry (no new wallet, no new registry transaction)."""
    from bank import wallets
    from shared import db
    wallets.reattach_keystores()
    wallet = bdb.one("SELECT address FROM bank_wallets WHERE owner_kind = 'agent' AND owner_id = ?", (agent_id,))
    if wallet is None:
        raise ValueError(f"no keystore for {agent_id} in BANK_WALLETS_DIR")
    bdb.run("INSERT OR IGNORE INTO bank_agents (agent_id, customer_id, label, wallet_address, status, created_at) "
            "VALUES (?,?,?,?,?,?)", (agent_id, customer_id, label, wallet["address"], "active", db.now_iso()))
    bank_router.set_mandate(agent_id, bank_router.MandateIn(**DEMO_MANDATE))
    return bank_router.agent_view(bank_router.get_agent(agent_id))
