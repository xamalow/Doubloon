// Mirrors the shared contracts. P2 owns the source of truth
// in /shared/schemas.py; keep these in sync when it changes.

export type CatalogStatus = "sellable" | "free" | "excluded";
export type TierName = "single_fact" | "small_table" | "full_section";

export interface CatalogItem {
  content_id: string;
  report_id: string;
  title: string;
  section: string;
  topic: string;
  region: string;
  period: string;
  data_types: string[];
  sensitivity: string;
  status: CatalogStatus;
  suggested_tier: TierName | null; // null for free and excluded items
  source_url?: string | null; // page or PDF the item was scanned from (publisher review only)
}

export interface Tier {
  tier: TierName;
  route: string;
  price_usdc: number;
  scope: string;
}

export type Actor =
  | "buyer"
  | "gateway"
  | "sales_agent"
  | "facilitator"
  | "chain"
  | "publisher"
  | "bank"
  | "middleware"
  | "system";

export interface AppEvent {
  event_id?: number | string;
  ts: string;
  session_id: string | null;
  actor: Actor;
  type: string;
  summary: string;
  payload: Record<string, unknown>;
}

export type OfferStatus = "proposed" | "accepted" | "paid" | "expired" | "rejected";

export interface Offer {
  offer_id: string;
  session_id?: string;
  content_ids: string[];
  scope: string;
  tier: TierName;
  price_usdc: number;
  license: string;
  status?: OfferStatus;
  expires_in_s?: number;
}

export interface Transaction {
  tx_id: string;
  offer_id: string;
  payer: string;
  pay_to: string;
  amount_atomic: number | string;
  nonce: string;
  tx_hash: string | null;
  status: string;
  ts: number | string; // epoch seconds from the transactions table, ISO in mocks
}

export interface PublisherStats {
  requests: number;
  paid_requests: number;
  revenue_usdc: number;
  average_usdc: number;
}

export interface Manifest {
  publisher: string;
  gateway: string;
  discover: string;
  kya: string;
  topics: string[];
  payment: { protocol: string; network: string; asset: string; pay_to: string };
  license_default: string;
}

export interface Audit {
  offer: Offer;
  agent: { agent_id: string; wallet_address: string; status: string } | null;
  messages: { role: "buyer" | "sales_agent"; content: string; ts: string }[];
  transaction: Transaction | null;
  events: AppEvent[];
}

// ---- Doubloon network (CLAUDE.md section 4) ---------------------------------
// Owners: directory and catalog W1 (4.2), pricing, offers and gateway W2 (4.3 to 4.5), bank W3 (4.6).

export type Rail = "usdc_base" | "dcny_base";
export type Granularity = "fact" | "table" | "section" | "dataset_slice";
export type DataLabel = "public" | "proprietary" | "personal" | "restricted";
export type SellerKind = "research_firm" | "sme" | "data_provider";
export type Settlement = "x402" | "contract";

export interface PriceRange {
  min: number;
  reference: number;
  max: number;
}

// 4.2 GET /directory/sellers
export interface DirectorySeller {
  seller_id: string;
  name: string;
  kind: SellerKind;
  description: string;
  topics: string[];
  regions: string[];
  periods: string[];
  price_ranges: Partial<Record<Granularity, PriceRange>>;
  rails: Rail[];
  verified_by: string;
  kyb_status: string;
}

// 4.2 catalog items with the network fields
export interface NetworkCatalogItem extends CatalogItem {
  seller_id: string;
  granularity: Granularity;
  data_label: DataLabel;
  as_of: string;
  exclusive: boolean;
  parent_id?: string | null;
}

// 4.2 GET /directory/sellers/{seller_id}
export interface SellerCard extends DirectorySeller {
  catalog: NetworkCatalogItem[];
}

// 4.2 GET /directory/search
export interface DirectoryResult {
  seller_id: string;
  seller_name: string;
  content_id: string;
  title: string;
  section: string;
  topic: string;
  region: string;
  period: string;
  granularity: Granularity;
  as_of: string;
  exclusive: boolean;
  price_range: PriceRange;
  score: number;
}

export interface DirectorySearch {
  query: string;
  results: DirectoryResult[];
}

// 4.3 pricing policy
export type LeverName = "volume" | "bundle" | "loyalty" | "freshness" | "license_extended";

export interface PricingLever {
  enabled: boolean;
  max_pct: number;
  direction: "up" | "down";
}

export interface SplitShare {
  party: "seller" | "author" | "network_fee" | string;
  pct: number;
  address?: string;
}

export interface PricingPolicy {
  currency: "USDC";
  reference: Record<Granularity, number>;
  floor_pct: number;
  ceiling_pct: number;
  levers: Record<LeverName, PricingLever>;
  objective: string;
  limits: { sections_per_report_per_buyer_per_day: number; max_items_per_offer: number };
  licenses: string[];
  rails: Rail[];
  split: SplitShare[];
  published_range: boolean;
  version: number;
  effective_from: string;
}

// 4.4 offer
export type NetworkOfferStatus =
  | "proposed"
  | "countered"
  | "accepted"
  | "paid"
  | "expired"
  | "rejected"
  | "declined_by_seller";

export interface OfferAdjustment {
  lever: LeverName;
  pct: number;
  reason: string;
}

export interface NetworkOffer {
  offer_id: string;
  seller_id: string;
  session_id: string;
  content_ids: string[];
  granularity: Granularity;
  scope: string;
  license: string;
  reference_usdc: number;
  floor_usdc: number;
  ceiling_usdc: number;
  adjustments: OfferAdjustment[];
  price_usdc: number;
  price_by_rail: Partial<Record<Rail, number>>;
  policy_version: number;
  rails: Rail[];
  pay_to: string;
  split: SplitShare[];
  expires_in_s: number;
  status: NetworkOfferStatus;
}

// 4.5 seller agent reply
export type SellerAction =
  | "answer"
  | "ask_clarification"
  | "propose_offer"
  | "counter_offer"
  | "final_offer"
  | "decline"
  | "no_match";

// 4.6 bank
export interface KycCheck {
  name: string;
  ok: boolean;
  source: string;
  detail: string;
  simulated: boolean;
}

export interface BankCustomer {
  customer_id: string;
  name: string;
  type: "person" | "company";
  country: string;
  lei?: string | null;
  demo_entity: boolean;
  kyc: { status: "verified" | "blocked" | "pending" | string; checks: KycCheck[] };
}

export interface NewCustomer {
  name: string;
  type: "person" | "company";
  country: string;
  lei?: string;
  date_of_birth?: string;
  demo_entity: boolean;
}

export interface Mandate {
  daily_budget_usdc: number;
  cap_per_purchase_usdc: number;
  approval_threshold_usdc: number;
  passkey_threshold_usdc: number;
  allowed_categories: string[];
  allowed_rails: Rail[];
  expires_at: string | null;
}

export interface BankAgent {
  agent_id: string;
  customer_id: string;
  label: string;
  wallet_address: string;
  registry_tx: string | null;
  mandate: Mandate;
  status: "active" | "revoked" | string;
}

export interface AgentWallet {
  wallet_address: string;
  balances: Record<Rail, number>;
  eth_for_gas: number;
  spent_today: number;
  remaining_today: number;
  mandate: Mandate;
}

export interface ChainResult {
  tx_hash: string;
  new_balance?: number;
}

export interface AccountMovement {
  ts: string;
  kind: string; // deposit, topup, withdraw, ...
  amount: number;
  rail?: Rail | null;
  tx_hash?: string | null;
  note?: string;
}

export interface CustomerAccount {
  customer_id: string;
  balance: number;
  movements: AccountMovement[];
}

export interface ConnectorToken {
  token: string; // shown once
  mcp_url: string;
}

export type ApprovalChannel = "assistant_elicitation" | "approval_link" | "passkey";
export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired";

// GET /bank/approvals/{id} (and the list). The request details are needed by the approval page.
export interface ApprovalRequest {
  approval_id: string;
  status: ApprovalStatus;
  channel?: ApprovalChannel | null;
  agent_id: string;
  customer_id: string;
  seller_id: string;
  seller_name?: string;
  // The bank's approval view may carry only part of the offer (no price band yet).
  offer: Partial<NetworkOffer> & { offer_id: string };
  amount: number;
  rail: Rail;
  justification: string;
  passkey_required: boolean;
  created_at: string;
  expires_at?: string;
  payment_signature?: string;
  tx_hash?: string;
}

export interface SpendingEntry {
  payment_id: string;
  ts: string;
  seller_id: string;
  offer_id: string;
  content_ids: string[];
  amount: number; // in the rail's unit
  amount_usdc?: number;
  status?: string; // signed, settled, blocked, approval_required
  rail: Rail;
  tx_hash: string | null;
  category: string;
  receipt_url?: string | null;
}

export interface StatementLine {
  key: string; // seller_id, category or rail
  amount: number;
  count: number;
}

export interface Statement {
  customer_id: string;
  month: string;
  per_seller: StatementLine[];
  per_category: StatementLine[];
  per_rail: StatementLine[];
  total_usdc: number;
}

export interface Payout {
  ts: string;
  amount: number;
  rail: Rail;
  tx_hash: string;
}

export interface SellerSale {
  payment_id: string;
  ts: string;
  offer_id: string;
  amount: number;
  amount_usdc: number;
  rail: Rail;
  tx_hash: string | null;
}

export interface SellerTreasury {
  seller_id: string;
  wallet_address: string;
  balances: Record<Rail, number>;
  revenue_today: number;
  revenue_total?: number;
  sales?: SellerSale[];
  split: SplitShare[];
  payouts: Payout[];
}

export interface BlockedPayment {
  ts: string;
  payment_id?: string;
  agent_id: string;
  customer_id?: string;
  seller_id?: string;
  offer_id: string;
  amount: number; // USDC
  rail?: Rail;
  reason_code?: string;
  reason: string;
}

export interface ChainTx {
  purpose: string;
  tx_hash: string;
  status: string;
  ts: string;
}

export interface BankOverview {
  network: string;
  spend_per_customer: { customer_id: string; name: string; kyc_status?: string; spent: number; payments: number; agents?: { agent_id: string; label: string; spent: number }[] }[];
  blocks: BlockedPayment[];
  approvals: Pick<ApprovalRequest, "approval_id" | "agent_id" | "amount" | "status" | "channel">[];
  audit: { head: string; length: number; verified: boolean; last_anchor_tx: string | null; last_anchor_at: string | null } | null; // W3-17
  contracts: Record<string, string>; // name -> address, from contracts/deployments/base-sepolia.json
  chain_txs: ChainTx[];
}

export interface MissionRun {
  run_id: string;
  agent_id: string;
  session_id?: string;
}
