"use client";

// Opening any demo app with ?reset forgets what this browser remembered about the demo (seller registration, bank
// identity, set-up steps, last balances), so the story can be replayed on a server that keeps its data (public demo).
import { useEffect } from "react";

export function DemoReset() {
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("reset")) return;
    try {
      for (const k of Object.keys(localStorage)) if (k.startsWith("doubloon.") || k.startsWith("bank.")) localStorage.removeItem(k);
      sessionStorage.clear();
    } catch {
      // storage blocked: nothing was remembered either
    }
    url.searchParams.delete("reset");
    window.location.replace(url.toString());
  }, []);
  return null;
}
