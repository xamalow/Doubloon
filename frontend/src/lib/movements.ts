// Plain titles for current-account movements, whatever wording the bank's ledger notes use.
import type { AccountMovement } from "./types";

export function movementTitle(m: AccountMovement, agentLabel?: string): string {
  if (m.kind === "opening") return "Opening deposit";
  if (m.kind === "topup") return `Recharge · ${agentLabel ?? "agent wallet"}`;
  if (m.kind === "withdraw") return m.note && !/agent wallet|treasury|burn/i.test(m.note) ? m.note : "From your agent wallet";
  const note = (m.note ?? "").replace(/\s*\((simulated|demo)[^)]*\)/gi, "").trim();
  return note || "Deposit";
}
