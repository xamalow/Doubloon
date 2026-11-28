"""Human approvals (CLAUDE.md 4.6.3). The human approves where they already are: in their AI assistant.

- Above the mandate's approval threshold, up to its passkey threshold: the MCP connector asks the human
  through the AI assistant's own confirmation UI (MCP elicitation) and posts the answer with its connector
  token (channel "assistant_elicitation"), or the human clicks the approval link the assistant shows.
- Above the passkey threshold: only a WebAuthn assertion over this exact payment counts.

The model can never approve by itself: the connector exposes no approve tool to it, and a connector token
cannot approve anything that requires a passkey.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

from bank import BANK_NAME
from bank import db as bdb
from shared import db
from shared.events import log_event

CHANNELS = ("assistant_elicitation", "approval_link", "passkey")
CHALLENGE_TTL = 300


class ApprovalError(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def ttl_seconds() -> int:
    return int(os.getenv("BANK_APPROVAL_TTL_SECONDS", "900"))


def rp_id() -> str:
    return os.getenv("WEBAUTHN_RP_ID", "localhost")


def origin() -> str:
    return os.getenv("WEBAUTHN_ORIGIN", "http://localhost:3001")


def create(payment: dict[str, Any], offer: dict[str, Any], justification: str, requires_passkey: bool) -> dict:
    approval_id = bdb.new_id("apr")
    bdb.run("INSERT INTO bank_approvals (approval_id, payment_id, customer_id, agent_id, amount_usdc, rail, seller_id, "
            "offer_json, justification, requires_passkey, status, created_at, expires_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (approval_id, payment["payment_id"], payment["customer_id"], payment["agent_id"], payment["amount_usdc"],
             payment["rail"], payment.get("seller_id"), bdb.dumps(offer), justification[:500], int(requires_passkey),
             "pending", db.now_iso(), db.iso_in(ttl_seconds())))
    approval = get(approval_id)
    log_event(None, "bank", "approval_requested",
              f"Owner approval needed for {payment['amount_usdc']:.2f} USDC"
              + (" (passkey required)" if requires_passkey else " (in the AI assistant)"),
              {"approval_id": approval_id, "agent_id": payment["agent_id"], "offer_id": payment["offer_id"],
               "seller_id": payment.get("seller_id"), "amount": payment["amount"], "rail": payment["rail"],
               "justification": justification[:500], "requires_passkey": requires_passkey})
    return approval


def get(approval_id: str) -> dict[str, Any] | None:
    row = bdb.one("SELECT * FROM bank_approvals WHERE approval_id = ?", (approval_id,))
    if row and row["status"] == "pending" and row["expires_at"] < db.now_iso():
        bdb.run("UPDATE bank_approvals SET status = 'expired' WHERE approval_id = ?", (approval_id,))
        row["status"] = "expired"
    if row:
        row["offer"] = row.pop("offer", row.get("offer"))
        row["requires_passkey"] = bool(row["requires_passkey"])
    return row


def pending(customer_id: str) -> list[dict[str, Any]]:
    rows = bdb.all_rows("SELECT approval_id FROM bank_approvals WHERE customer_id = ? AND status = 'pending' "
                        "ORDER BY created_at", (customer_id,))
    return [a for a in (get(r["approval_id"]) for r in rows) if a and a["status"] == "pending"]


def _terms_hash(approval: dict[str, Any]) -> bytes:
    offer = approval["offer"]
    terms = json.dumps([approval["approval_id"], offer.get("offer_id"), approval["amount_usdc"], approval["rail"],
                        offer.get("pay_to") or "", offer.get("seller_id") or ""], separators=(",", ":"))
    return hashlib.sha256(terms.encode()).digest()


def _store_challenge(challenge: bytes, customer_id: str, purpose: str) -> None:
    bdb.run("INSERT INTO bank_webauthn_challenges (challenge, customer_id, purpose, expires_at) VALUES (?,?,?,?)",
            (bytes_to_base64url(challenge), customer_id, purpose, db.iso_in(CHALLENGE_TTL)))


def _consume_challenge(challenge_b64: str, customer_id: str, purpose: str) -> bytes:
    row = bdb.one("SELECT * FROM bank_webauthn_challenges WHERE challenge = ?", (challenge_b64,))
    if not row or row["used"] or row["customer_id"] != customer_id or row["purpose"] != purpose \
            or row["expires_at"] < db.now_iso():
        raise ApprovalError(400, "unknown, used or expired passkey challenge")
    bdb.run("UPDATE bank_webauthn_challenges SET used = 1 WHERE challenge = ?", (challenge_b64,))
    return base64url_to_bytes(challenge_b64)


def _client_challenge(credential: dict[str, Any]) -> str:
    client_data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
    return client_data["challenge"]


# ---------------------------------------------------------------- passkey registration

def registration_options(customer: dict[str, Any]) -> dict[str, Any]:
    existing = bdb.all_rows("SELECT credential_id FROM bank_passkeys WHERE customer_id = ?", (customer["customer_id"],))
    options = generate_registration_options(
        rp_id=rp_id(), rp_name=BANK_NAME, user_name=customer["name"], user_id=customer["customer_id"].encode(),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"])) for r in existing])
    _store_challenge(options.challenge, customer["customer_id"], "register")
    return json.loads(options_to_json(options))


def register(customer_id: str, credential: dict[str, Any]) -> str:
    expected = _consume_challenge(_client_challenge(credential), customer_id, "register")
    try:
        verified = verify_registration_response(credential=credential, expected_challenge=expected,
                                                expected_rp_id=rp_id(), expected_origin=origin())
    except Exception as e:
        raise ApprovalError(400, f"passkey registration refused ({type(e).__name__})")
    credential_id = bytes_to_base64url(verified.credential_id)
    bdb.run("INSERT INTO bank_passkeys (credential_id, customer_id, public_key, sign_count, created_at) "
            "VALUES (?,?,?,?,?)", (credential_id, customer_id, bytes_to_base64url(verified.credential_public_key),
                                   verified.sign_count, db.now_iso()))
    log_event(None, "bank", "passkey_registered", "Passkey registered for the owner",
              {"customer_id": customer_id, "credential_id": credential_id[:12] + "…"})
    return credential_id


# ---------------------------------------------------------------- deciding

def passkey_options(approval: dict[str, Any]) -> dict[str, Any]:
    keys = bdb.all_rows("SELECT credential_id FROM bank_passkeys WHERE customer_id = ?", (approval["customer_id"],))
    if not keys:
        raise ApprovalError(409, "the owner has no passkey registered")
    challenge = hashlib.sha256(_terms_hash(approval) + secrets.token_bytes(16)).digest()
    options = generate_authentication_options(
        rp_id=rp_id(), challenge=challenge, user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(k["credential_id"])) for k in keys])
    _store_challenge(challenge, approval["customer_id"], f"approve:{approval['approval_id']}")
    return {**json.loads(options_to_json(options)), "terms": {
        "approval_id": approval["approval_id"], "amount_usdc": approval["amount_usdc"], "rail": approval["rail"],
        "seller_id": approval.get("seller_id"), "offer_id": approval["offer"].get("offer_id")}}


def _verify_passkey(approval: dict[str, Any], credential: dict[str, Any]) -> None:
    expected = _consume_challenge(_client_challenge(credential), approval["customer_id"],
                                  f"approve:{approval['approval_id']}")
    key = bdb.one("SELECT * FROM bank_passkeys WHERE credential_id = ? AND customer_id = ?",
                  (credential.get("id") or credential.get("rawId"), approval["customer_id"]))
    if not key:
        raise ApprovalError(403, "this passkey does not belong to the owner")
    try:
        verified = verify_authentication_response(
            credential=credential, expected_challenge=expected, expected_rp_id=rp_id(), expected_origin=origin(),
            credential_public_key=base64url_to_bytes(key["public_key"]),
            credential_current_sign_count=key["sign_count"], require_user_verification=True)
    except Exception as e:
        raise ApprovalError(403, f"passkey assertion refused ({type(e).__name__})")
    bdb.run("UPDATE bank_passkeys SET sign_count = ? WHERE credential_id = ?",
            (verified.new_sign_count, key["credential_id"]))


def decide(approval_id: str, decision: str, channel: str, *, by_connector: bool,
           assertion: dict[str, Any] | None = None, note: str = "") -> dict[str, Any]:
    approval = get(approval_id)
    if approval is None:
        raise ApprovalError(404, "unknown approval")
    if approval["status"] != "pending":
        raise ApprovalError(409, f"approval is {approval['status']}")
    if decision not in ("approve", "reject") or channel not in CHANNELS:
        raise ApprovalError(400, "decision must be approve or reject, with a known channel")
    passkey_verified = False
    if decision == "approve":
        if by_connector and (approval["requires_passkey"] or channel != "assistant_elicitation"):
            raise ApprovalError(403, "a connector may only relay an in-assistant approval below the passkey threshold")
        if approval["requires_passkey"] or channel == "passkey":
            if not assertion:
                raise ApprovalError(403, "a passkey signature is required for this amount")
            _verify_passkey(approval, assertion)
            passkey_verified, channel = True, "passkey"
    status = "approved" if decision == "approve" else "rejected"
    bdb.run("UPDATE bank_approvals SET status = ?, channel = ?, note = ?, decided_at = ? WHERE approval_id = ? "
            "AND status = 'pending'", (status, channel, note[:300], db.now_iso(), approval_id))
    log_event(None, "bank", "approval_decided", f"Owner {status} {approval['amount_usdc']:.2f} USDC via {channel}",
              {"approval_id": approval_id, "decision": status, "channel": channel,
               "passkey_verified": passkey_verified, "amount": approval["amount_usdc"], "rail": approval["rail"]})
    return get(approval_id)
