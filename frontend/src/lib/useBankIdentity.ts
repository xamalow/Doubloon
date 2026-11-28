"use client";

// The customer and agent the demo screens act for. Remembered in this browser only
// (a convenience: the bank is the source of truth), with the first listed customer as fallback.
import { useCallback, useEffect, useState } from "react";
import * as api from "./client";

const KEY = "doubloon.identity";

interface Identity {
  customerId: string | null;
  agentId: string | null;
}

function read(): Identity {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (v && typeof v === "object") return { customerId: v.customerId ?? null, agentId: v.agentId ?? null };
  } catch {
    // storage blocked or corrupted: fall back to the bank's list
  }
  return { customerId: null, agentId: null };
}

function write(id: Identity) {
  try {
    localStorage.setItem(KEY, JSON.stringify(id));
  } catch {
    // ignore: the screens still work for this page view
  }
}

export function useBankIdentity() {
  const [id, setId] = useState<Identity>({ customerId: null, agentId: null });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      let cur = read();
      // A remembered id may point to a customer or agent that no longer exists (fresh database, mock reload).
      // Both checks at once (each is a round trip to the bank). A closed (revoked) wallet is gone for the screens:
      // the next one is created from Agent Wallet.
      const [customerOk, agentOk] = await Promise.all([
        cur.customerId ? api.getCustomer(cur.customerId).then(() => true, () => false) : false,
        cur.agentId ? api.getAgent(cur.agentId).then((a) => a.status === "active", () => false) : false,
      ]);
      if (!customerOk) cur = { customerId: null, agentId: null };
      else if (!agentOk) cur = { ...cur, agentId: null };
      try {
        if (!cur.customerId) {
          // Sellers are bank customers too: prefer the customer who already has an agent wallet (the buyer).
          const customers = await api.listCustomers();
          let chosen = customers[0]?.customer_id ?? null;
          for (const c of customers) {
            if ((await api.listAgents(c.customer_id).catch(() => [])).length) {
              chosen = c.customer_id;
              break;
            }
          }
          cur = { customerId: chosen, agentId: null };
        }
        if (cur.customerId && !cur.agentId) {
          const agents = await api.listAgents(cur.customerId);
          cur = { ...cur, agentId: agents.find((a) => a.status === "active")?.agent_id ?? null };
        }
      } catch {
        // gateway without the list routes yet: the bank screen lets the user onboard a customer
      }
      if (alive) {
        write(cur);
        setId(cur);
        setReady(true);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const update = useCallback((next: Partial<Identity>) => {
    setId((prev) => {
      const v = { ...prev, ...next };
      write(v);
      return v;
    });
  }, []);

  return { ...id, ready, update };
}
