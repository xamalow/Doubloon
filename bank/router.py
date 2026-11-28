"""Bank HTTP API, prefix /bank (CLAUDE.md 4.6). Registered by gateway/main.py through OPTIONAL_ROUTERS.

Who may call what:
- owner routes (customer and bank administration): X-Owner-Token = BANK_OWNER_TOKEN, or loopback when unset
  (same rule as the publisher and buyer owner routes, shared/owner.py);
- agent routes: Authorization: Bearer <connector token>, limited to that agent;
- public: the JWKS, so anyone can verify a badge.
Routes are sync on purpose: they run in the thread pool, and chain calls block.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from bank import BANK_NAME, approvals, chain, compliance, credentials, kyc, mandates, rails, registry, wallets
from bank import db as bdb
from shared import db
from shared.events import log_event
from shared.owner import owner_only

router = APIRouter(prefix="/bank", tags=["bank (simulated institution)"])
_owner_rule = owner_only("BANK_OWNER_TOKEN", "bank administration")


def bank_owner(request: Request, authorization: Optional[str] = Header(None),
               x_owner_token: Optional[str] = Header(None)) -> None:
    """Owner routes never accept a connector token: a request carrying a Bearer header is not the owner, even
    from this machine (the MCP connector and any local script run here too)."""
    if (authorization or "").strip().lower().startswith("bearer"):
        raise HTTPException(401, "owner routes do not accept a connector token")
    _owner_rule(request, x_owner_token)
OPENING_BALANCE = 1000.0  # fictional current-account money of a demo customer, in USDC equivalent


# ---------------------------------------------------------------- auth helpers

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def connector_agent(authorization: Optional[str]) -> Optional[str]:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token.startswith("dbn_ct_"):
        return None
    row = bdb.one("SELECT agent_id FROM bank_connector_tokens WHERE token_hash = ? AND revoked = 0",
                  (_token_hash(token),))
    return row["agent_id"] if row else None


def revoke_connector_token(token: str) -> bool:
    """Revokes one connector token (the gateway revokes a run's token when the run ends). True if it was live."""
    return bdb.run("UPDATE bank_connector_tokens SET revoked = 1 WHERE token_hash = ? AND revoked = 0",
                   (_token_hash(token.removeprefix("Bearer ").strip()),)) > 0


class Caller(BaseModel):
    kind: Literal["owner", "connector"]
    agent_id: Optional[str] = None


def caller(request: Request, authorization: Optional[str] = Header(None),
           x_owner_token: Optional[str] = Header(None)) -> Caller:
    if (authorization or "").strip().lower().startswith("bearer"):
        # A Bearer header is a connector token or nothing: never fall back to the owner rule, or a process on
        # this machine (the MCP connector, any local script) could pass a forged token and act as the owner.
        agent_id = connector_agent(authorization)
        if not agent_id:
            raise HTTPException(401, "unknown or revoked connector token")
        return Caller(kind="connector", agent_id=agent_id)
    try:
        _owner_rule(request, x_owner_token)
    except HTTPException:
        raise HTTPException(403, "needs a connector token for this agent, or the bank owner")
    return Caller(kind="owner")


def require_agent_access(who: Caller, agent_id: str) -> None:
    if who.kind == "connector" and who.agent_id != agent_id:
        raise HTTPException(403, "this connector token belongs to another agent")


# ---------------------------------------------------------------- lookups

def get_customer(customer_id: str) -> dict[str, Any]:
    row = bdb.one("SELECT * FROM bank_customers WHERE customer_id = ?", (customer_id,))
    if not row:
        raise HTTPException(404, "unknown customer")
    row["demo_entity"] = bool(row["demo_entity"])
    return row


def get_agent(agent_id: str) -> dict[str, Any]:
    row = bdb.one("SELECT * FROM bank_agents WHERE agent_id = ?", (agent_id,))
    if not row:
        raise HTTPException(404, "unknown agent")
    return row


def account_balance(customer_id: str) -> float:
    row = bdb.one("SELECT COALESCE(SUM(amount), 0) AS b FROM bank_accounts WHERE customer_id = ?", (customer_id,))
    return round(row["b"], 2)


def agent_view(agent: dict[str, Any]) -> dict[str, Any]:
    mandate = mandates.get(agent["agent_id"])
    return {**agent, "mandate": mandate.as_dict(), "mandate_hash": mandate.hash(),
            "registry_active": registry.is_active(agent["agent_id"]),
            "explorer": f"{chain.explorer_tx(agent['registry_tx'])}" if agent.get("registry_tx") else None}


@router.get("/connector/me")
def connector_me(who: Caller = Depends(caller)) -> dict:
    """Which agent a connector token belongs to, so the MCP connector needs only the token."""
    if who.kind != "connector":
        raise HTTPException(400, "call this with a connector token")
    agent = get_agent(who.agent_id)
    return {"agent_id": agent["agent_id"], "customer_id": agent["customer_id"], "label": agent["label"],
            "wallet_address": agent["wallet_address"], "status": agent["status"]}


# ---------------------------------------------------------------- customers and KYC/KYB

class CustomerIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    type: Literal["person", "company"]
    country: str = Field(default="CN", max_length=2)
    lei: Optional[str] = Field(default=None, max_length=20)
    date_of_birth: Optional[str] = None
    demo_entity: bool = True
    permissions: list[str] = Field(default_factory=list)


@router.post("/customers", dependencies=[Depends(bank_owner)])
def create_customer(body: CustomerIn) -> dict:
    customer_id = bdb.new_id("cus")
    record = {**body.model_dump(), "customer_id": customer_id}
    status, checks = kyc.run_checks(record)
    now = db.now_iso()
    bdb.run("INSERT INTO bank_customers (customer_id, name, type, country, lei, date_of_birth, demo_entity, "
            "kyc_status, permissions_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (customer_id, body.name, body.type, body.country, body.lei, body.date_of_birth, int(body.demo_entity),
             status, bdb.dumps(body.permissions), now))
    bdb.run("INSERT INTO bank_kyc_checks (customer_id, checks_json, status, ts) VALUES (?,?,?,?)",
            (customer_id, bdb.dumps(checks), status, now))
    log_event(None, "bank", "kyc_checked", f"KYC/KYB of {body.name}: {status}",
              {"customer_id": customer_id, "status": status, "checks": checks})
    if status == "verified":
        bdb.run("INSERT INTO bank_accounts (customer_id, ts, kind, amount, note) VALUES (?,?,?,?,?)",
                (customer_id, now, "opening", OPENING_BALANCE, "opening balance of a demo account (simulated money)"))
        log_event(None, "bank", "customer_verified", f"{body.name} is a verified customer of {BANK_NAME}",
                  {"customer_id": customer_id, "type": body.type})
    elif status == "blocked":
        log_event(None, "bank", "customer_blocked", f"{body.name} refused at onboarding",
                  {"customer_id": customer_id, "reason": next(c["detail"] for c in checks if not c["ok"])})
    return {"customer_id": customer_id, "kyc": {"status": status, "checks": checks}}


@router.get("/customers", dependencies=[Depends(bank_owner)])
def list_customers() -> dict:
    rows = bdb.all_rows("SELECT customer_id, name, type, country, demo_entity, kyc_status, created_at "
                        "FROM bank_customers ORDER BY created_at")
    for r in rows:
        r["demo_entity"] = bool(r["demo_entity"])
        r["agents"] = [a["agent_id"] for a in bdb.all_rows(
            "SELECT agent_id FROM bank_agents WHERE customer_id = ? ORDER BY created_at", (r["customer_id"],))]
    return {"customers": rows, "institution": BANK_NAME}


@router.get("/customers/{customer_id}", dependencies=[Depends(bank_owner)])
def read_customer(customer_id: str) -> dict:
    customer = get_customer(customer_id)
    last = bdb.one("SELECT checks_json, status, ts FROM bank_kyc_checks WHERE customer_id = ? ORDER BY id DESC LIMIT 1",
                   (customer_id,))
    agents = bdb.all_rows("SELECT * FROM bank_agents WHERE customer_id = ?", (customer_id,))
    return {**customer, "kyc": last, "account_balance": account_balance(customer_id),
            "agents": [agent_view(a) for a in agents], "institution": BANK_NAME}


@router.post("/customers/{customer_id}/recheck", dependencies=[Depends(bank_owner)])
def recheck_customer(customer_id: str) -> dict:
    customer = get_customer(customer_id)
    status, checks = kyc.run_checks(customer)
    bdb.run("UPDATE bank_customers SET kyc_status = ? WHERE customer_id = ?", (status, customer_id))
    bdb.run("INSERT INTO bank_kyc_checks (customer_id, checks_json, status, ts) VALUES (?,?,?,?)",
            (customer_id, bdb.dumps(checks), status, db.now_iso()))
    log_event(None, "bank", "kyc_checked", f"KYC/KYB re-check of {customer['name']}: {status}",
              {"customer_id": customer_id, "status": status, "checks": checks})
    return {"customer_id": customer_id, "kyc": {"status": status, "checks": checks}}


@router.get("/customers/{customer_id}/account", dependencies=[Depends(bank_owner)])
def read_account(customer_id: str) -> dict:
    get_customer(customer_id)
    moves = bdb.all_rows("SELECT * FROM bank_accounts WHERE customer_id = ? ORDER BY id", (customer_id,))
    for m in moves:
        m["explorer"] = chain.explorer_tx(m["tx_hash"]) if m.get("tx_hash") else None
    return {"customer_id": customer_id, "balance": account_balance(customer_id), "currency": "USDC equivalent",
            "simulated_money": True, "movements": moves}


# ---------------------------------------------------------------- agents, wallets, registry

class AgentIn(BaseModel):
    customer_id: str
    label: str = Field(default="AI assistant", max_length=80)


@router.post("/agents", dependencies=[Depends(bank_owner)])
def create_agent(body: AgentIn) -> dict:
    customer = get_customer(body.customer_id)
    if customer["kyc_status"] != "verified":
        raise HTTPException(409, f"customer KYC status is {customer['kyc_status']}")
    agent_id = bdb.new_id("agt")
    address = wallets.create_wallet("agent", agent_id)
    mandate = mandates.Mandate()
    mandate_hash = mandates.save(agent_id, mandate)
    bdb.run("INSERT INTO bank_agents (agent_id, customer_id, label, wallet_address, status, created_at) "
            "VALUES (?,?,?,?,?,?)", (agent_id, body.customer_id, body.label, address, "active", db.now_iso()))
    log_event(None, "bank", "agent_created", f"Agent wallet {address[:10]}… created for {customer['name']}",
              {"agent_id": agent_id, "customer_id": body.customer_id, "wallet": address})
    owner_hash = "0x" + hashlib.sha256(f"{body.customer_id}:{credentials.ISSUER}".encode()).hexdigest()
    try:
        tx = registry.register(agent_id, address, owner_hash, mandate_hash)
    except chain.ChainError as e:
        tx = None
        log_event(None, "bank", "agent_registered_onchain", f"On-chain registration failed: {e}",
                  {"agent_id": agent_id, "ok": False})
    try:
        from bank import caps
        caps.sync(agent_id, address, mandate.daily_budget_usdc)
    except chain.ChainError:
        pass
    if tx:
        bdb.run("UPDATE bank_agents SET registry_tx = ? WHERE agent_id = ?", (tx, agent_id))
        log_event(None, "bank", "agent_registered_onchain", f"Agent {agent_id} registered in the AgentRegistry",
                  {"agent_id": agent_id, "tx_hash": tx, "chain": chain.network()})
    return agent_view(get_agent(agent_id))


@router.get("/agents/{agent_id}")
def read_agent(agent_id: str, who: Caller = Depends(caller)) -> dict:
    require_agent_access(who, agent_id)
    return agent_view(get_agent(agent_id))


@router.post("/agents/{agent_id}/revoke", dependencies=[Depends(bank_owner)])
def revoke_agent(agent_id: str) -> dict:
    agent = get_agent(agent_id)
    bdb.run("UPDATE bank_agents SET status = 'revoked', revoked_at = ? WHERE agent_id = ?", (db.now_iso(), agent_id))
    bdb.run("UPDATE bank_connector_tokens SET revoked = 1 WHERE agent_id = ?", (agent_id,))
    credentials.revoke_agent_badges(agent_id)
    try:
        tx = registry.revoke(agent_id)
    except chain.ChainError:
        tx = None
    log_event(None, "bank", "agent_revoked", f"Agent {agent_id} revoked: badges and connector refused from now on",
              {"agent_id": agent_id, "wallet": agent["wallet_address"], "tx_hash": tx})
    return {"agent_id": agent_id, "status": "revoked", "registry_tx": tx}


@router.post("/agents/{agent_id}/connector-token", dependencies=[Depends(bank_owner)])
def issue_connector_token(agent_id: str, request: Request) -> dict:
    agent = get_agent(agent_id)
    if agent["status"] != "active":
        raise HTTPException(409, "agent is revoked")
    token = "dbn_ct_" + secrets.token_urlsafe(32)
    bdb.run("INSERT INTO bank_connector_tokens (token_hash, agent_id, created_at) VALUES (?,?,?)",
            (_token_hash(token), agent_id, db.now_iso()))
    log_event(None, "bank", "connector_token_issued", f"AI assistant connector token issued for {agent_id}",
              {"agent_id": agent_id})
    return {"agent_id": agent_id, "token": token, "shown_once": True,
            "mcp_url": "http://localhost:8020/mcp", "stdio_env": {"DOUBLOON_CONNECTOR_TOKEN": token}}


@router.post("/credentials")
def issue_credential(agent_id: str = Body(..., embed=True), who: Caller = Depends(caller)) -> dict:
    require_agent_access(who, agent_id)
    agent = get_agent(agent_id)
    if agent["status"] != "active":
        raise HTTPException(409, "agent is revoked")
    customer = get_customer(agent["customer_id"])
    if customer["kyc_status"] != "verified":
        raise HTTPException(409, "owner is not verified")
    reg = {"agent_key": credentials.agent_key(agent_id), "chain": chain.network(),
           "address": chain.addresses().get("AgentRegistry"), "active_onchain": registry.is_active(agent_id)}
    badge = credentials.issue_badge(agent, customer, mandates.get(agent_id).hash(), reg)
    log_event(None, "bank", "credential_issued", f"KYA badge issued to {agent_id}, valid {credentials.ttl_seconds()} s",
              {"agent_id": agent_id, "jti": badge["jti"], "registry_active": reg["active_onchain"]})
    return {"badge": badge["badge"], "expires_at": badge["expires_at"]}


@router.get("/.well-known/jwks.json")
def read_jwks() -> dict:
    return credentials.jwks()


@router.post("/credentials/verify")
def verify_credential(badge: str = Body(..., embed=True)) -> dict:
    """Convenience for services in other languages; Python callers use bank.credentials.verify_badge."""
    try:
        return {"valid": True, "claims": credentials.verify_badge(badge)}
    except credentials.BadgeInvalid as e:
        return {"valid": False, "reason": e.reason}


# ---------------------------------------------------------------- wallet and mandate

@router.get("/agents/{agent_id}/wallet")
def read_wallet(agent_id: str, who: Caller = Depends(caller)) -> dict:
    require_agent_access(who, agent_id)
    agent = get_agent(agent_id)
    mandate = mandates.get(agent_id)
    spent_today = round(sum(p["amount_usdc"] for p in mandates.spent(agent_id, timedelta(days=1))), 2)
    return {"agent_id": agent_id, "wallet_address": agent["wallet_address"],
            "balances": {r: rails.balance(r, agent["wallet_address"]) for r in rails.RAILS},
            "spent_today_usdc": spent_today,
            "remaining_today_usdc": round(max(0.0, mandate.daily_budget_usdc - spent_today), 2),
            "mandate": mandate.as_dict(), "status": agent["status"]}


class MandateIn(BaseModel):
    daily_budget_usdc: float = Field(gt=0, le=10_000)
    cap_per_purchase_usdc: float = Field(gt=0, le=10_000)
    approval_threshold_usdc: float = Field(gt=0, le=10_000)
    passkey_threshold_usdc: float = Field(gt=0, le=10_000)
    allowed_categories: list[str] = Field(default_factory=lambda: ["data"])
    allowed_rails: list[str] = Field(default_factory=lambda: list(rails.RAILS))
    expires_at: Optional[str] = None


@router.put("/agents/{agent_id}/mandate", dependencies=[Depends(bank_owner)])
def set_mandate(agent_id: str, body: MandateIn) -> dict:
    get_agent(agent_id)
    mandate = mandates.Mandate(**body.model_dump())
    problems = mandate.validate()
    if problems:
        raise HTTPException(422, "; ".join(problems))
    current = bdb.one("SELECT mandate_hash FROM bank_mandates WHERE agent_id = ?", (agent_id,))
    if current and current["mandate_hash"] == mandate.hash():
        return {"agent_id": agent_id, "mandate": mandate.as_dict(), "mandate_hash": mandate.hash(), "registry_tx": None,
                "unchanged": True}
    mandate_hash = mandates.save(agent_id, mandate)
    try:
        tx = registry.update_mandate(agent_id, mandate_hash)
    except chain.ChainError:
        tx = None
    try:
        from bank import caps
        cap_txs = caps.sync(agent_id, get_agent(agent_id)["wallet_address"], mandate.daily_budget_usdc)
    except chain.ChainError:
        cap_txs = []
    log_event(None, "bank", "mandate_set",
              f"Mandate of {agent_id}: {mandate.daily_budget_usdc:.2f}/day, cap {mandate.cap_per_purchase_usdc:.2f}, "
              f"approval above {mandate.approval_threshold_usdc:.2f}",
              {"agent_id": agent_id, "mandate": mandate.as_dict(), "mandate_hash": mandate_hash, "tx_hash": tx,
               "onchain_cap_txs": cap_txs})
    return {"agent_id": agent_id, "mandate": mandate.as_dict(), "mandate_hash": mandate_hash, "registry_tx": tx,
            "onchain_cap_txs": cap_txs}


class TopupIn(BaseModel):
    agent_id: str
    amount: float = Field(gt=0, le=1_000)
    rail: Literal["usdc_base", "dcny_base"] = "usdc_base"


@router.post("/customers/{customer_id}/topup", dependencies=[Depends(bank_owner)])
def topup(customer_id: str, body: TopupIn) -> dict:
    """Moves money from the (simulated) current account to the agent wallet, as real tokens on-chain."""
    customer = get_customer(customer_id)
    agent = get_agent(body.agent_id)
    if agent["customer_id"] != customer_id:
        raise HTTPException(403, "agent belongs to another customer")
    amount_usdc = body.amount if body.rail == "usdc_base" else round(body.amount / rails.fx_cny_per_usdc(), 6)
    if account_balance(customer_id) < amount_usdc:
        raise HTTPException(409, "insufficient current account balance")
    if not rails.available(body.rail):
        raise HTTPException(503, f"{body.rail} is not deployed on {chain.network()} yet")
    atomic = int(round(body.amount * 1_000_000))
    try:
        if body.rail == "usdc_base":
            treasury = wallets.operating_account("treasury")
            if treasury is None:
                raise HTTPException(503, "BANK_TREASURY_PRIVATE_KEY is not configured")
            tx = chain.send_with(treasury, "USDC", "transfer", agent["wallet_address"], atomic,
                                 purpose=f"topup usdc {body.agent_id}")
        else:
            tx = chain.send("DCNYToken", "mint", agent["wallet_address"], atomic, purpose=f"topup dcny {body.agent_id}")
    except chain.ChainError as e:
        raise HTTPException(502, str(e))
    bdb.run("INSERT INTO bank_accounts (customer_id, ts, kind, amount, rail, agent_id, tx_hash, note) "
            "VALUES (?,?,?,?,?,?,?,?)", (customer_id, db.now_iso(), "topup", -amount_usdc, body.rail, body.agent_id,
                                         tx, f"to agent wallet {agent['wallet_address']}"))
    log_event(None, "bank", "topup_done", f"Top-up of {body.amount:.2f} {'USDC' if body.rail == 'usdc_base' else 'dCNY'}"
              f" to {body.agent_id}", {"agent_id": body.agent_id, "amount": body.amount, "rail": body.rail,
                                       "tx_hash": tx, "chain": chain.network()})
    return {"tx_hash": tx, "explorer": chain.explorer_tx(tx), "account_balance": account_balance(customer_id),
            "new_balance": rails.balance(body.rail, agent["wallet_address"])}


class WithdrawIn(BaseModel):
    agent_id: str
    amount: float = Field(gt=0, le=1_000)
    rail: Literal["usdc_base", "dcny_base"] = "usdc_base"


@router.post("/customers/{customer_id}/withdraw", dependencies=[Depends(bank_owner)])
def withdraw(customer_id: str, body: WithdrawIn) -> dict:
    """Back from the agent wallet to the current account: dCNY is burned (deposit redeemed), USDC returns to the
    bank treasury. Both on-chain, gas paid by the relayer."""
    get_customer(customer_id)
    agent = get_agent(body.agent_id)
    if agent["customer_id"] != customer_id:
        raise HTTPException(403, "agent belongs to another customer")
    atomic = int(round(body.amount * 1_000_000))
    try:
        if body.rail == "dcny_base":
            tx = chain.send("DCNYToken", "burn", agent["wallet_address"], atomic, purpose=f"withdraw dcny {body.agent_id}")
        else:
            treasury = wallets.operating_account("treasury")
            if treasury is None:
                raise HTTPException(503, "BANK_TREASURY_PRIVATE_KEY is not configured")
            tx = rails.transfer_from_custody(agent["wallet_address"], "usdc_base", treasury.address, atomic,
                                            purpose=f"withdraw usdc {body.agent_id}")
    except chain.ChainError as e:
        raise HTTPException(502, str(e))
    amount_usdc = body.amount if body.rail == "usdc_base" else round(body.amount / rails.fx_cny_per_usdc(), 6)
    bdb.run("INSERT INTO bank_accounts (customer_id, ts, kind, amount, rail, agent_id, tx_hash, note) "
            "VALUES (?,?,?,?,?,?,?,?)", (customer_id, db.now_iso(), "withdraw", amount_usdc, body.rail, body.agent_id,
                                         tx, f"from agent wallet {agent['wallet_address']}"))
    log_event(None, "bank", "withdraw_done", f"Withdrawal of {body.amount:.2f} from {body.agent_id}",
              {"agent_id": body.agent_id, "amount": body.amount, "rail": body.rail, "tx_hash": tx,
               "chain": chain.network()})
    return {"tx_hash": tx, "explorer": chain.explorer_tx(tx), "account_balance": account_balance(customer_id)}


@router.post("/audit/anchor", dependencies=[Depends(bank_owner)])
def anchor_audit() -> dict:
    """Writes the head of the SHA-256 audit chain to the AuditAnchor contract."""
    from shared import audit_chain
    with db.connect() as conn:
        result = audit_chain.verify(conn)
    if not result["ok"]:
        raise HTTPException(409, f"audit chain is broken, not anchoring: {result['problems'][:3]}")
    head = result["head"].removeprefix("0x")
    try:
        tx = chain.send("AuditAnchor", "anchor", bytes.fromhex(head.rjust(64, "0")[:64]), result["checked"],
                        purpose=f"anchor audit {result['checked']}")
    except (chain.ChainError, KeyError) as e:
        raise HTTPException(503, f"anchoring unavailable: {e}")
    log_event(None, "bank", "audit_anchored", f"Audit chain head anchored on-chain ({result['checked']} events)",
              {"head": result["head"], "length": result["checked"], "tx_hash": tx, "chain": chain.network()})
    return {"head": result["head"], "length": result["checked"], "tx_hash": tx, "explorer": chain.explorer_tx(tx)}


# ---------------------------------------------------------------- payments

class AuthorizeIn(BaseModel):
    agent_id: str
    seller_id: Optional[str] = "velstrand"
    offer: dict[str, Any]
    rail: Literal["usdc_base", "dcny_base"] = "usdc_base"
    settlement: Literal["x402", "contract"] = "x402"
    payment_required: Optional[str] = Field(default=None, description="raw PAYMENT-REQUIRED header of the 402")
    justification: str = Field(default="", max_length=500)
    category: str = "data"


def _block(payment_id: str, reason_code: str, reason: str, checks: list, agent_id: str, offer_id: str) -> dict:
    bdb.run("UPDATE bank_payments SET status = 'blocked', reason = ?, checks_json = ? WHERE payment_id = ?",
            (reason, bdb.dumps(checks), payment_id))
    log_event(None, "bank", "payment_blocked", f"Payment refused: {reason}",
              {"agent_id": agent_id, "offer_id": offer_id, "reason_code": reason_code, "checks": checks})
    return {"status": "blocked", "payment_id": payment_id, "reason_code": reason_code, "reason": reason,
            "checks": checks}


def split_amounts(payment: dict[str, Any], offer: dict[str, Any]) -> tuple[list[str], list[int]]:
    """Payees and atomic amounts of a contract settlement: the offer's split, else the seller's split at the bank,
    else everything to payTo. Rounding leftovers go to the first payee, so the sum is exact."""
    parties = [p for p in (offer.get("split") or []) if p.get("address")]
    if not parties and payment.get("seller_id"):
        row = bdb.one("SELECT parties_json FROM bank_seller_splits WHERE seller_id = ?", (payment["seller_id"],))
        parties = row["parties"] if row else []
    if not parties:
        parties = [{"party": "seller", "address": payment["pay_to"], "pct": 100}]
    total = int(round(float(payment["amount"]) * 1_000_000))
    amounts = [total * float(p["pct"]) // 100 for p in parties]
    amounts = [int(a) for a in amounts]
    amounts[0] += total - sum(amounts)
    return [p["address"] for p in parties], amounts


def _settle_contract(payment: dict[str, Any], agent: dict[str, Any], offer: dict[str, Any]) -> dict:
    if not chain.deployed("DoubloonSettlement") or (payment["rail"] == "dcny_base" and not chain.deployed("DCNYToken")):
        return _block(payment["payment_id"], "rail_unavailable",
                      f"the settlement contract is not deployed on {chain.network()} yet", [], agent["agent_id"],
                      payment["offer_id"])
    payees, amounts = split_amounts(payment, offer)
    log_event(None, "bank", "settlement_submitted",
              f"Bank relayer settles {payment['amount']:.2f} {'dCNY' if payment['rail'] == 'dcny_base' else 'USDC'} "
              f"for {payment['offer_id']} to {len(payees)} payee(s) in one transaction",
              {"payment_id": payment["payment_id"], "offer_id": payment["offer_id"], "rail": payment["rail"],
               "payees": payees, "amounts": [a / 1_000_000 for a in amounts]})
    try:
        tx = rails.settle_through_contract(agent["wallet_address"], payment["rail"], payees, amounts, payment["offer_id"])
    except chain.ChainError as e:
        bdb.run("UPDATE bank_payments SET status = 'failed', reason = ? WHERE payment_id = ?",
                (str(e)[:300], payment["payment_id"]))
        raise HTTPException(502, f"settlement failed: {e}")
    bdb.run("UPDATE bank_payments SET status = 'settled', tx_hash = ? WHERE payment_id = ?", (tx, payment["payment_id"]))
    log_event(None, "bank", "settlement_confirmed", f"Payment {payment['payment_id']} settled on-chain, split paid",
              {"payment_id": payment["payment_id"], "offer_id": payment["offer_id"], "rail": payment["rail"],
               "tx_hash": tx, "chain": chain.network(), "payees": payees,
               "amounts": [a / 1_000_000 for a in amounts]})
    return {"status": "settled", "payment_id": payment["payment_id"], "tx_hash": tx, "explorer": chain.explorer_tx(tx),
            "payees": payees, "amounts": [a / 1_000_000 for a in amounts]}


def _sign(payment: dict[str, Any], agent: dict[str, Any], payment_required: Optional[str],
          offer: Optional[dict[str, Any]] = None) -> dict:
    if payment["settlement"] == "contract":
        if offer is None:
            approval = approvals.get(payment["approval_id"]) if payment.get("approval_id") else None
            offer = approval["offer"] if approval else {}
        return _settle_contract(payment, agent, offer)
    required, problems = rails.check_x402_terms(payment_required or "", payment["amount_usdc"], payment["pay_to"])
    if problems:
        return _block(payment["payment_id"], "payment_terms", "; ".join(problems), [], agent["agent_id"],
                      payment["offer_id"])
    header, summary = rails.sign_x402(agent["wallet_address"], required, mandates.get(agent["agent_id"]).cap_per_purchase_usdc)
    bdb.run("UPDATE bank_payments SET status = 'signed', signature = ? WHERE payment_id = ?", (header, payment["payment_id"]))
    log_event(None, "bank", "payment_signed",
              f"Bank signed {payment['amount_usdc']:.2f} USDC for {payment['offer_id']} with the custodial key",
              {"agent_id": agent["agent_id"], "offer_id": payment["offer_id"], "payment_id": payment["payment_id"],
               "rail": payment["rail"], **summary})
    return {"status": "signed", "payment_id": payment["payment_id"], "payment_signature": header}


@router.post("/payments/authorize")
def authorize(body: AuthorizeIn, who: Caller = Depends(caller)) -> dict:
    require_agent_access(who, body.agent_id)
    agent = get_agent(body.agent_id)
    customer = get_customer(agent["customer_id"])
    offer = body.offer
    split_parties = [p for p in (offer.get("split") or []) if p.get("address")]
    if body.rail == "dcny_base" or (len(split_parties) > 1 and chain.deployed("DoubloonSettlement")):
        # dCNY always settles through DoubloonSettlement; a USDC split does when the contract is deployed, and
        # otherwise pays the seller directly through x402 (the split is then done by the seller's treasury).
        body.settlement = "contract"
    offer_id = str(offer.get("offer_id") or "")
    if not offer_id:
        raise HTTPException(422, "offer.offer_id is required")
    amount_usdc = float(offer.get("price_usdc") or 0)
    seller = compliance.seller_info(body.seller_id)
    pay_to = offer.get("pay_to") or (seller or {}).get("wallet_address")

    existing = bdb.one("SELECT * FROM bank_payments WHERE agent_id = ? AND offer_id = ?", (body.agent_id, offer_id))
    if existing and existing["status"] == "signed" and existing.get("signature"):
        # Same agent, same offer: the answer was lost, give back the same authorization (never a second one).
        return {"status": "signed", "payment_id": existing["payment_id"], "payment_signature": existing["signature"],
                "repeated": True}
    if existing and existing["status"] in ("signed", "settled"):
        raise HTTPException(409, f"offer {offer_id} was already {existing['status']} for this agent")
    if existing and existing["status"] == "approval_required":
        approval = approvals.get(existing["approval_id"])
        if approval and approval["status"] == "pending":
            return {"status": "approval_required", "approval_id": approval["approval_id"],
                    "requires_passkey": approval["requires_passkey"]}
        if approval and approval["status"] == "approved":
            return _sign(existing, agent, body.payment_required, approval["offer"])
    if existing:
        bdb.run("DELETE FROM bank_payments WHERE payment_id = ?", (existing["payment_id"],))

    payment_id = bdb.new_id("pay")
    bdb.run("INSERT INTO bank_payments (payment_id, agent_id, customer_id, seller_id, offer_id, content_ids_json, "
            "amount, amount_usdc, rail, settlement, status, category, pay_to, ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (payment_id, body.agent_id, agent["customer_id"], body.seller_id, offer_id,
             bdb.dumps(offer.get("content_ids") or []), rails.amount_in_rail(amount_usdc, body.rail), amount_usdc,
             body.rail, body.settlement, "authorized", body.category, pay_to, db.now_iso()))
    log_event(None, "bank", "payment_authorization_requested",
              f"{agent['label']} asks the bank to pay {amount_usdc:.2f} USDC for {offer_id}",
              {"agent_id": body.agent_id, "offer_id": offer_id, "seller_id": body.seller_id, "rail": body.rail,
               "amount_usdc": amount_usdc, "justification": body.justification})

    if agent["status"] != "active" or registry.is_active(body.agent_id) is False:
        return _block(payment_id, "agent_inactive", "agent is revoked", [], body.agent_id, offer_id)
    mandate = mandates.get(body.agent_id)
    verdict = mandates.evaluate(mandate, body.agent_id, amount_usdc, body.rail, body.category)
    log_event(None, "bank", "mandate_checked", f"Mandate: {verdict.reason}",
              {"agent_id": body.agent_id, "offer_id": offer_id, "ok": verdict.ok, "checks": verdict.checks})
    if not verdict.ok:
        return _block(payment_id, "mandate", verdict.reason, verdict.checks, body.agent_id, offer_id)
    result = compliance.evaluate(customer, agent["wallet_address"], body.seller_id, {**offer, "pay_to": pay_to},
                                 body.category)
    log_event(None, "bank", "compliance_checked", f"Compliance: {result['reason']}",
              {"agent_id": body.agent_id, "offer_id": offer_id, "ok": result["allowed"], "checks": result["checks"]})
    if not result["allowed"]:
        return _block(payment_id, result["reason_code"], result["reason"], result["checks"], body.agent_id, offer_id)
    if not rails.available(body.rail):
        return _block(payment_id, "rail_unavailable", f"{body.rail} is not deployed yet", [], body.agent_id, offer_id)

    payment = bdb.one("SELECT * FROM bank_payments WHERE payment_id = ?", (payment_id,))
    bdb.run("UPDATE bank_payments SET checks_json = ? WHERE payment_id = ?",
            (bdb.dumps(verdict.checks + result["checks"]), payment_id))
    if verdict.needs_approval:
        approval = approvals.create(payment, {**offer, "pay_to": pay_to, "seller_id": body.seller_id},
                                    body.justification, verdict.requires_passkey)
        bdb.run("UPDATE bank_payments SET status = 'approval_required', approval_id = ? WHERE payment_id = ?",
                (approval["approval_id"], payment_id))
        return {"status": "approval_required", "approval_id": approval["approval_id"],
                "requires_passkey": verdict.requires_passkey, "reason": verdict.reason}
    return _sign(payment, agent, body.payment_required, {**offer, "pay_to": pay_to})


@router.post("/payments/{payment_id}/settled")
def mark_settled(payment_id: str, tx_hash: str = Body(..., embed=True), who: Caller = Depends(caller)) -> dict:
    """The buyer reports the settlement transaction of an x402 payment, so the spending ledger shows it.
    The hash is informative: budgets already counted the payment when the bank signed it."""
    payment = bdb.one("SELECT * FROM bank_payments WHERE payment_id = ?", (payment_id,))
    if not payment:
        raise HTTPException(404, "unknown payment")
    require_agent_access(who, payment["agent_id"])
    if payment["status"] != "signed":
        raise HTTPException(409, f"payment is {payment['status']}")
    bdb.run("UPDATE bank_payments SET status = 'settled', tx_hash = ? WHERE payment_id = ?", (tx_hash, payment_id))
    log_event(None, "bank", "settlement_confirmed", f"Payment {payment_id} settled on-chain",
              {"payment_id": payment_id, "offer_id": payment["offer_id"], "rail": payment["rail"], "tx_hash": tx_hash,
               "chain": chain.network(), "amount": payment["amount"]})
    return {"payment_id": payment_id, "status": "settled", "explorer": chain.explorer_tx(tx_hash)}


@router.get("/agents/{agent_id}/spending")
def spending(agent_id: str, who: Caller = Depends(caller)) -> dict:
    require_agent_access(who, agent_id)
    get_agent(agent_id)
    rows = bdb.all_rows("SELECT payment_id, ts, seller_id, offer_id, content_ids_json, amount, amount_usdc, rail, "
                        "settlement, status, category, tx_hash, approval_id, reason FROM bank_payments "
                        "WHERE agent_id = ? ORDER BY ts DESC", (agent_id,))
    for r in rows:
        r["explorer"] = chain.explorer_tx(r["tx_hash"]) if r.get("tx_hash") else None
    return {"agent_id": agent_id, "payments": rows}


# ---------------------------------------------------------------- approvals

@router.get("/approvals", dependencies=[Depends(bank_owner)])
def list_approvals(customer_id: str) -> dict:
    return {"approvals": approvals.pending(customer_id)}


@router.get("/approvals/{approval_id}")
def read_approval(approval_id: str, payment_required: Optional[str] = None, who: Caller = Depends(caller)) -> dict:
    """Status of an approval. Once approved, the agent gets its payment signed here (pass the 402 header)."""
    approval = approvals.get(approval_id)
    if approval is None:
        raise HTTPException(404, "unknown approval")
    require_agent_access(who, approval["agent_id"])
    out = {"approval_id": approval_id, "status": approval["status"], "channel": approval.get("channel"),
           "requires_passkey": approval["requires_passkey"], "amount_usdc": approval["amount_usdc"],
           "rail": approval["rail"], "seller_id": approval.get("seller_id"), "justification": approval["justification"],
           "offer": {k: approval["offer"].get(k) for k in (
               "offer_id", "scope", "price_usdc", "content_ids", "seller_id", "granularity", "floor_usdc",
               "reference_usdc", "ceiling_usdc", "adjustments", "pay_to", "license")},
           "seller_name": (compliance.seller_info(approval.get("seller_id")) or {}).get("name") or approval.get("seller_id"),
           "created_at": approval["created_at"], "expires_at": approval["expires_at"]}
    if approval["status"] == "approved":
        payment = bdb.one("SELECT * FROM bank_payments WHERE payment_id = ?", (approval["payment_id"],))
        if payment and payment["status"] == "approval_required" and (payment_required or payment["settlement"] == "contract"):
            out["payment"] = _sign(payment, get_agent(approval["agent_id"]), payment_required, approval["offer"])
        elif payment and payment["status"] in ("signed", "settled"):
            out["payment"] = {"status": payment["status"], "payment_id": payment["payment_id"],
                              "payment_signature": payment.get("signature"), "tx_hash": payment.get("tx_hash")}
    return out


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    channel: Literal["assistant_elicitation", "approval_link", "passkey"] = "approval_link"
    assertion: Optional[dict[str, Any]] = None
    note: str = Field(default="", max_length=300)


@router.post("/approvals/{approval_id}")
def decide_approval(approval_id: str, body: DecisionIn, request: Request, who: Caller = Depends(caller)) -> dict:
    approval = approvals.get(approval_id)
    if approval is None:
        raise HTTPException(404, "unknown approval")
    require_agent_access(who, approval["agent_id"])
    try:
        decided = approvals.decide(approval_id, body.decision, body.channel, by_connector=who.kind == "connector",
                                   assertion=body.assertion, note=body.note)
    except approvals.ApprovalError as e:
        raise HTTPException(e.status, e.reason)
    if decided["status"] == "rejected":
        bdb.run("UPDATE bank_payments SET status = 'blocked', reason = 'rejected by the owner' WHERE payment_id = ?",
                (decided["payment_id"],))
    return {"approval_id": approval_id, "status": decided["status"], "channel": decided["channel"]}


@router.post("/approvals/{approval_id}/options", dependencies=[Depends(bank_owner)])
def approval_passkey_options(approval_id: str) -> dict:
    approval = approvals.get(approval_id)
    if approval is None or approval["status"] != "pending":
        raise HTTPException(404, "no pending approval with this id")
    try:
        return approvals.passkey_options(approval)
    except approvals.ApprovalError as e:
        raise HTTPException(e.status, e.reason)


@router.post("/customers/{customer_id}/passkeys/register/options", dependencies=[Depends(bank_owner)])
def passkey_registration_options(customer_id: str) -> dict:
    return approvals.registration_options(get_customer(customer_id))


@router.post("/customers/{customer_id}/passkeys/register", dependencies=[Depends(bank_owner)])
def passkey_register(customer_id: str, credential: dict[str, Any] = Body(...)) -> dict:
    get_customer(customer_id)
    try:
        return {"credential_id": approvals.register(customer_id, credential)}
    except approvals.ApprovalError as e:
        raise HTTPException(e.status, e.reason)


# ---------------------------------------------------------------- sellers (payouts and revenue split)

class SellerIn(BaseModel):
    customer_id: str
    seller_id: str = Field(pattern=r"^[a-z0-9_]{2,32}$")


@router.post("/sellers", dependencies=[Depends(bank_owner)])
def create_seller(body: SellerIn) -> dict:
    """Opens the seller's payout wallet (real, custodial). Idempotent per seller_id."""
    customer = get_customer(body.customer_id)
    if customer["kyc_status"] != "verified":
        raise HTTPException(409, f"seller customer KYC/KYB status is {customer['kyc_status']}")
    existing = bdb.one("SELECT address, owner_id FROM bank_wallets WHERE owner_kind = 'seller' AND owner_id = ?",
                       (body.seller_id,))
    address = existing["address"] if existing else wallets.create_wallet("seller", body.seller_id)
    if not bdb.one("SELECT 1 AS ok FROM bank_seller_splits WHERE seller_id = ?", (body.seller_id,)):
        bdb.run("INSERT INTO bank_seller_splits (seller_id, parties_json, updated_at) VALUES (?,?,?)",
                (body.seller_id, bdb.dumps([{"party": "seller", "address": address, "pct": 100}]), db.now_iso()))
    return {"seller_id": body.seller_id, "customer_id": body.customer_id, "wallet_address": address,
            "kyb_status": customer["kyc_status"], "institution": BANK_NAME}


class SplitParty(BaseModel):
    party: str = Field(min_length=1, max_length=40)
    address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    pct: float = Field(gt=0, le=100)


@router.put("/sellers/{seller_id}/split", dependencies=[Depends(bank_owner)])
def set_split(seller_id: str, parties: list[SplitParty] = Body(..., embed=True)) -> dict:
    if not bdb.one("SELECT 1 AS ok FROM bank_wallets WHERE owner_kind = 'seller' AND owner_id = ?", (seller_id,)):
        raise HTTPException(404, "unknown seller")
    if abs(sum(p.pct for p in parties) - 100) > 1e-6:
        raise HTTPException(422, "split percentages must sum to 100")
    bdb.run("UPDATE bank_seller_splits SET parties_json = ?, updated_at = ? WHERE seller_id = ?",
            (bdb.dumps([p.model_dump() for p in parties]), db.now_iso(), seller_id))
    return {"seller_id": seller_id, "split": [p.model_dump() for p in parties]}


@router.get("/sellers/{seller_id}/treasury", dependencies=[Depends(bank_owner)])
def treasury(seller_id: str) -> dict:
    wallet = bdb.one("SELECT address FROM bank_wallets WHERE owner_kind = 'seller' AND owner_id = ?", (seller_id,))
    if not wallet:
        raise HTTPException(404, "unknown seller")
    split = bdb.one("SELECT parties_json FROM bank_seller_splits WHERE seller_id = ?", (seller_id,))
    today = datetime.now(timezone.utc).date().isoformat()
    sales = bdb.all_rows("SELECT payment_id, ts, offer_id, amount, amount_usdc, rail, tx_hash FROM bank_payments "
                         "WHERE seller_id = ? AND status IN ('signed', 'settled') ORDER BY ts DESC", (seller_id,))
    payouts = bdb.all_rows("SELECT * FROM bank_payouts WHERE seller_id = ? ORDER BY id DESC", (seller_id,))
    return {"seller_id": seller_id, "wallet_address": wallet["address"],
            "balances": {r: rails.balance(r, wallet["address"]) for r in rails.RAILS},
            "revenue_today_usdc": round(sum(s["amount_usdc"] for s in sales if s["ts"] >= today), 2),
            "revenue_total_usdc": round(sum(s["amount_usdc"] for s in sales), 2),
            "split": split["parties"] if split else [], "sales": sales[:50], "payouts": payouts}


@router.get("/customers/{customer_id}/statement", dependencies=[Depends(bank_owner)])
def statement(customer_id: str, month: Optional[str] = None) -> dict:
    """Monthly statement: a netted summary per seller, category and rail. Every purchase was already settled;
    this is a summary, never a debt."""
    customer = get_customer(customer_id)
    month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    rows = bdb.all_rows("SELECT seller_id, category, rail, COUNT(*) AS purchases, SUM(amount) AS amount, "
                        "SUM(amount_usdc) AS amount_usdc FROM bank_payments WHERE customer_id = ? AND ts LIKE ? "
                        "AND status IN ('signed', 'settled') GROUP BY seller_id, category, rail ORDER BY amount_usdc DESC",
                        (customer_id, f"{month}%"))
    total = round(sum(r["amount_usdc"] or 0 for r in rows), 2)
    log_event(None, "bank", "statement_generated", f"Statement {month} of {customer['name']}: {total:.2f} USDC",
              {"customer_id": customer_id, "month": month, "total_usdc": total})
    return {"customer_id": customer_id, "name": customer["name"], "month": month, "lines": rows, "total_usdc": total,
            "note": "every purchase was settled when it was made; this statement is a summary"}


class PayoutIn(BaseModel):
    amount: float = Field(gt=0, le=10_000)
    rail: Literal["usdc_base", "dcny_base"] = "dcny_base"
    to_address: Optional[str] = Field(default=None, pattern=r"^0x[0-9a-fA-F]{40}$")


@router.post("/sellers/{seller_id}/payout", dependencies=[Depends(bank_owner)])
def payout(seller_id: str, body: PayoutIn) -> dict:
    """Pays the seller out of its custodial wallet: dCNY is redeemed into its current account (burn), USDC goes
    to the address it gives. On-chain, gas paid by the relayer."""
    wallet = bdb.one("SELECT address FROM bank_wallets WHERE owner_kind = 'seller' AND owner_id = ?", (seller_id,))
    if not wallet:
        raise HTTPException(404, "unknown seller")
    atomic = int(round(body.amount * 1_000_000))
    try:
        if body.rail == "dcny_base":
            tx = chain.send("DCNYToken", "burn", wallet["address"], atomic, purpose=f"payout dcny {seller_id}")
            to = "current account (dCNY redeemed)"
        else:
            if not body.to_address:
                raise HTTPException(422, "to_address is required for a USDC payout")
            tx = rails.transfer_from_custody(wallet["address"], "usdc_base", body.to_address, atomic,
                                            purpose=f"payout usdc {seller_id}")
            to = body.to_address
    except chain.ChainError as e:
        raise HTTPException(502, str(e))
    bdb.run("INSERT INTO bank_payouts (seller_id, amount, rail, to_address, tx_hash, ts) VALUES (?,?,?,?,?,?)",
            (seller_id, body.amount, body.rail, to, tx, db.now_iso()))
    log_event(None, "bank", "payout_done", f"Payout of {body.amount:.2f} to {seller_id}",
              {"seller_id": seller_id, "amount": body.amount, "rail": body.rail, "tx_hash": tx, "chain": chain.network()})
    return {"seller_id": seller_id, "tx_hash": tx, "explorer": chain.explorer_tx(tx), "to": to}


# ---------------------------------------------------------------- overview

@router.get("/overview", dependencies=[Depends(bank_owner)])
def overview() -> dict:
    per_customer = bdb.all_rows(
        "SELECT c.customer_id, c.name, c.kyc_status, COALESCE(SUM(CASE WHEN p.status IN ('signed','settled') "
        "THEN p.amount_usdc END), 0) AS spent_usdc, COUNT(p.payment_id) AS payments FROM bank_customers c "
        "LEFT JOIN bank_payments p ON p.customer_id = c.customer_id GROUP BY c.customer_id ORDER BY spent_usdc DESC")
    blocked = bdb.all_rows("SELECT payment_id, agent_id, seller_id, offer_id, amount_usdc, rail, reason, ts "
                           "FROM bank_payments WHERE status = 'blocked' ORDER BY ts DESC LIMIT 50")
    for b in blocked:
        b["reason_code"] = (b.get("reason") or "").split(":")[0] or None
    decided = bdb.all_rows("SELECT approval_id, agent_id, amount_usdc, status, channel, decided_at FROM bank_approvals "
                           "ORDER BY created_at DESC LIMIT 50")
    txs = bdb.all_rows("SELECT purpose, tx_hash, status, ts FROM bank_chain_txs ORDER BY id DESC LIMIT 50")
    from shared import audit_chain
    with db.connect() as conn:
        verified = audit_chain.verify(conn)
    anchor = bdb.one("SELECT tx_hash, ts FROM bank_chain_txs WHERE purpose LIKE 'anchor%' AND status = 'confirmed' "
                     "ORDER BY id DESC LIMIT 1")
    audit = {"head": verified["head"], "length": verified["checked"], "verified": verified["ok"],
             "problems": verified["problems"][:5], "last_anchor_tx": anchor["tx_hash"] if anchor else None,
             "last_anchor_at": anchor["ts"] if anchor else None}
    return {"institution": BANK_NAME, "network": chain.network(), "contracts": chain.addresses(), "audit": audit,
            "customers": per_customer, "blocked_payments": blocked, "approvals": decided, "chain_txs": txs,
            "generated_at": datetime.now(timezone.utc).isoformat()}
