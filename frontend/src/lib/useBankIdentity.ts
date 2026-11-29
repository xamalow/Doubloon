"use client";

// The customer and agent the bank app acts for: Emily, a customer of the bank, and her agent wallet if she created
// one. Remembered in this browser only (a convenience: the bank is the source of truth).
import { useCallback, useEffect, useState } from "react";
import * as api from "./client";
import { DEMO_PERSON } from "./config";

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
      // The bank app is Emily's: a remembered customer counts only if it is a person (sellers are business
      // customers of the bank too), and a remembered agent only if it is hers and still active.
      const stored = cur.customerId ? await api.getCustomer(cur.customerId).catch(() => null) : null;
      if (!stored || stored.type !== "person") cur = { customerId: null, agentId: null };
      if (cur.agentId && cur.customerId) {
        const owner = cur.customerId;
        const ok = await api.getAgent(cur.agentId).then((a) => a.status === "active" && a.customer_id === owner, () => false);
        if (!ok) cur = { ...cur, agentId: null };
      }
      try {
        if (!cur.customerId) {
          // Emily already banks here: her account is found, or opened for her, never a registration step.
          const customers = await api.listCustomers();
          const me = customers.find((c) => c.type === "person" && c.name.startsWith(DEMO_PERSON.full)) ?? customers.find((c) => c.type === "person");
          const id = me?.customer_id ?? (await api.createCustomer({ name: `${DEMO_PERSON.full} (fictional)`, type: "person", country: "US", demo_entity: true })).customer_id;
          cur = { customerId: id, agentId: null };
        }
        if (cur.customerId && !cur.agentId) {
          const agents = await api.listAgents(cur.customerId);
          cur = { ...cur, agentId: agents.find((a) => a.status === "active")?.agent_id ?? null };
        }
      } catch {
        // the bank does not answer: the screens show their loading state and retry on the next visit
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
