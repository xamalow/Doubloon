// Mock data for the Doubloon network screens (CLAUDE.md sections 3 and 4).
// Every company, figure and hash here is fictional; hashes are placeholders.
import type {
  ApprovalRequest,
  BankAgent,
  BankCustomer,
  DirectoryResult,
  DirectorySeller,
  Granularity,
  KycCheck,
  Mandate,
  NetworkCatalogItem,
  NetworkOffer,
  PricingPolicy,
  Rail,
  SellerKind,
  SpendingEntry,
} from "./types";
import { BANK_LABEL, DEMO_FX_CNY_PER_USDC } from "./config";

export const fakeHash = (seed: string, len = 64) => {
  let h = 2166136261;
  let out = "0x";
  for (let i = 0; out.length < len + 2; i++) {
    h = Math.imul(h ^ (seed.charCodeAt(i % seed.length) + i), 16777619) >>> 0;
    out += (h % 16).toString(16);
  }
  return out;
};
export const fakeAddress = (seed: string) => fakeHash(seed, 40);

export const DEMO_MISSION = "Which battery suppliers in Guangdong grew fastest in 2025, and at what price do they sell?";

export const MOCK_CONTRACTS: Record<string, string> = {
  DCNYToken: fakeAddress("DCNYToken"),
  AgentRegistry: fakeAddress("AgentRegistry"),
  DoubloonSettlement: fakeAddress("DoubloonSettlement"),
  AuditAnchor: fakeAddress("AuditAnchor"),
  USDC: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
};

export const DEMO_MANDATE: Mandate = {
  daily_budget_usdc: 5,
  cap_per_purchase_usdc: 2.5,
  approval_threshold_usdc: 1,
  passkey_threshold_usdc: 5,
  allowed_categories: ["market_data", "company_data", "trade_data"],
  allowed_rails: ["usdc_base", "dcny_base"],
  expires_at: "2026-12-31T23:59:59Z",
};

// ---- Pricing policies (4.3), one per demo seller ---------------------------

const DEFAULT_LEVERS: PricingPolicy["levers"] = {
  volume: { enabled: true, max_pct: 15, direction: "down" },
  bundle: { enabled: true, max_pct: 20, direction: "down" },
  loyalty: { enabled: true, max_pct: 10, direction: "down" },
  freshness: { enabled: true, max_pct: 20, direction: "up" },
  license_extended: { enabled: true, max_pct: 50, direction: "up" },
};

const policy = (reference: Record<Granularity, number>, over: Partial<PricingPolicy> = {}): PricingPolicy => ({
  currency: "USDC",
  reference,
  floor_pct: 0.7,
  ceiling_pct: 1.5,
  levers: DEFAULT_LEVERS,
  objective: "revenue",
  limits: { sections_per_report_per_buyer_per_day: 3, max_items_per_offer: 10 },
  licenses: ["internal_use_only", "internal_and_client_reports"],
  rails: ["usdc_base", "dcny_base"],
  split: [
    { party: "seller", pct: 85 },
    { party: "author", pct: 10 },
    { party: "network_fee", pct: 5 },
  ],
  published_range: true,
  version: 1,
  effective_from: "2026-11-28T00:00:00Z",
  ...over,
});

export const MOCK_POLICIES: Record<string, PricingPolicy> = {
  velstrand: policy({ fact: 0.1, table: 0.5, section: 2.0, dataset_slice: 0.3 }),
  qiaolin: policy(
    { fact: 0.08, table: 0.4, section: 1.5, dataset_slice: 0.25 },
    { split: [{ party: "seller", pct: 95 }, { party: "network_fee", pct: 5 }], levers: { ...DEFAULT_LEVERS, loyalty: { enabled: false, max_pct: 10, direction: "down" } } },
  ),
  northmere: policy({ fact: 0.12, table: 0.6, section: 2.4, dataset_slice: 0.35 }, { floor_pct: 0.75, ceiling_pct: 1.4 }),
};

const range = (p: PricingPolicy, g: Granularity) => ({
  min: +(p.reference[g] * p.floor_pct).toFixed(2),
  reference: p.reference[g],
  max: +(p.reference[g] * p.ceiling_pct).toFixed(2),
});
export const priceRange = (sellerId: string, g: Granularity) => range(MOCK_POLICIES[sellerId], g);

// ---- Sellers and catalogs (4.2) ---------------------------------------------

const seller = (
  seller_id: string,
  name: string,
  kind: SellerKind,
  description: string,
  topics: string[],
  granularities: Granularity[],
): DirectorySeller => ({
  seller_id,
  name,
  kind,
  description,
  topics,
  regions: ["Greater Bay Area", "Guangdong", "China"],
  periods: ["2024", "2025", "2026"],
  price_ranges: Object.fromEntries(granularities.map((g) => [g, priceRange(seller_id, g)])),
  rails: ["usdc_base", "dcny_base"],
  verified_by: BANK_LABEL,
  kyb_status: "verified",
});

export const MOCK_SELLERS: DirectorySeller[] = [
  seller("velstrand", "Velstrand Research", "research_firm", "Fictional research firm covering the battery value chain, with a 2025 report on Greater Bay Area battery suppliers.", ["batteries", "suppliers", "prices"], ["fact", "table", "section"]),
  seller("qiaolin", "Qiaolin Trade Data", "sme", "Fictional SME selling its own export records: monthly volumes and unit prices by supplier, 2024 to 2026.", ["exports", "unit prices", "suppliers"], ["fact", "dataset_slice"]),
  seller("northmere", "Northmere Industrial Insights", "data_provider", "Fictional data provider: revenue growth, headcount and capacity of industrial companies, refreshed quarterly.", ["growth", "capacity", "headcount"], ["fact", "table", "section"]),
];

const cat = (
  seller_id: string,
  report: string,
  part: string,
  title: string,
  section: string,
  topic: string,
  granularity: Granularity,
  as_of: string,
  data_types: string[],
  extra: Partial<NetworkCatalogItem> = {},
): NetworkCatalogItem => ({
  content_id: `${seller_id}_${report}#${part}`,
  report_id: `${seller_id}_${report}`,
  title,
  section,
  topic,
  region: "Guangdong",
  period: "2025",
  data_types,
  sensitivity: "proprietary",
  status: "sellable",
  suggested_tier: null,
  seller_id,
  granularity,
  data_label: "proprietary",
  as_of,
  exclusive: false,
  parent_id: null,
  ...extra,
});

export const MOCK_NETWORK_CATALOG: NetworkCatalogItem[] = [
  cat("velstrand", "rpt_gba_suppliers_2025", "s1", "Greater Bay Area battery suppliers 2025", "Revenue growth of 8 suppliers", "growth", "table", "2026-01-31", ["growth", "company_level"]),
  cat("velstrand", "rpt_gba_suppliers_2025", "s1.f1", "Greater Bay Area battery suppliers 2025", "Fastest grower, revenue growth 2025", "growth", "fact", "2026-01-31", ["growth"], { parent_id: "velstrand_rpt_gba_suppliers_2025#s1" }),
  cat("velstrand", "rpt_gba_suppliers_2025", "s2", "Greater Bay Area battery suppliers 2025", "Cell unit prices by supplier", "prices", "table", "2026-01-31", ["price", "company_level"]),
  cat("velstrand", "rpt_gba_suppliers_2025", "s3", "Greater Bay Area battery suppliers 2025", "Methodology and full supplier profiles", "suppliers", "section", "2026-01-31", ["methodology", "profiles"]),
  cat("qiaolin", "ds_exports", "2025.top3.unit_price", "Qiaolin export records", "2025 average export unit price, top 3 suppliers", "prices", "dataset_slice", "2025-12-31", ["price", "monthly"]),
  cat("qiaolin", "ds_exports", "2025.supplier_07.unit_price", "Qiaolin export records", "Monthly unit price 2025, supplier 07", "prices", "dataset_slice", "2025-12-31", ["price", "monthly"]),
  cat("northmere", "ds_growth", "2025.gd_battery.top3", "Northmere growth metrics", "2025 revenue growth, 3 fastest-growing Guangdong battery suppliers", "growth", "table", "2026-03-31", ["growth", "company_level"]),
  cat("northmere", "ds_growth", "2025.gd_battery.capacity", "Northmere growth metrics", "2025 capacity added, Guangdong battery suppliers", "capacity", "table", "2026-03-31", ["capacity"]),
];

export function mockSearch(q: string, limit = 20): DirectoryResult[] {
  const words = q.toLowerCase().split(/\W+/).filter((w) => w.length > 2);
  return MOCK_NETWORK_CATALOG.map((c) => {
    const hay = `${c.title} ${c.section} ${c.topic} ${c.region} ${c.period} ${c.data_types.join(" ")}`.toLowerCase();
    const score = words.length ? words.filter((w) => hay.includes(w.replace(/s$/, ""))).length / words.length : 0.5;
    const s = MOCK_SELLERS.find((x) => x.seller_id === c.seller_id)!;
    return {
      seller_id: c.seller_id,
      seller_name: s.name,
      content_id: c.content_id,
      title: c.title,
      section: c.section,
      topic: c.topic,
      region: c.region,
      period: c.period,
      granularity: c.granularity,
      as_of: c.as_of,
      exclusive: c.exclusive,
      price_range: priceRange(c.seller_id, c.granularity),
      score: +score.toFixed(2),
    };
  })
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit);
}

// ---- Bank (4.6) ---------------------------------------------------------------

export const kycChecks = (name: string, demo: boolean): KycCheck[] => [
  { name: "sanctions_name_screening", ok: true, source: "OFAC SDN list (US Treasury)", detail: `No match for "${name}" above the 0.90 similarity threshold`, simulated: false },
  demo
    ? { name: "company_registry", ok: true, source: "GLEIF", detail: "fictional demo company, registry check simulated", simulated: true }
    : { name: "company_registry", ok: true, source: "GLEIF", detail: "LEI found, status ACTIVE", simulated: false },
  { name: "identity_documents", ok: true, source: BANK_LABEL, detail: "Documents of a fictional demo customer, check simulated", simulated: true },
];

export const DEMO_CUSTOMER: BankCustomer = {
  customer_id: "cus_1i0c4a7e",
  name: "Harbourlight Components Ltd (fictional)",
  type: "company",
  country: "CN",
  lei: null,
  demo_entity: true,
  kyc: { status: "verified", checks: kycChecks("Harbourlight Components Ltd", true) },
};

export const DEMO_AGENT: BankAgent = {
  agent_id: "agt_5a1f09c2",
  customer_id: DEMO_CUSTOMER.customer_id,
  label: "Li's research assistant",
  wallet_address: fakeAddress("agt_5a1f09c2"),
  registry_tx: fakeHash("registry agt_5a1f09c2"),
  mandate: DEMO_MANDATE,
  status: "active",
};

export const inRail = (usdc: number, rail: Rail) => +(rail === "dcny_base" ? usdc * DEMO_FX_CNY_PER_USDC : usdc).toFixed(2);

export function mockOffer(sellerId: string, contentIds: string[], g: Granularity, scope: string, price: number, adjustments: NetworkOffer["adjustments"] = [], sessionId = "ses_mock"): NetworkOffer {
  const r = priceRange(sellerId, g);
  const n = contentIds.length;
  const pol = MOCK_POLICIES[sellerId];
  return {
    offer_id: `off_${fakeHash(sellerId + contentIds.join()).slice(2, 10)}`,
    seller_id: sellerId,
    session_id: sessionId,
    content_ids: contentIds,
    granularity: g,
    scope,
    license: "internal_use_only",
    reference_usdc: +(r.reference * n).toFixed(2),
    floor_usdc: +(r.min * n).toFixed(2),
    ceiling_usdc: +(r.max * n).toFixed(2),
    adjustments,
    price_usdc: price,
    price_by_rail: { usdc_base: price, dcny_base: inRail(price, "dcny_base") },
    policy_version: pol.version,
    rails: pol.rails,
    pay_to: fakeAddress(`seller ${sellerId}`),
    split: pol.split.map((s) => ({ ...s, address: fakeAddress(`${sellerId} ${s.party}`) })),
    expires_in_s: 300,
    status: "proposed",
  };
}

export const DEMO_APPROVAL_OFFER = mockOffer(
  "velstrand",
  ["velstrand_rpt_gba_suppliers_2025#s3"],
  "section",
  "Methodology and full supplier profiles, Greater Bay Area battery suppliers 2025",
  2.0,
);

export const mockApproval = (id: string, over: Partial<ApprovalRequest> = {}): ApprovalRequest => ({
  approval_id: id,
  status: "pending",
  channel: null,
  agent_id: DEMO_AGENT.agent_id,
  customer_id: DEMO_CUSTOMER.customer_id,
  seller_id: "velstrand",
  seller_name: "Velstrand Research",
  offer: DEMO_APPROVAL_OFFER,
  amount: 2.0,
  rail: "usdc_base",
  justification: "Two sellers gave growth figures; Velstrand's methodology section is the only source that explains how supplier prices were collected, needed to trust the price comparison.",
  passkey_required: false,
  created_at: new Date().toISOString(),
  ...over,
});

// Two purchases made earlier today (relative to now, so new purchases always list first).
const earlier = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

export const MOCK_SPENDING: SpendingEntry[] = [
  { payment_id: "pay_0a1b2c3d", ts: earlier(95), seller_id: "northmere", offer_id: "off_4e5f6a7b", content_ids: ["northmere_ds_growth#2025.gd_battery.top3"], amount: 0.45, rail: "usdc_base", tx_hash: fakeHash("pay1"), category: "company_data", receipt_url: null },
  { payment_id: "pay_1b2c3d4e", ts: earlier(93), seller_id: "qiaolin", offer_id: "off_5f6a7b8c", content_ids: ["qiaolin_ds_exports#2025.top3.unit_price"], amount: 1.8, rail: "dcny_base", tx_hash: fakeHash("pay2"), category: "trade_data", receipt_url: null },
];
