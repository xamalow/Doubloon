"use client";

// Opening any demo app with ?reset forgets what this browser remembered about the demo (seller registration, bank
// identity, set-up steps, last balances), so the story can be replayed on a server that keeps its data (public demo).
// It also marks the moment of the reset: the network view then shows only what happens after it.
import { useEffect } from "react";

export const LIVE_SINCE_KEY = "doubloon.liveSince";

// The moment of the last ?reset in this browser (ISO), or "" when none.
export function liveSince(): string {
  try {
    return localStorage.getItem(LIVE_SINCE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function DemoReset() {
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("reset")) return;
    try {
      for (const k of Object.keys(localStorage)) if (k.startsWith("doubloon.") || k.startsWith("bank.")) localStorage.removeItem(k);
      sessionStorage.clear();
      localStorage.setItem(LIVE_SINCE_KEY, new Date().toISOString());
    } catch {
      // storage blocked: nothing was remembered either
    }
    url.searchParams.delete("reset");
    window.location.replace(url.toString());
  }, []);
  return null;
}
