// Plain-language wording for every event type in shared/events.py,
// so the jury can follow the live view without knowing the protocol.

export type Phase = "bank" | "identity" | "network" | "web" | "negotiation" | "payment" | "chain" | "delivery";
export type Tone = "info" | "ok" | "warn" | "bad";

export interface EventLabel {
  icon: string;
  title: string;
  explain: string;
  phase: Phase;
  tone: Tone;
}

// In the order of the story (CLAUDE.md section 3).
export const PHASES: { key: Phase; title: string; explain: string }[] = [
  { key: "bank", title: "Bank", explain: "The bank verifies the customer and gives the agent a wallet and a mandate" },
  { key: "identity", title: "Identity", explain: "The agent proves who it is" },
  { key: "network", title: "Network", explain: "It finds verified sellers in the directory" },
  { key: "web", title: "Web", explain: "Seller websites send agents to the network, humans see the normal page" },
  { key: "negotiation", title: "Negotiation", explain: "It asks for data and agrees a price with the seller's agent" },
  { key: "payment", title: "Payment", explain: "The bank checks the mandate and compliance, then signs" },
  { key: "chain", title: "On-chain", explain: "The payment settles on the blockchain" },
  { key: "delivery", title: "Delivery", explain: "The data is sent, the seller is paid" },
];

const L = (icon: string, title: string, explain: string, phase: Phase, tone: Tone = "info"): EventLabel => ({ icon, title, explain, phase, tone });

const LABELS: Record<string, EventLabel> = {
  // Publisher onboarding
  scan_started: L("🔎", "Scanning the website", "Reading the sitemap and the pages.", "identity"),
  scan_extracting: L("📄", "Reading pages and PDFs", "Extracting the text of each report.", "identity"),
  scan_indexing: L("🗂️", "Building the catalog", "Describing each section without revealing any figure.", "identity"),
  scan_failed: L("⚠️", "Scan failed", "The website could not be read. Check the URL and try again.", "identity", "bad"),
  scan_ready: L("✅", "Catalog ready", "The publisher can now review what is for sale.", "identity", "ok"),
  catalog_updated: L("✏️", "Catalog updated", "The publisher changed what is for sale.", "identity"),
  rules_parsed: L("🧾", "Prices drafted", "Your rules were turned into price tiers to confirm.", "identity"),
  rules_confirmed: L("💲", "Prices confirmed", "These prices are now enforced automatically.", "identity", "ok"),
  wallet_connected: L("👛", "Wallet connected", "Sales will be paid to this wallet.", "identity", "ok"),
  activated: L("🚀", "Site activated", "AI agents can now buy data from this site.", "identity", "ok"),

  // Identity
  mission_started: L("🤖", "Agent starts its mission", "An AI agent has a task and a budget set by its owner.", "identity"),
  manifest_read: L("🧭", "Agent finds the data offer", "It reads the publisher's public file that says data is for sale.", "identity"),
  request_received: L("📨", "Agent knocks on the door", "We detect an AI agent, not a human visitor.", "identity"),
  human_redirected: L("🧑", "Human visitor", "Humans are sent back to the normal website.", "identity"),
  discover_called: L("📚", "Agent browses the catalog", "It sees topics and periods, never a figure.", "identity"),
  kya_challenge_issued: L("🔐", "Identity check sent", "We ask the agent to sign a random code with its wallet.", "identity"),
  kya_signed: L("✍️", "Agent signs to prove its identity", "Only the real wallet owner can produce this signature.", "identity"),
  kya_verified: L("🪪", "Identity verified", "Signature is valid and the wallet is not blocked.", "identity", "ok"),
  kya_rejected: L("⛔", "Identity refused", "Bad signature or blocked wallet. Access denied.", "identity", "bad"),

  // Negotiation
  buyer_message: L("💬", "Agent asks for data", "It explains what information it needs.", "negotiation"),
  sales_message: L("🧑‍💼", "Our sales agent answers", "It describes what is available, without giving numbers.", "negotiation"),
  offer_proposed: L("🏷️", "Price offer made", "The price depends on how much data is asked for.", "negotiation"),
  offer_validated: L("🛡️", "Offer checked by our rules", "Right price, nothing excluded, no figure leaked.", "negotiation", "ok"),
  offer_rejected: L("🛡️", "Offer blocked by our rules", "It broke a publisher rule, so the agent never sees it.", "negotiation", "bad"),
  no_match: L("🤷", "We don't have this data", "Nothing to sell, no payment.", "negotiation", "bad"),
  injection_ignored: L("🛡️", "Manipulation attempt blocked", "The agent tried to trick our sales agent. Nothing was revealed.", "negotiation", "bad"),
  offer_evaluated: L("🧮", "Agent checks its budget", "Price is within its budget and spending limits.", "negotiation", "ok"),
  offer_refused_budget: L("🙅", "Agent refuses: too expensive", "The price is above the budget its owner set.", "negotiation", "bad"),
  approval_requested: L("✋", "Agent asks its owner for approval", "This purchase is above the amount it may spend alone.", "negotiation", "warn"),
  approval_granted: L("👍", "Owner approved", "The agent may go ahead with this purchase.", "negotiation", "ok"),
  sanctions_screened: L("🧭", "Sanctions check passed", "The wallet is not on the US Treasury (OFAC) sanctions list.", "identity", "ok"),
  sanctions_blocked: L("🚫", "Sanctioned wallet refused", "This wallet is on a sanctions list. No sale, no payment.", "identity", "bad"),
  manifest_signature_checked: L("🔏", "Publisher signature checked", "The agent checked that the payment address really comes from this publisher.", "identity", "ok"),
  manifest_signature_failed: L("🚫", "Fake publisher file refused", "The payment address was not signed by the publisher. Nothing is paid.", "identity", "bad"),
  velocity_limit_hit: L("⏱️", "Spending limit reached", "The agent hit its daily or hourly limit and stopped.", "negotiation", "bad"),
  structuring_suspected: L("🧩", "Split purchases detected", "Several purchases just under the approval limit: a human must approve.", "negotiation", "warn"),
  buyer_message_received: L("💬", "Agent asks for data", "What the buyer's agent asked our sales agent.", "negotiation"),
  offer_accepted: L("🤝", "Offer accepted", "The agent takes the offer. The price is now fixed.", "negotiation", "ok"),

  // Payment
  payment_required_sent: L("🧾", "Invoice sent", "We tell the agent the exact amount and where to pay.", "payment", "warn"),
  payment_signed: L("✍️", "Agent signs the payment", "It authorizes the USDC transfer from its wallet.", "payment"),
  verify_response: L("🔍", "Payment checked", "An independent service checks the signature and the funds.", "payment", "ok"),
  payment_verified: L("✅", "Payment is valid", "Everything matches the offer.", "payment", "ok"),
  tx_submitted: L("⛓️", "Sent to the blockchain", "The transfer is published on the blockchain.", "chain"),
  tx_confirmed: L("⛓️", "Confirmed on the blockchain", "The money has moved. Anyone can verify it.", "chain", "ok"),
  settle_response: L("🏦", "Payment settled", "The transfer is final.", "payment", "ok"),
  payment_settled: L("💰", "Publisher paid", "Money is received before any data is sent.", "payment", "ok"),
  payment_rejected: L("⛔", "Payment refused", "Something did not match, nothing is delivered.", "payment", "bad"),
  replay_rejected: L("🔁", "Reused payment blocked", "The same payment cannot be used twice.", "payment", "bad"),

  // Delivery
  balance_watch_failed: L("⚠️", "Balances not tracked", "The blockchain could not be read right now. Payments still work.", "delivery", "warn"),
  balance_changed: L("📊", "Balances updated", "Both wallets read directly from the blockchain.", "delivery", "ok"),
  content_delivered: L("📦", "Data sent to the agent", "Only the part that was paid for.", "delivery", "ok"),
  license_receipt_issued: L("📜", "Signed license receipt", "The publisher signs who bought what, under which license, for which payment.", "delivery", "ok"),
  receipt_verified: L("✅", "Receipt checked by the agent", "The agent checked the publisher's signature on its license receipt.", "delivery", "ok"),
  personal_data_purged: L("🧹", "Personal data erased", "Old conversations are deleted after the retention period. Payment records are kept.", "delivery"),
  receipt_redownload: L("🧾", "Data downloaded again", "Using the receipt, without paying twice.", "delivery"),
  data_received: L("📥", "Agent receives the data", "Stored with its payment receipt.", "delivery", "ok"),
  mission_done: L("🏁", "Mission complete", "The agent reports back to its owner.", "delivery", "ok"),

  // ---- Doubloon network (CLAUDE.md section 6) ----

  // W1: directory and seller websites
  directory_searched: L("📇", "Directory searched", "The agent looks for verified sellers. Only descriptions and price ranges, no figure.", "network"),
  agent_detected: L("🕵️", "AI agent on a seller website", "The website's middleware spotted an AI agent, not a human.", "web"),
  agent_redirected: L("↪️", "Agent sent to negotiate", "Its bank badge is valid, so the website sends it to the seller's agent in the network.", "web", "ok"),
  agent_not_registered: L("🚪", "Unknown agent turned away", "No bank badge: it is asked to join the network through its bank.", "web", "warn"),
  human_served: L("🧑", "Human visitor", "People see the normal website, unchanged.", "web"),

  // W2: agents and gateway
  agent_thought: L("💭", "Agent thinking", "A short summary of what the agent decided and why.", "negotiation"),
  plan_made: L("🗺️", "Agent makes a plan", "It splits the question into facts and shares out its budget.", "network"),
  sellers_compared: L("⚖️", "Sellers compared", "Price, freshness and coverage of each seller, side by side.", "network"),
  counter_sent: L("↩️", "Agent makes a counter-offer", "It asks for a lower price and says why.", "negotiation"),
  content_checked: L("🔎", "Agent checks the data", "Does what it bought really answer the question?", "delivery", "ok"),
  answer_ready: L("📝", "Cited answer ready", "Every figure comes with its seller, receipt and transaction.", "delivery", "ok"),
  offer_countered: L("🔁", "Seller's agent counters", "It moves its price, inside the range the seller published.", "negotiation"),
  bundle_proposed: L("📦", "Bundle offered", "Several pieces sold together, with a discount the seller allows.", "negotiation"),
  offer_declined: L("🙅", "Seller's agent declines", "It refuses this request and explains why.", "negotiation", "bad"),
  price_checked: L("📏", "Price checked against the seller's range", "Code checks the floor, the ceiling and every discount. The agent cannot go outside.", "negotiation", "ok"),
  badge_verified: L("🪪", "Bank badge verified", "Signed by the bank and active in the on-chain agent registry.", "identity", "ok"),
  badge_rejected: L("⛔", "Bank badge refused", "Expired, revoked or not in the on-chain registry.", "identity", "bad"),
  llm_usage: L("🧮", "AI usage recorded", "Tokens used by this step, to track the cost per sale.", "delivery"),

  // W3: the bank
  kyc_checked: L("🛂", "Customer checks run", "Sanctions list, company registry and documents. Simulated checks are labelled.", "bank"),
  customer_verified: L("✅", "Customer verified", "The bank accepts this customer.", "bank", "ok"),
  customer_blocked: L("⛔", "Customer refused", "A sanctions match or a failed check: the bank does not open the account.", "bank", "bad"),
  connector_token_issued: L("🔌", "AI assistant connected", "The assistant gets a token to act through the bank. It holds no key and no budget.", "bank", "ok"),
  passkey_registered: L("🔑", "Passkey registered", "Large purchases will need the owner's passkey.", "bank", "ok"),
  agent_created: L("👛", "Agent wallet created", "A real wallet whose key stays at the bank. The agent never holds it.", "bank", "ok"),
  agent_registered_onchain: L("⛓️", "Agent registered on-chain", "Anyone can check that this agent belongs to a verified customer.", "bank", "ok"),
  mandate_set: L("📋", "Mandate set", "Daily budget, cap per purchase and approval thresholds.", "bank", "ok"),
  topup_done: L("💵", "Agent wallet topped up", "Real test tokens moved to the agent's wallet.", "bank", "ok"),
  withdraw_done: L("🏧", "Funds withdrawn", "Tokens moved back from the agent's wallet.", "bank"),
  credential_issued: L("🎫", "Bank badge issued", "A short-lived signed badge that proves who the agent works for.", "identity", "ok"),
  agent_revoked: L("🛑", "Agent revoked", "Badge refused from now on, registry updated, mandate frozen.", "bank", "bad"),
  payment_authorization_requested: L("🏦", "Agent asks the bank to pay", "The bank runs its checks before signing anything.", "payment"),
  mandate_checked: L("📋", "Mandate checked", "Within the cap, the daily budget, the category and the rail.", "payment", "ok"),
  compliance_checked: L("🧭", "Compliance checked", "Customer, sanctions, seller, data type and licence.", "payment", "ok"),
  payment_blocked: L("⛔", "Payment blocked by the bank", "A limit or a compliance rule says no. Nothing is paid.", "payment", "bad"),
  approval_decided: L("👍", "Owner decided", "The human answered the approval request.", "payment", "ok"),
  settlement_submitted: L("🔀", "Split payment sent", "One transaction pays the seller, its co-author and the network fee.", "chain"),
  settlement_confirmed: L("✅", "Split payment confirmed", "Every party is paid, on-chain.", "chain", "ok"),
  payout_done: L("💸", "Seller paid out", "Revenue moved to the seller's own account.", "delivery", "ok"),
  statement_generated: L("🧾", "Monthly statement", "A summary of purchases already settled. Never a debt.", "bank"),
  audit_anchored: L("⚓", "Audit log anchored on-chain", "The fingerprint of the full audit log is written to the blockchain.", "bank", "ok"),
};

// Same type, different meaning depending on who logged it.
const BY_ACTOR: Record<string, EventLabel> = {
  "bank/payment_signed": L("✍️", "Bank signs the payment", "Checks passed: the bank signs with the agent's wallet key, which never leaves the bank.", "payment", "ok"),
  "bank/approval_requested": L("✋", "Waiting for the owner", "Above the approval threshold: the human approves in their AI assistant.", "payment", "warn"),
  "sales_agent/agent_thought": L("💭", "Seller's agent thinking", "Why it chose this price or this answer.", "negotiation"),
  "gateway/sanctions_screened": L("🧭", "Sanctions check passed", "The wallet is not on the US Treasury (OFAC) sanctions list.", "identity", "ok"),
};

export function labelFor(type: string, actor?: string): EventLabel {
  return (actor && BY_ACTOR[`${actor}/${type}`]) || LABELS[type] || L("•", type.replace(/_/g, " "), "", "delivery");
}

