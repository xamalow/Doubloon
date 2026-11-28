"""Negotiation state of a session (CLAUDE.md W2-10).

Every seller offer, counter-offer, final offer, refusal and buyer counter is a row. The offer tools read the state:
after MAX_NEGOTIATION_ROUNDS seller offers the next one must be final, and after a final offer no new offer is made.
The `offers` table keeps the payment-facing status (a replaced offer becomes `rejected`); this table keeps the
negotiation status (`countered`, `declined_by_seller`).
"""

from __future__ import annotations

from typing import Any, Optional

from shared import config, db

db.register_schema("""
CREATE TABLE IF NOT EXISTS negotiations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL,
    seller_id   TEXT NOT NULL,
    actor       TEXT NOT NULL CHECK (actor IN ('buyer', 'seller')),
    kind        TEXT NOT NULL,      -- proposed | counter | final | decline | buyer_counter
    offer_id    TEXT,
    price_usdc  REAL,
    status      TEXT NOT NULL,      -- proposed | countered | declined_by_seller | sent
    note        TEXT,
    ts          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_negotiations_session ON negotiations(session_id);
""")

SELLER_OFFER_KINDS = ("proposed", "counter", "final")


def max_rounds() -> int:
    return int(config.MAX_NEGOTIATION_ROUNDS or 3)


def record(session_id: str, seller_id: str, actor: str, kind: str, *, offer_id: Optional[str] = None,
           price_usdc: Optional[float] = None, status: str = "sent", note: Optional[str] = None) -> None:
    db.execute("INSERT INTO negotiations (session_id, seller_id, actor, kind, offer_id, price_usdc, status, note, ts)"
               " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (session_id, seller_id, actor, kind, offer_id, price_usdc, status, note, db.now_iso()))


def mark_countered(offer_id: str) -> None:
    db.execute("UPDATE negotiations SET status = 'countered' WHERE offer_id = ? AND actor = 'seller'", (offer_id,))


def history(session_id: str) -> list[dict[str, Any]]:
    return db.fetch_all("SELECT actor, kind, offer_id, price_usdc, status, note, ts FROM negotiations "
                        "WHERE session_id = ? ORDER BY id", (session_id,))


def state(session_id: str) -> dict[str, Any]:
    """What the seller agent and the offer tools need to know about the negotiation so far."""
    rows = history(session_id)
    seller_offers = [r for r in rows if r["actor"] == "seller" and r["kind"] in SELLER_OFFER_KINDS]
    final = next((r for r in seller_offers if r["kind"] == "final"), None)
    return {
        "seller_offers": len(seller_offers),
        "max_rounds": max_rounds(),
        "final_offer_id": final["offer_id"] if final else None,
        "next_must_be_final": final is None and len(seller_offers) >= max_rounds() - 1,
        "buyer_counters": sum(1 for r in rows if r["kind"] == "buyer_counter"),
        "history": [{k: r[k] for k in ("actor", "kind", "offer_id", "price_usdc", "status")} for r in rows[-10:]],
    }


def offer_errors(session_id: str, kind: str) -> list[str]:
    """Rules of the negotiation for a new seller offer of this kind."""
    st = state(session_id)
    if st["final_offer_id"]:
        return [f"a final offer ({st['final_offer_id']}) was already made in this negotiation; the buyer may accept "
                "it, otherwise answer or decline"]
    if kind != "final" and st["next_must_be_final"]:
        return [f"this is offer {st['seller_offers'] + 1} of at most {st['max_rounds']}: make it a final_offer or "
                "decline"]
    return []
