"""Mandates: what an agent may spend, checked by the bank before every signature (CLAUDE.md 4.6).

Same rules as the buyer agent's guards (buyer-agent/agent.py: check_offer, check_velocity), now enforced
by the bank that holds the keys, so a compromised agent or connector cannot bypass them.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from bank import db as bdb
from bank.db import dumps

RAILS = ("usdc_base", "dcny_base")


def to_atomic(amount: float) -> int:
    return int(round(float(amount) * 1_000_000))


@dataclass
class Mandate:
    daily_budget_usdc: float = 5.00
    cap_per_purchase_usdc: float = 2.50
    approval_threshold_usdc: float = 1.00
    passkey_threshold_usdc: float = 5.00
    allowed_categories: list[str] = field(default_factory=lambda: ["data"])
    allowed_rails: list[str] = field(default_factory=lambda: list(RAILS))
    expires_at: str | None = None
    max_tx_per_hour: int = 20
    structuring_count: int = 3
    structuring_band: float = 0.8

    def validate(self) -> list[str]:
        problems = []
        if self.daily_budget_usdc <= 0 or self.cap_per_purchase_usdc <= 0:
            problems.append("budget and cap must be positive")
        if self.cap_per_purchase_usdc > self.daily_budget_usdc:
            problems.append("cap per purchase above the daily budget")
        if not 0 < self.approval_threshold_usdc <= self.passkey_threshold_usdc:
            problems.append("approval threshold must be positive and not above the passkey threshold")
        if not self.allowed_rails or any(r not in RAILS for r in self.allowed_rails):
            problems.append(f"rails must be among {RAILS}")
        return problems

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def hash(self) -> str:
        return "0x" + hashlib.sha256(dumps(self.as_dict()).encode()).hexdigest()


def get(agent_id: str) -> Mandate:
    row = bdb.one("SELECT mandate_json FROM bank_mandates WHERE agent_id = ?", (agent_id,))
    if not row:
        return Mandate()
    known = set(Mandate.__dataclass_fields__)
    return Mandate(**{k: v for k, v in row["mandate"].items() if k in known})


def save(agent_id: str, mandate: Mandate) -> str:
    from shared import db
    bdb.run("INSERT INTO bank_mandates (agent_id, mandate_json, mandate_hash, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(agent_id) DO UPDATE SET mandate_json = excluded.mandate_json, "
            "mandate_hash = excluded.mandate_hash, updated_at = excluded.updated_at",
            (agent_id, dumps(mandate.as_dict()), mandate.hash(), db.now_iso()))
    return mandate.hash()


def spent(agent_id: str, within: timedelta) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - within).isoformat()
    return bdb.all_rows("SELECT amount_usdc, ts FROM bank_payments WHERE agent_id = ? AND ts >= ? "
                        "AND status IN ('signed', 'settled')", (agent_id, since))


@dataclass
class Verdict:
    ok: bool
    needs_approval: bool
    requires_passkey: bool
    reason: str
    checks: list[dict[str, Any]]


def evaluate(mandate: Mandate, agent_id: str, amount_usdc: float, rail: str, category: str = "data") -> Verdict:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> bool:
        checks.append({"name": name, "ok": ok, "detail": detail})
        return ok

    day = spent(agent_id, timedelta(days=1))
    hour = [p for p in day if p["ts"] >= (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()]
    spent_day = sum(p["amount_usdc"] for p in day)

    ok = add("positive_amount", amount_usdc > 0, f"{amount_usdc:.2f} USDC")
    if mandate.expires_at:
        ok &= add("not_expired", mandate.expires_at > datetime.now(timezone.utc).isoformat(),
                  f"mandate valid until {mandate.expires_at}")
    ok &= add("rail_allowed", rail in mandate.allowed_rails, f"{rail} in {mandate.allowed_rails}")
    ok &= add("category_allowed", category in mandate.allowed_categories, f"{category} in {mandate.allowed_categories}")
    ok &= add("cap_per_purchase", to_atomic(amount_usdc) <= to_atomic(mandate.cap_per_purchase_usdc),
              f"{amount_usdc:.2f} ≤ cap {mandate.cap_per_purchase_usdc:.2f}")
    ok &= add("daily_budget", to_atomic(spent_day + amount_usdc) <= to_atomic(mandate.daily_budget_usdc),
              f"{spent_day:.2f} spent today + {amount_usdc:.2f} ≤ {mandate.daily_budget_usdc:.2f}")
    ok &= add("velocity", len(hour) < mandate.max_tx_per_hour, f"{len(hour)} purchases in the last hour")

    needs_approval = to_atomic(amount_usdc) > to_atomic(mandate.approval_threshold_usdc)
    requires_passkey = to_atomic(amount_usdc) > to_atomic(mandate.passkey_threshold_usdc)

    def near(p: float) -> bool:
        return mandate.structuring_band * mandate.approval_threshold_usdc <= p <= mandate.approval_threshold_usdc

    if not needs_approval and near(amount_usdc):
        count = 1 + sum(1 for p in day if near(p["amount_usdc"]))
        if count >= mandate.structuring_count:
            needs_approval = True
            add("structuring", True, f"{count} purchases in 24 h just under the approval threshold: owner approval")

    if not ok:
        failed = next(c for c in checks if not c["ok"])
        return Verdict(False, False, False, f"{failed['name']}: {failed['detail']}", checks)
    if requires_passkey:
        reason = f"{amount_usdc:.2f} above the passkey threshold {mandate.passkey_threshold_usdc:.2f}"
    elif needs_approval:
        reason = f"{amount_usdc:.2f} needs the owner's approval"
    else:
        reason = "within the mandate"
    return Verdict(True, needs_approval, requires_passkey, reason, checks)
