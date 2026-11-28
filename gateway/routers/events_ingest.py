"""`POST /events/ingest`: events from components that do not share the database (W2-19).

A hosted seller-site middleware (W1-17) or a remote MCP connector cannot call `shared.events.log_event` in
process, so it posts its events here with `Authorization: Bearer <EVENTS_INGEST_TOKEN>`.

Safety rules:
- No token configured means the route is off (503), never open.
- Only the actors of remote components are accepted (`INGEST_ACTORS`). A token holder cannot write `bank`,
  `gateway`, `sales_agent` or `system` events, so it cannot forge a payment, a badge check or a price check.
- Types are checked against the registry of `shared/events.py`; sizes are capped; a batch is validated as a
  whole before anything is written; text carrying a figure that is for sale is refused (leak filter).
- Every ingested event is marked `ingested: true` in its payload, so the live view can tell it was reported
  by a remote component.
"""

from __future__ import annotations

import hmac
import json
import os
import re
from typing import Any, Optional, Union

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from gateway import sellers_bridge
from shared.events import EVENT_TYPES, log_event

router = APIRouter(tags=["events"])

TOKEN_ENV = "EVENTS_INGEST_TOKEN"
INGEST_ACTORS = frozenset({"middleware", "buyer"})  # hosted middleware (W1-17), remote MCP connector (W4)
MAX_EVENTS = 50
MAX_SUMMARY = 300
MAX_PAYLOAD_BYTES = 8 * 1024
MAX_BODY_BYTES = MAX_EVENTS * (MAX_PAYLOAD_BYTES + 1024)
SESSION_ID = re.compile(r"^[\w.:-]{1,128}$")


class IngestEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: Optional[str] = Field(default=None, max_length=128)
    actor: str = Field(min_length=1, max_length=32)
    type: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=MAX_SUMMARY)
    payload: dict[str, Any] = Field(default_factory=dict)


_BODY = TypeAdapter(Union[IngestEvent, list[IngestEvent]])


def _check_token(authorization: Optional[str]) -> None:
    tokens = [t.strip() for t in os.getenv(TOKEN_ENV, "").split(",") if t.strip()]
    if not tokens:
        raise HTTPException(503, f"event ingestion is disabled: set {TOKEN_ENV} on the gateway")
    scheme, _, given = (authorization or "").partition(" ")
    given = given.strip().encode()
    # compare against every token (rotation: new,old), no early exit
    if scheme.lower() != "bearer" or not given or not sum(hmac.compare_digest(given, t.encode()) for t in tokens):
        raise HTTPException(401, "a valid ingest token is required", headers={"WWW-Authenticate": "Bearer"})


async def _read_body(request: Request) -> bytes:
    """The body, refused as soon as it grows past the cap (never buffered whole when oversized)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise HTTPException(413, f"body above {MAX_BODY_BYTES} bytes")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(413, f"body above {MAX_BODY_BYTES} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def _problems(i: int, event: IngestEvent) -> tuple[int, str] | None:
    """(status, reason) when this event may not be written, else None."""
    if event.actor not in INGEST_ACTORS:
        return 403, f"event {i}: actor {event.actor!r} cannot be ingested (allowed: {', '.join(sorted(INGEST_ACTORS))})"
    if event.type not in EVENT_TYPES.get(event.actor, set()):
        return 422, f"event {i}: unknown event type {event.actor}/{event.type}"
    if event.session_id is not None and not SESSION_ID.match(event.session_id):
        return 422, f"event {i}: session_id must be 1 to 128 letters, digits or . _ : -"
    payload_json = json.dumps(event.payload, default=str)
    if len(payload_json.encode()) > MAX_PAYLOAD_BYTES:
        return 413, f"event {i}: payload above {MAX_PAYLOAD_BYTES} bytes"
    if sellers_bridge.contains_paid_figures(event.summary) or sellers_bridge.contains_paid_figures(payload_json):
        return 422, f"event {i}: contains a figure that is for sale"
    return None


@router.post("/events/ingest")
async def ingest(request: Request, authorization: Optional[str] = Header(default=None)) -> dict[str, Any]:
    """One event or a list of up to 50: `{session_id?, actor, type, summary, payload}`. All or nothing."""
    _check_token(authorization)
    raw = await _read_body(request)
    try:
        parsed = _BODY.validate_json(raw)
    except ValidationError as e:
        raise HTTPException(422, json.loads(e.json(include_url=False, include_input=False)))
    events = parsed if isinstance(parsed, list) else [parsed]
    if not events:
        raise HTTPException(422, "no event in the body")
    if len(events) > MAX_EVENTS:
        raise HTTPException(413, f"at most {MAX_EVENTS} events per call")
    for i, event in enumerate(events):
        problem = _problems(i, event)
        if problem:
            raise HTTPException(*problem)
    logged = [log_event(e.session_id, e.actor, e.type, e.summary, {**e.payload, "ingested": True}) for e in events]
    return {"accepted": len(logged), "event_ids": [e["event_id"] for e in logged]}
