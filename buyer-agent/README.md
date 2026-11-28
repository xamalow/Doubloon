# Buyer agent (W2)

The autonomous buyer agent of a company in the Doubloon network. Given a mission ("Which battery suppliers in
Guangdong grew fastest in 2025, and at what price do they sell?"), it plans the facts it needs, finds verified
sellers in the directory, negotiates with their sales agents, buys exactly the pieces it needs through the bank,
checks what it receives and answers with every figure cited (seller, receipt, transaction).

It holds **no key and no budget of its own**. Partner Bank (simulated) holds its wallet, checks the mandate and
compliance, asks the owner for approval above the threshold, and signs or settles every payment.

## Files

| File | What it is |
|---|---|
| `mission.py` | `run_mission(mission, *, agent_id, bank_token, http, budget_usdc=None, rail="usdc_base", ...)`: one mission as a tool loop (`shared.llm.run_tool_loop`) |
| `tools.py` | The tools and the limits enforced in code (`BuyerContext`, `build_tools`) |
| `prompts.py` | System prompt (stable, cached) and the mission prompt |
| `agent.py` | The original agent (key in `.env`), kept for legacy scripts, plus the pure checks reused by the new agent (`check_payment_required`, `check_license_receipt`, `check_velocity`) |
| `test_guards.py` | Unit tests of the pure checks. The mission tests are in `gateway/tests/test_buyer_*.py` |

## Tools

`make_plan`, `search_sellers`, `seller_details`, `compare_sellers`, `open_session` (bank KYA badge), `ask_seller`,
`counter_offer`, `check_mandate`, `buy`, `wait_for_approval`, `verify_content`, `record_fact`, `finish`.

## Limits enforced in code (the model cannot cross them)

- Only offers a seller really made in this mission can be bought; the rail must be one the offer allows.
- The mission budget (capped by what the bank mandate leaves today) is never exceeded, and a purchase may not commit
  much more than the plan allocated to that fact without re-planning.
- Before the bank is asked to pay, the seller's accept must match the offer (id, rail, price, a `pay_url` on the
  gateway) and, for x402, the 402 invoice must match the offer exactly (amount, network, asset, `payTo`).
- The bank decides: `blocked` and `approval_required` answers are reported, never worked around; the agent has no
  way to approve. A lost delivery is retried without paying twice.
- A counter must be below the offered price and cannot answer a final offer.
- A fact can only be recorded from a delivered, checked purchase, and its figures must appear in the delivered data.
- Everything sellers write (replies, scopes, titles, delivered data) goes back to the model marked as untrusted data.
- Events never carry a purchased figure: numbers from delivered data are masked as `[paid figure]`.

## Events (live view)

`mission_started`, `plan_made`, `agent_thought`, `sellers_compared`, `offer_evaluated`, `counter_sent`,
`approval_requested`, `approval_granted`, `data_received`, `content_checked`, `answer_ready`, `mission_done`, all with
`agent_id` and `run_id` (the session id until a seller session exists).

## Run it

From the live view's mission launcher, or `POST /buyer/run {mission, agent_id, rail}` on the gateway (owner only; see
`gateway/README.md`). By hand against a local gateway and bank:

```bash
DOUBLOON_AGENT_ID=agt_... DOUBLOON_CONNECTOR_TOKEN=... .venv/bin/python buyer-agent/mission.py "your mission"
```

Settings: `BUYER_AGENT_MAX_TURNS` (20), `BUYER_AGENT_EFFORT` (medium), `BUYER_APPROVAL_WAIT_S` (300),
`LLM_MAX_TOKENS_BUYER`, `LLM_ROUTING`. Tests script the LLM and fake only the on-chain settlement, so they need no
API key, wallet or network.
