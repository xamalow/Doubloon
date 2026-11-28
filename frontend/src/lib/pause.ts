// Pausing an agent from the bank: its mandate gets an expiry in the past, so the bank refuses every purchase
// ("mandate expired") until the owner resumes it. Resuming restores the expiry it had before. The bank has no
// dedicated pause route yet (requested from W3 in REQUESTS.md); this keeps the guarantee real meanwhile.
import type { Mandate } from "./types";

export const PAUSED_AT = "2000-01-01T00:00:00Z";

export const isPaused = (m: Mandate | null | undefined) => !!m?.expires_at && Date.parse(m.expires_at) <= Date.parse(PAUSED_AT) + 1000;

const key = (agentId: string) => `bank.expiryBeforePause.${agentId}`;

export function pausedMandate(agentId: string, m: Mandate): Mandate {
  try {
    localStorage.setItem(key(agentId), m.expires_at ?? "");
  } catch {
    // storage blocked: resuming clears the expiry
  }
  return { ...m, expires_at: PAUSED_AT };
}

export function resumedMandate(agentId: string, m: Mandate): Mandate {
  let before: string | null = null;
  try {
    before = localStorage.getItem(key(agentId)) || null;
    localStorage.removeItem(key(agentId));
  } catch {
    // no saved expiry
  }
  return { ...m, expires_at: before && Date.parse(before) > Date.now() ? before : null };
}
