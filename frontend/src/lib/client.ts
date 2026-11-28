// What the screens import instead of ./api. With a mock relay (NEXT_PUBLIC_MOCK_RELAY), mock calls run on the
// relay server (src/app/api/mock), so the three demo apps share one mock state and one event stream; without
// it, this is ./api unchanged.
import * as impl from "./api";
import { MOCK_RELAY, USE_MOCKS } from "./config";

const relayed = () => USE_MOCKS && !!MOCK_RELAY && typeof window !== "undefined";

async function rpc<T>(name: string, args: unknown[]): Promise<T> {
  const res = await fetch(`${MOCK_RELAY}/call/${name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ args }) });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error ?? `mock ${name} failed: ${res.status}`);
  return body.result as T;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const wrap = <F extends (...args: any[]) => Promise<any>>(name: string, fn: F): F =>
  ((...args: Parameters<F>) => (relayed() ? rpc(name, args) : fn(...args))) as F;

// Functions the relay may run (also the relay's allow-list). Files and WebAuthn stay in the browser.
export const RELAYED = {
  scan: impl.scan,
  getCatalog: impl.getCatalog,
  setCatalogStatus: impl.setCatalogStatus,
  getPreview: impl.getPreview,
  putRules: impl.putRules,
  confirmRules: impl.confirmRules,
  setWallet: impl.setWallet,
  activate: impl.activate,
  getManifest: impl.getManifest,
  runBuyer: impl.runBuyer,
  replayLastPayment: impl.replayLastPayment,
  approve: impl.approve,
  getBalance: impl.getBalance,
  getTransactions: impl.getTransactions,
  getStats: impl.getStats,
  getAudit: impl.getAudit,
  getEvents: impl.getEvents,
  listSellers: impl.listSellers,
  getSellerCard: impl.getSellerCard,
  searchDirectory: impl.searchDirectory,
  getPricingPolicy: impl.getPricingPolicy,
  putPricingPolicy: impl.putPricingPolicy,
  confirmPricingPolicy: impl.confirmPricingPolicy,
  createCustomer: impl.createCustomer,
  getCustomer: impl.getCustomer,
  recheckCustomer: impl.recheckCustomer,
  getAccount: impl.getAccount,
  createAgent: impl.createAgent,
  getAgent: impl.getAgent,
  revokeAgent: impl.revokeAgent,
  createConnectorToken: impl.createConnectorToken,
  getAgentWallet: impl.getAgentWallet,
  putMandate: impl.putMandate,
  topUp: impl.topUp,
  withdraw: impl.withdraw,
  getSpending: impl.getSpending,
  getStatement: impl.getStatement,
  listApprovals: impl.listApprovals,
  getApproval: impl.getApproval,
  decideApproval: impl.decideApproval,
  registerPasskey: impl.registerPasskey,
  getTreasury: impl.getTreasury,
  putSplit: impl.putSplit,
  payout: impl.payout,
  getOverview: impl.getOverview,
  getBusinessAccount: impl.getBusinessAccount,
  transferToBusiness: impl.transferToBusiness,
  runMission: impl.runMission,
  listCustomers: impl.listCustomers,
  listAgents: impl.listAgents,
  playOnboardingScene: impl.playOnboardingScene,
  playWebScene: impl.playWebScene,
  playFullDemo: impl.playFullDemo,
} as const;

export const scan = wrap("scan", impl.scan);
export const getCatalog = wrap("getCatalog", impl.getCatalog);
export const setCatalogStatus = wrap("setCatalogStatus", impl.setCatalogStatus);
export const getPreview = wrap("getPreview", impl.getPreview);
export const putRules = wrap("putRules", impl.putRules);
export const confirmRules = wrap("confirmRules", impl.confirmRules);
export const setWallet = wrap("setWallet", impl.setWallet);
export const activate = wrap("activate", impl.activate);
export const getManifest = wrap("getManifest", impl.getManifest);
export const runBuyer = wrap("runBuyer", impl.runBuyer);
export const replayLastPayment = wrap("replayLastPayment", impl.replayLastPayment);
export const approve = wrap("approve", impl.approve);
export const getBalance = wrap("getBalance", impl.getBalance);
export const getTransactions = wrap("getTransactions", impl.getTransactions);
export const getStats = wrap("getStats", impl.getStats);
export const getAudit = wrap("getAudit", impl.getAudit);
export const getEvents = wrap("getEvents", impl.getEvents);
export const listSellers = wrap("listSellers", impl.listSellers);
export const getSellerCard = wrap("getSellerCard", impl.getSellerCard);
export const searchDirectory = wrap("searchDirectory", impl.searchDirectory);
export const getPricingPolicy = wrap("getPricingPolicy", impl.getPricingPolicy);
export const putPricingPolicy = wrap("putPricingPolicy", impl.putPricingPolicy);
export const confirmPricingPolicy = wrap("confirmPricingPolicy", impl.confirmPricingPolicy);
export const createCustomer = wrap("createCustomer", impl.createCustomer);
export const getCustomer = wrap("getCustomer", impl.getCustomer);
export const recheckCustomer = wrap("recheckCustomer", impl.recheckCustomer);
export const getAccount = wrap("getAccount", impl.getAccount);
export const createAgent = wrap("createAgent", impl.createAgent);
export const getAgent = wrap("getAgent", impl.getAgent);
export const revokeAgent = wrap("revokeAgent", impl.revokeAgent);
export const createConnectorToken = wrap("createConnectorToken", impl.createConnectorToken);
export const getAgentWallet = wrap("getAgentWallet", impl.getAgentWallet);
export const putMandate = wrap("putMandate", impl.putMandate);
export const topUp = wrap("topUp", impl.topUp);
export const withdraw = wrap("withdraw", impl.withdraw);
export const getSpending = wrap("getSpending", impl.getSpending);
export const getStatement = wrap("getStatement", impl.getStatement);
export const listApprovals = wrap("listApprovals", impl.listApprovals);
export const getApproval = wrap("getApproval", impl.getApproval);
export const decideApproval = wrap("decideApproval", impl.decideApproval);
export const registerPasskey = wrap("registerPasskey", impl.registerPasskey);
export const getTreasury = wrap("getTreasury", impl.getTreasury);
export const putSplit = wrap("putSplit", impl.putSplit);
export const payout = wrap("payout", impl.payout);
export const getOverview = wrap("getOverview", impl.getOverview);
export const getBusinessAccount = wrap("getBusinessAccount", impl.getBusinessAccount);
export const transferToBusiness = wrap("transferToBusiness", impl.transferToBusiness);
export const runMission = wrap("runMission", impl.runMission);
export const listCustomers = wrap("listCustomers", impl.listCustomers);
export const listAgents = wrap("listAgents", impl.listAgents);
export const playOnboardingScene = wrap("playOnboardingScene", impl.playOnboardingScene);
export const playWebScene = wrap("playWebScene", impl.playWebScene);
export const playFullDemo = wrap("playFullDemo", impl.playFullDemo);

// Local only: pure helpers, browser files and WebAuthn.
export const { scenarioFor, approveUrl, uploadSellerFile, getApprovalOptions, getPasskeyRegistrationOptions } = impl;
export type { DemoScenario } from "./api";
